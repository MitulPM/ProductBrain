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
        self.assertIn('native_window_state(app)!="visible"',rust)
        self.assertIn('DraftOperation::AuthorizeLocalConnector|DraftOperation::QueueLocalConnector|DraftOperation::RunLocalConnector',rust)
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
