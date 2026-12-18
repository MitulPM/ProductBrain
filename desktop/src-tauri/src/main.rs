use productbrain_engine_guard::{accept_linux_x64_handshake, verify_linux_x64, MAX_ENGINE_BYTES, MAX_HANDSHAKE_BYTES};
use serde::{Deserialize, Serialize};
use std::{
    fs,
    io::{BufRead, BufReader, Read, Write},
    os::unix::{fs::{DirBuilderExt, MetadataExt, OpenOptionsExt, PermissionsExt}, process::CommandExt},
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
    sync::{Mutex, mpsc},
    time::{Duration, Instant},
};
use tauri::{path::BaseDirectory, AppHandle, Manager, State};

const ENGINE_VERSION: &str = "0.0.3-dev";
const RESOURCE: &str = "engine/productbrain-engine";
const ENGINE_DIGEST: &str = env!("PB_PACKAGED_ENGINE_SHA256");

#[derive(Clone, Serialize)]
#[serde(tag = "state", rename_all = "snake_case")]
enum Launch {
    Ready {
        app_version: String,
        engine_version: String,
        protocol_version: u32,
    },
    Unavailable {
        app_version: String,
        reason: &'static str,
    },
}

struct LaunchState {
    result: Launch,
    smoke: bool,
    workspace_smoke: bool,
    workspace_hold: bool,
}

#[tauri::command]
fn inspect_launch(state: State<'_, LaunchState>) -> Launch {
    state.result.clone()
}

#[tauri::command]
fn quit(app: AppHandle) {
    stop_workspace(&app);
    app.exit(0);
}

#[tauri::command]
fn first_launch_rendered(app: AppHandle, state: State<'_, LaunchState>) {
    if state.smoke {
        let ok = matches!(state.result, Launch::Ready { .. });
        if let Ok(json) = serde_json::to_string(&state.result) {
            println!("PRODUCTBRAIN_FIRST_LAUNCH {json}");
        }
        app.exit(if ok { 0 } else { 1 });
    } else if state.workspace_smoke {
        let handle = app.clone();
        let hold = state.workspace_hold;
        tauri::async_runtime::spawn_blocking(move || {
            let result = open_workspace_inner(&handle);
            if let Ok(json) = serde_json::to_string(&result) {
                println!("PRODUCTBRAIN_WORKSPACE {json}");
                let _ = std::io::stdout().flush();
            }
            if !hold || result.phase == "unavailable" {
                stop_workspace(&handle);
                handle.exit(if result.phase == "unavailable" { 1 } else { 0 });
            }
        });
    }
}

fn expected_digest() -> Result<[u8; 32], &'static str> {
    let mut digest = [0; 32];
    if ENGINE_DIGEST.len() != 64 {
        return Err("The packaged engine manifest is invalid.");
    }
    for (i, value) in digest.iter_mut().enumerate() {
        *value = u8::from_str_radix(&ENGINE_DIGEST[2*i..2*i+2], 16)
            .map_err(|_| "The packaged engine manifest is invalid.")?;
    }
    Ok(digest)
}

fn stage_engine(resource: &Path) -> Result<(tempfile::TempDir, PathBuf), &'static str> {
    const INVALID: &str = "The bundled engine is missing or does not match this app. Reinstall the same build.";
    if std::env::consts::OS != "linux" || std::env::consts::ARCH != "x86_64" {
        return Err("This development build supports Linux x86-64 only.");
    }
    let info = fs::symlink_metadata(resource).map_err(|_| INVALID)?;
    if !info.is_file() || info.len() > MAX_ENGINE_BYTES as u64 {
        return Err(INVALID);
    }
    let source = fs::OpenOptions::new().read(true)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
        .open(resource).map_err(|_| INVALID)?;
    if !source.metadata().map_err(|_| INVALID)?.is_file() {
        return Err(INVALID);
    }
    let mut bytes = Vec::new();
    source.take(MAX_ENGINE_BYTES as u64 + 1).read_to_end(&mut bytes).map_err(|_| INVALID)?;
    let verified = verify_linux_x64(bytes, &expected_digest()?).map_err(|_| INVALID)?;

    // Execute the vetted bytes, not the movable source pathname.
    const PREPARE: &str = "ProductBrain could not prepare a private engine process.";
    let temp = tempfile::Builder::new().prefix("productbrain-engine-").tempdir().map_err(|_| PREPARE)?;
    fs::set_permissions(temp.path(), fs::Permissions::from_mode(0o700)).map_err(|_| PREPARE)?;
    let executable = temp.path().join("productbrain-engine");
    let mut target = fs::OpenOptions::new().write(true).create_new(true).open(&executable).map_err(|_| PREPARE)?;
    target.write_all(verified.bytes()).map_err(|_| PREPARE)?;
    drop(target);
    fs::set_permissions(&executable, fs::Permissions::from_mode(0o500)).map_err(|_| PREPARE)?;
    Ok((temp, executable))
}

