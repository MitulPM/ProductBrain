"""Native boundary source checks; exact installed WM test is separate."""
from pathlib import Path
import json
import unittest

ROOT=Path(__file__).resolve().parents[1]

class LocalLifecycleBoundaries(unittest.TestCase):
    def test_native_local_observation_has_no_external_or_background_implementation(self):
        rust=(ROOT/"desktop/src-tauri/src/native_lifecycle.rs").read_text()
        self.assertIn("libc::CLOCK_BOOTTIME",rust);self.assertIn("libc::CLOCK_MONOTONIC",rust)
        self.assertIn('fs::read_dir("/sys/class/net")',rust)
        self.assertIn('entry.file_name()=="lo"',rust)
        self.assertIn('next_scope:"none"',rust)
        for forbidden in ("std::net","TcpStream","UdpSocket","Command::new","thread::spawn","http://","https://"):
            self.assertNotIn(forbidden,rust)
        ui=(ROOT/"desktop/src/local-activity.tsx").read_text()
        self.assertNotIn("setInterval",ui);self.assertNotIn("setTimeout",ui)
        self.assertIn("Internet not checked",ui)
        self.assertIn("Next scheduled scope: None.",ui)

    def test_native_window_action_and_foreground_source_gate_are_narrow(self):
        rust=(ROOT/"desktop/src-tauri/src/main.rs").read_text()
        self.assertIn("window.is_visible().ok(),window.is_minimized().ok()",rust)
        self.assertIn('window.minimize().map_err',rust)
        self.assertIn('tauri::WindowEvent::CloseRequested{..}=>state.terminate("close")',rust)
        self.assertIn('state.terminate("quit")',rust)
        self.assertIn('native_window_state(&handle)=="visible"',rust)
        self.assertIn('DraftOperation::AuthorizeLocalConnector|DraftOperation::QueueLocalConnector|DraftOperation::RunLocalConnector',rust)
        guard=rust[rust.index("fn foreground_source_check"):rust.index("fn draft_request(")]
        self.assertIn('DraftOperation::ReadLocalConnector|',guard)
        self.assertIn('foreground_not_terminated()',guard)
        self.assertIn('app.run_on_main_thread(move ||',guard)
        self.assertIn('receive.recv_timeout(Duration::from_millis(250))',guard)
        self.assertIn('cancelled.store(true,std::sync::atomic::Ordering::Release)',guard)
        self.assertIn('ready!=Ok(true)||!lifecycle.foreground_not_terminated()',guard)
        self.assertIn('send.try_send(ready)',guard)
        self.assertNotIn('socket.write',guard)
        self.assertLess(guard.index('return Ok(());'),guard.index('app.run_on_main_thread'))
        lifecycle=(ROOT/"desktop/src-tauri/src/native_lifecycle.rs").read_text()
        self.assertIn('self.0.lock().is_ok_and(|h|h.termination.is_none())',lifecycle)
        command=rust[rust.index("async fn edit_draft("):rust.index("fn history_lens_fixture_allowed")]
        self.assertIn('spawn_blocking(move || draft_request(&app, operation, value)',command)
        self.assertNotIn('DraftOperation::RevokeLocalConnector',guard)
        request=rust[rust.index("fn draft_request("):rust.index("fn draft_request_bound(")]
        self.assertLess(request.index("foreground_source_check(app,&operation)?"),request.index("state.0.lock()"))
        send=rust[rust.index("fn draft_request_bound("):rust.index("async fn edit_draft(")]
        self.assertLess(send.index("libc::SO_PEERCRED"),send.index("foreground_source_check(app,&operation)?"))
        self.assertIn("foreground_source_check(app,&operation)?;\n    socket.write_all(&body)",send)
        self.assertEqual(send.count("socket.write_all("),1)
        ui=(ROOT/"desktop/src/local-source-access.tsx").read_text()
        self.assertIn("value.state==='foreground_paused'",ui)
        self.assertIn("error==='Local source checks are available only while the product window is visible.'?'foreground_paused':'unavailable'",ui)
        self.assertIn("This check was not sent. When ProductBrain is visible, check access status to recheck the current permission.",ui)
        caps=json.loads((ROOT/"desktop/src-tauri/capabilities/first-launch.json").read_text())["permissions"]
        for cmd in ("inspect-local-lifecycle","minimize-product-window"):
            self.assertIn("allow-"+cmd,caps)
        # Hidden background host/tray does not get created.
        minimize=rust[rust.index("fn minimize_product_window"):rust.index("fn list_workspace_profiles")]
        exit_route=rust[rust.index(".run(|app, event| {"):]
        self.assertNotIn("window.hide()",minimize+exit_route)
        self.assertNotIn("prevent_close()",minimize+exit_route)

    def test_actual_native_witness_does_not_simulate_physical_suspend(self):
        source=(ROOT/"scripts/smoke_linux_ordinary_gui.py").read_text()
        a=source.index("def qualify_local_lifecycle");b=source.index("\ndef main()",a)
        proof=source[a:b]
        self.assertIn('window manager',proof.lower())
        self.assertIn('keyboard.key("alt+F4")',proof)
        self.assertIn('owner_ended(process,identity,log,"explicit quit")',proof)
        self.assertIn("x11(\"windowactivate\",\"--sync\",keyboard.id)",proof)
        self.assertNotIn("systemctl suspend",proof)
