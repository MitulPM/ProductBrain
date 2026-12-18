use productbrain_engine_guard::{accept_linux_x64_handshake, verify_linux_x64, MAX_ENGINE_BYTES, MAX_HANDSHAKE_BYTES};
use serde::Serialize;
use std::{
    fs,
    io::{Read, Write},
    os::unix::{fs::{OpenOptionsExt, PermissionsExt}, process::CommandExt},
    path::Path,
    process::{Command, Stdio},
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
}

#[tauri::command]
fn inspect_launch(state: State<'_, LaunchState>) -> Launch {
    state.result.clone()
}

#[tauri::command]
fn quit(app: AppHandle) {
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

fn probe(resource: &Path, app_version: &str) -> Result<Launch, &'static str> {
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
    let mut random = [0u8; 16];
    getrandom::fill(&mut random).map_err(|_| PREPARE)?;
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

fn main() {
    let smoke = std::env::args_os().any(|arg| arg == "--first-launch-smoke");
    tauri::Builder::default()
        .setup(move |app| {
            let app_version = app.package_info().version.to_string();
            let result = app.path().resolve(RESOURCE, BaseDirectory::Resource)
                .map_err(|_| "The packaged engine location could not be resolved.")
                .and_then(|path| probe(&path, &app_version))
                .unwrap_or_else(|reason| Launch::Unavailable { app_version, reason });
            app.manage(LaunchState { result, smoke });
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![inspect_launch, first_launch_rendered, quit])
        .run(tauri::generate_context!())
        .expect("ProductBrain could not start");
}