fn probe(resource: &Path, app_version: &str) -> Result<Launch, &'static str> {
    let (temp, executable) = stage_engine(resource)?;
    let mut random = [0u8; 16];
    getrandom::fill(&mut random).map_err(|_| "Cannot generate an engine challenge.")?;
    let challenge = random.iter().map(|b| format!("{b:02x}")).collect::<String>();

    let mut child = Command::new(executable)
        .args(["--handshake", &challenge])
        .current_dir(temp.path())
        .process_group(0)
        .env_clear()
        .env("TMPDIR", temp.path())
        .stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null())
        .spawn().map_err(|_| "The bundled engine could not start. Reinstall the same build.")?;
    let deadline = Instant::now() + Duration::from_secs(12);
    loop {
        match child.try_wait() {
            Ok(Some(status)) if status.success() => break,
            Ok(Some(_)) => return Err("The bundled engine stopped before reporting its version."),
            Ok(None) if Instant::now() < deadline => std::thread::sleep(Duration::from_millis(25)),
            _ => {
                // The child was launched into its own process group; the PyInstaller
                // launcher can have an extraction child in that same group.
                unsafe { libc::kill(-(child.id() as libc::pid_t), libc::SIGKILL); }
                let _ = child.kill();
                let _ = child.wait();
                return Err("The bundled engine did not respond in time. Restart ProductBrain.");
            }
        }
    }
    let mut packet = Vec::new();
    child.stdout.take().ok_or("The bundled engine did not report a version.")?
        .take(MAX_HANDSHAKE_BYTES as u64 + 1).read_to_end(&mut packet)
        .map_err(|_| "The bundled engine returned an unreadable response.")?;
    let result = accept_linux_x64_handshake(&packet, &challenge, ENGINE_VERSION)
        .map_err(|_| "The bundled engine and app are incompatible. Reinstall the same build.")?;
    Ok(Launch::Ready {
        app_version: app_version.to_string(),
        engine_version: result.engine_version,
        protocol_version: result.protocol_version,
    })
}

#[derive(Deserialize)]
#[serde(tag = "state", rename_all = "snake_case", deny_unknown_fields)]
enum OwnerReply {
    Owned { workspace: String, incarnation: String, pid: u32, endpoint: String },
    Joined { workspace: String, incarnation: String, pid: u32 },
    Busy,
    Unavailable,
}

#[derive(Clone, Serialize)]
struct WorkspaceStatus {
    phase: &'static str,
    message: &'static str,
    incarnation: Option<String>,
}

struct WorkspaceChild {
    child: Child,
    _executable: tempfile::TempDir,
    status: WorkspaceStatus,
}

impl Drop for WorkspaceChild {
    fn drop(&mut self) {
        // The private stdin pipe is also the child's parent-liveness lease.
        drop(self.child.stdin.take());
        let end = Instant::now() + Duration::from_secs(3);
        while Instant::now() < end {
            if matches!(self.child.try_wait(), Ok(Some(_))) {
                return;
            }
            std::thread::sleep(Duration::from_millis(25));
        }
        unsafe { libc::kill(-(self.child.id() as libc::pid_t), libc::SIGKILL); }
        let _ = self.child.wait();
    }
}

#[derive(Default)]
struct WorkspaceSupervisor(Mutex<Option<WorkspaceChild>>);

fn ensure_private_dir(path: &Path) -> Result<(), &'static str> {
    let mut builder = fs::DirBuilder::new();
    builder.mode(0o700);
    if let Err(err) = builder.create(path) {
        if err.kind() != std::io::ErrorKind::AlreadyExists {
            return Err("Could not create a private workspace directory.");
        }
    }
    let meta = fs::symlink_metadata(path).map_err(|_| "The workspace directory cannot be opened.")?;
    if !meta.is_dir() || meta.uid() != unsafe { libc::geteuid() } || meta.mode() & 0o777 != 0o700 {
        return Err("ProductBrain needs a private directory for this workspace.");
    }
    Ok(())
}

