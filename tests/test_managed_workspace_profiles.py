"""Profile boundaries which can be checked without a Rust/native runner."""
from pathlib import Path
import ast
from tempfile import TemporaryDirectory
import json
import unittest
from engine.python.workspace_service import _is_fixture

ROOT=Path(__file__).resolve().parents[1]


class ProfileBoundaries(unittest.TestCase):
    def test_managed_profile_cannot_enable_default_fixture_marker(self):
        with TemporaryDirectory() as folder:
            data=Path(folder)
            default=data/"org.productbrain.desktop"/"workspace-v1"
            default.mkdir(parents=True)
            marker=data/".productbrain-draft-smoke";marker.write_bytes(b"fixture!\n")
            self.assertTrue(_is_fixture(default))
            alternate=default.parent/"profiles-v1"/("a"*32)/"workspace-v1"
            alternate.mkdir(parents=True)
            (alternate.parent.parent/".productbrain-draft-smoke").write_bytes(b"fixture!\n")
            self.assertFalse(_is_fixture(alternate))

    def test_native_profile_commands_are_narrow_frozen_and_scope_bound(self):
        rust=(ROOT/"desktop/src-tauri/src/main.rs").read_text()
        registry=(ROOT/"desktop/src-tauri/src/workspace_profiles.rs").read_text()
        capabilities=json.loads((ROOT/"desktop/src-tauri/capabilities/first-launch.json").read_text())["permissions"]
        manifest=(ROOT/"desktop/src-tauri/build.rs").read_text()
        for action in ("list_workspace_profiles","select_workspace_profile","create_workspace_profile"):
            self.assertIn("allow-"+action.replace("_","-"),capabilities);self.assertIn('"'+action+'"',manifest)
        self.assertIn('fn select_workspace_profile(app:AppHandle,id:String)',rust)
        self.assertIn('choice.frozen||choice.closed',rust)
        self.assertIn('choice.frozen=true;',rust)
        self.assertIn('let workspace=&binding.path;',rust)
        self.assertIn('format!("{:x}:{:x}",ws.dev(),ws.ino())!=binding.identity',rust)
        self.assertIn('managed.is_none() && check(&owner_workspace',rust)
        self.assertIn('binding.profile!=workspace_profiles::DEFAULT',rust)
        self.assertIn('PB_CONTEXT_WORKSPACE", data.join("org.productbrain.desktop/workspace-v1")',rust)
        self.assertIn('libc::RENAME_NOREPLACE',registry)
        self.assertIn('if fs::read_dir(&path).map_err(|_|ERR)?.next().is_some()',registry)
        self.assertIn('b.recursive(true).mode(0o700);b.create(data)',registry)
        self.assertIn('builder.recursive(true).mode(0o700)',rust)
        self.assertIn('PRODUCTBRAIN_ORDINARY_MANAGED_WORKSPACE_PROFILES_PASS',(ROOT/"scripts/verify_desktop_linux.sh").read_text())

class ProfileEarlyPrivateRoot(unittest.TestCase):
    def test_gui_bootstrap_precedes_tauri_and_matches_config(self):
        rust=(ROOT/"desktop/src-tauri/src/main.rs").read_text()
        registry=(ROOT/"desktop/src-tauri/src/workspace_profiles.rs").read_text()
        config=json.loads((ROOT/"desktop/src-tauri/tauri.conf.json").read_text())
        self.assertIn('const APP_DATA_IDENTIFIER:&str="'+config["identifier"]+'";',registry)
        main=rust[rust.index("fn main() {"):]
        bootstrap=main.index("workspace_profiles::prepare_gui_data_before_webview()")
        self.assertLess(bootstrap,main.index("tauri::Builder::default()"))
        self.assertGreater(bootstrap,main.index("headless_engine(false)"))
        self.assertIn("libc::umask(inherited|0o077)",registry)
        self.assertIn("libc::mkdirat(parent.as_raw_fd(),name.as_ptr(),0o700)",registry)
        self.assertIn("libc::O_DIRECTORY|libc::O_NOFOLLOW|libc::O_CLOEXEC",registry)
        self.assertIn("owned_data(&target)?;",registry)
        self.assertIn("umask 002; exec",registry)
        self.assertIn("gui_bootstrap_never_repairs_existing_untrusted_root_or_follows_link",registry)

    def test_actual_native_witness_observes_fresh_app_data_before_owner(self):
        source=(ROOT/"scripts/smoke_linux_ordinary_gui.py").read_text()
        import ast
        tree=ast.parse(source)
        function=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="qualify_managed_workspace_profiles")
        proof=ast.get_source_segment(source,function)
        self.assertIn("Fresh GUI app-data was not private before opening any workspace.",proof)
        self.assertIn("Fresh GUI bootstrap created workspace or catalog state before owner selection.",proof)
        self.assertNotIn("app_data.mkdir",proof)
        self.assertNotIn("umask(",proof)

class ProfileNativeSelectionRole(unittest.TestCase):
    def test_native_profile_row_requires_exact_toggle_or_push_and_keyboard_focus(self):
        source=(Path(__file__).resolve().parents[1]/"scripts/smoke_linux_ordinary_gui.py").read_text()
        # Scope this assertion to the exact profile witness. Adjacent
        # ordinary historical-import witness uses its own button labels.
        functions=[node for node in ast.parse(source).body
                   if isinstance(node,ast.FunctionDef) and node.name=="qualify_managed_workspace_profiles"]
        self.assertEqual(len(functions),1)
        proof=ast.get_source_segment(source,functions[0]);self.assertIsNotNone(proof)
        self.assertIn('node.getRoleName() in {"push button","toggle button"} and ui.label(node)==label',proof)
        self.assertIn('api.STATE_VISIBLE,api.STATE_SENSITIVE,api.STATE_FOCUSABLE',proof)
        self.assertIn('return matches[0] if len(matches)==1 else None',proof)
        self.assertIn('ui.tab_to(process,window,keyboard,lambda:profile_control(window,label),label,required=True)',proof)
        self.assertNotIn('ui.activate(process,window,keyboard,label)',proof)
        self.assertIn('ui.owner_field_edit(process,window,keyboard,"New workspace name",label,authorized_values={"New workspace name":label})',proof)
        self.assertNotIn('ui.fill(process,window,keyboard,"New workspace name"',proof)
        ui=(Path(__file__).resolve().parents[1]/"desktop/src/workspace-profile-choice.tsx").read_text()
        self.assertIn('htmlFor={id+\'-name\'}',ui);self.assertIn('aria-labelledby={id+\'-name-label\'}',ui)
        self.assertIn('ref={launcher} disabled={disabled} aria-disabled={disabled||busy}',ui)
        self.assertIn('Private workspace list unavailable. Native request failed.',ui)
        self.assertIn('Private workspace list unavailable. Response could not be verified.',ui)
        self.assertIn('Private workspace list ready. New workspace creation available.',ui)
        self.assertIn('Native synthetic app-data/catalog (exists,regular directory,owner,mode,canonical)',proof)
