// Future private CI example only; no ProductBrain app or owner IPC route.
#[path = "../src/trusted_logind.rs"]
mod trusted_logind;

use gio::Cancellable;
use glib::MainContext;
use std::{fs, os::unix::fs::{MetadataExt, PermissionsExt}, path::Path,
          time::{Duration, Instant}, thread};

const UID: u32 = 65534;
const ROOT: &str = "/run/pb-b1-gio-preflight";
const EXE: &str = "/opt/pb-b1-gio-preflight/native-preflight";
const ATTESTATION: &str = "ProductBrain-B1-Suspend-Guest ds=nocloud\nread_only_native_preflight\n";

fn root_dir(path: &str) -> bool {
    let p = Path::new(path);
    p.canonicalize().ok().as_deref() == Some(p)
        && fs::symlink_metadata(p).is_ok_and(|m| m.is_dir() && m.uid() == 0
            && m.gid() == 0 && m.permissions().mode() & 0o022 == 0)
}

const DELAY_ATTESTATION: &str = "ProductBrain-B1-Suspend-Guest ds=nocloud\nno_work_delay_native_probe\n";

fn admitted(attestation:&str) -> bool {
    let uid_ok = unsafe { libc::getuid() == UID && libc::geteuid() == UID
        && libc::getgid() == UID && libc::getegid() == UID };
    if !uid_ok || std::env::args_os().count() != 1 ||
        !["/", "/run", ROOT, "/opt", "/opt/pb-b1-gio-preflight"].into_iter().all(root_dir)
        || fs::read_link("/proc/self/exe").ok().as_deref() != Some(Path::new(EXE)) {
        return false;
    }
    let marker = Path::new(ROOT).join("admission");
    if !fs::symlink_metadata(&marker).is_ok_and(|m| m.is_file() && m.uid() == 0
        && m.gid() == 0 && m.nlink() == 1 && m.permissions().mode() & 0o7777 == 0o444
        && m.len() == attestation.len() as u64)
        || fs::read(&marker).ok().as_deref() != Some(attestation.as_bytes()) {
        return false;
    }
    let binary = fs::symlink_metadata(EXE);
    if !binary.is_ok_and(|m| m.is_file() && m.uid() == 0 && m.gid() == 0
        && m.nlink() == 1 && m.permissions().mode() & 0o7777 == 0o555) {
        return false;
    }
    // Root guest wrapper verifies DMI/QEMU before publishing marker. Stock DMI
    // serial may be unreadable to the ordinary UID; marker is not a user claim.
    let Ok(rows) = fs::read_dir("/sys/class/net") else { return false };
    let Ok(names) = rows.map(|r| r.map(|e| e.file_name())).collect::<std::io::Result<Vec<_>>>()
        else { return false };
    names.len() == 1 && names[0] == "lo"
}

fn main() {
    let delay=admitted(DELAY_ATTESTATION);
    if !delay && !admitted(ATTESTATION) {
        println!("PB_GIO_PREFLIGHT=held_guard");
        std::process::exit(2);
    }
    let context = MainContext::new();
    let result = context.with_thread_default(|| {
        let outer = Cancellable::new();
        let result = trusted_logind::preflight(&context, &outer).and_then(|_| {
            if delay {trusted_logind::delay_probe(&context,&outer)}else{Ok(())}
        });
        if result.is_err() {
            // Drain any queued async cleanup within a private bounded context,
            // but never turn a timed-out or unconfirmed close into success.
            let deadline = Instant::now() + Duration::from_millis(500);
            while Instant::now() < deadline {
                context.iteration(false);
                thread::sleep(Duration::from_millis(2));
            }
        }
        result
    });
    match result {
        Ok(Ok(())) => println!("{}",if delay {"PB_GIO_DELAY=no_work_lease_closed"} else {"PB_GIO_PREFLIGHT=read_only_closed"}),
        Ok(Err(trusted_logind::Hold::TimeoutCleanupPending)) => {
            println!("PB_GIO_PREFLIGHT=held_timeout_cleanup_pending");
            std::process::exit(3);
        }
        Ok(Err(trusted_logind::Hold::CloseUnconfirmed)) => {
            println!("PB_GIO_PREFLIGHT=held_close_unconfirmed");
            std::process::exit(3);
        }
        _ => {
            println!("PB_GIO_PREFLIGHT=held_refused");
            std::process::exit(3);
        }
    }
}