fn start_workspace(app: &AppHandle) -> Result<WorkspaceStatus, &'static str> {
    let state = app.state::<LaunchState>();
    if !matches!(state.result, Launch::Ready { .. }) {
        return Err("The bundled engine must start before the workspace can open.");
    }
    let supervisor = app.state::<WorkspaceSupervisor>();
    let mut manager = supervisor.0.lock().map_err(|_| "Restart ProductBrain to reopen the workspace.")?;
    if let Some(entry) = manager.as_mut() {
        if matches!(entry.child.try_wait(), Ok(None)) {
            return Ok(entry.status.clone());
        }
    }
    drop(manager.take());

    let data = app.path().app_data_dir().map_err(|_| "The app data directory is unavailable.")?;
    fs::create_dir_all(&data).map_err(|_| "Could not prepare the app data directory.")?;
    let workspace = data.join("workspace-v1");
    ensure_private_dir(&workspace)?;
    let runtime = std::env::var_os("XDG_RUNTIME_DIR").map(PathBuf::from)
        .filter(|path| path.is_absolute()).ok_or("The private desktop session directory is unavailable.")?
        .join("productbrain");
    ensure_private_dir(&runtime)?;
    let resource = app.path().resolve(RESOURCE, BaseDirectory::Resource)
        .map_err(|_| "The packaged engine location could not be resolved.")?;
    let (temp, executable) = stage_engine(&resource)?;
    let child = Command::new(executable)
        .arg("--workspace-owner").current_dir(temp.path()).process_group(0).env_clear()
        .env("TMPDIR", temp.path()).stdin(Stdio::piped()).stdout(Stdio::piped())
        .stderr(Stdio::null()).spawn().map_err(|_| "Could not start the workspace engine.")?;
    let mut worker = WorkspaceChild {
        child, _executable: temp,
        status: WorkspaceStatus { phase: "unavailable", message: "Workspace startup is incomplete.", incarnation: None },
    };
    let body = serde_json::json!({"workspace": workspace, "runtime": runtime});
    let input = worker.child.stdin.as_mut().ok_or("Workspace startup input is unavailable.")?;
    writeln!(input, "{body}").map_err(|_| "Could not send the local workspace request.")?;
    let output = worker.child.stdout.take().ok_or("Workspace startup output is unavailable.")?;
    let (tx, rx) = mpsc::sync_channel(1);
    std::thread::spawn(move || {
        let mut frame = Vec::new();
        let read = BufReader::new(output.take(1025)).read_until(b'\n', &mut frame);
        let valid = read.is_ok() && frame.len() <= 1024 && frame.last() == Some(&b'\n');
        let _ = tx.send(if valid { serde_json::from_slice::<OwnerReply>(&frame).ok() } else { None });
    });
    let reply = rx.recv_timeout(Duration::from_secs(12)).ok().flatten()
        .ok_or("The workspace engine did not return a recognized reply.")?;
    let meta = fs::metadata(&workspace).map_err(|_| "The workspace moved during startup.")?;
    let expected = format!("{:x}:{:x}", meta.dev(), meta.ino());
    let check = |kind: &str, inc: &str, pid: u32| {
        kind == expected && pid > 0 && inc.len() == 32
            && inc.bytes().all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c))
    };
    match reply {
        OwnerReply::Owned { workspace, incarnation, pid, endpoint }
            if check(&workspace, &incarnation, pid) && Path::new(&endpoint) == runtime.join(format!("{incarnation}.sock")) =>
        {
            let status = WorkspaceStatus { phase: "owned", message: "This session is ready to use the local workspace.", incarnation: Some(incarnation) };
            worker.status = status.clone();
            *manager = Some(worker);
            Ok(status)
        }
        OwnerReply::Joined { workspace, incarnation, pid } if check(&workspace, &incarnation, pid) => {
            Ok(WorkspaceStatus { phase: "joined", message: "Connected to the workspace already open in another session.", incarnation: Some(incarnation) })
        }
        OwnerReply::Busy => Err("The workspace is in use but could not be reached. Try again or restart the other ProductBrain session."),
        _ => Err("The workspace engine could not prove its identity. No workspace was opened."),
    }
}

fn open_workspace_inner(app: &AppHandle) -> WorkspaceStatus {
    start_workspace(app).unwrap_or_else(|message| WorkspaceStatus { phase: "unavailable", message, incarnation: None })
}

#[tauri::command]
async fn open_workspace(app: AppHandle) -> Result<WorkspaceStatus, String> {
    tauri::async_runtime::spawn_blocking(move || open_workspace_inner(&app))
        .await.map_err(|_| "Could not open the local workspace.".into())
}

fn stop_workspace(app: &AppHandle) {
    if let Some(state) = app.try_state::<WorkspaceSupervisor>() {
        if let Ok(mut guard) = state.0.lock() {
            drop(guard.take());
        }
    }
}

fn main() {
    let smoke = std::env::args_os().any(|arg| arg == "--first-launch-smoke");
    let workspace_smoke = std::env::args_os().any(|arg| arg == "--workspace-lifecycle-smoke");
    let workspace_hold = std::env::args_os().any(|arg| arg == "--hold-workspace-smoke");
    tauri::Builder::default()
        .manage(WorkspaceSupervisor::default())
        .setup(move |app| {
            let app_version = app.package_info().version.to_string();
            let result = app.path().resolve(RESOURCE, BaseDirectory::Resource)
                .map_err(|_| "The packaged engine location could not be resolved.")
                .and_then(|path| probe(&path, &app_version))
                .unwrap_or_else(|reason| Launch::Unavailable { app_version, reason });
            app.manage(LaunchState { result, smoke, workspace_smoke, workspace_hold });
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![inspect_launch, first_launch_rendered, open_workspace, quit])
        .build(tauri::generate_context!())
        .expect("ProductBrain could not start")
        .run(|app, event| {
            if matches!(event, tauri::RunEvent::Exit) {
                stop_workspace(app);
            }
        });
}
