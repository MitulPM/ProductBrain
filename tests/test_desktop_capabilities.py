"""Fail the fast repository suite before building an unwired desktop command."""
import json
from pathlib import Path
import re
import unittest

DESKTOP = Path(__file__).resolve().parents[1] / "desktop/src-tauri"


class DesktopCapabilitiesTests(unittest.TestCase):
    def test_first_launch_allowlist_matches_native_command_manifest(self):
        source = (DESKTOP / "src/main.rs").read_text()
        manifest = (DESKTOP / "build.rs").read_text()
        capability = json.loads((DESKTOP / "capabilities/first-launch.json").read_text())
        handler = re.search(r"tauri::generate_handler!\[(.*?)\]", source, re.S)
        commands = re.search(r"\.commands\(&\[(.*?)\]\)", manifest, re.S)
        self.assertIsNotNone(handler)
        self.assertIsNotNone(commands)
        registered = {word.strip() for word in handler.group(1).split(",") if word.strip()}
        declared = set(re.findall(r'"([a-z][a-z_]+)"', commands.group(1)))
        permitted = {key.removeprefix("allow-").replace("-", "_") for key in capability["permissions"]
                     if isinstance(key, str) and key.startswith("allow-")}
        self.assertEqual(registered, declared)
        self.assertEqual(declared, permitted)
        self.assertEqual({"read_first_canvas_probe", "read_first_canvas_observed"} & registered,
                         {"read_first_canvas_probe", "read_first_canvas_observed"})


    def test_agent_grant_mutations_are_not_webview_operations(self):
        source = (DESKTOP / "src/main.rs").read_text()
        enum = re.search(r"enum DraftOperation \{(.*?)\n\}", source, re.S)
        native = re.search(r"fn draft_request\((.*?)let state =", source, re.S)
        self.assertIsNotNone(enum)
        self.assertIsNotNone(native)
        for name in ("IssueEvidenceGrant", "RevokeEvidenceGrant"):
            with self.subTest(name=name):
                self.assertRegex(enum.group(1),r"#\[serde\(skip_deserializing\)\]\s+"+name+r",")
                self.assertIn("DraftOperation::"+name,native.group(1))
        self.assertIn("!draft_fixture_enabled(app)",native.group(1))

    def test_private_document_save_is_native_chooser_only(self):
        source=(DESKTOP/"src/main.rs").read_text()
        enum=re.search(r"enum DraftOperation \{(.*?)\n\}",source,re.S)
        chooser=re.search(r"async fn choose_local_artifact_destination\((.*?)\nfn draft_fixture_enabled",source,re.S)
        self.assertIsNotNone(enum)
        self.assertIsNotNone(chooser)
        self.assertRegex(enum.group(1),r"#\[serde\(skip_deserializing\)\]\s+SaveLocalArtifactDocument,")
        self.assertIn("gtk::FileChooserAction::SelectFolder",chooser.group(1))
        for exact in ("dialog.set_modal(true)", "dialog.set_local_only(true)", "dialog.set_select_multiple(false)",
                      "fs::symlink_metadata(&path)", "fs::canonicalize(&path)", "metadata.dev()", "metadata.ino()",
                      "DraftOperation::SaveLocalArtifactDocument"):
            self.assertIn(exact,chooser.group(1))
        review=re.search(r"struct LocalArtifactReview \{(.*?)\n\}",source,re.S)
        self.assertIsNotNone(review)
        self.assertNotIn("path",review.group(1))
        self.assertNotIn("document",review.group(1))

    def test_project_skill_path_is_native_chooser_only(self):
        source=(DESKTOP/"src/main.rs").read_text()
        enum=re.search(r"enum DraftOperation \{(.*?)\n\}",source,re.S)
        chooser=re.search(r"async fn choose_project_skill_folder\((.*?)\nfn draft_fixture_enabled",source,re.S)
        self.assertIsNotNone(enum)
        self.assertIsNotNone(chooser)
        self.assertRegex(enum.group(1),r"#\[serde\(skip_deserializing\)\]\s+SelectProjectSkillFolder,")
        for exact in ("dialog.set_modal(true)","dialog.set_local_only(true)","dialog.set_select_multiple(false)",
                      "fs::symlink_metadata(&path)","fs::canonicalize(&path)","info.dev()","info.ino()","info.uid()"):
            self.assertIn(exact,chooser.group(1))


    def test_backup_restore_is_native_folder_only(self):
        source=(DESKTOP/"src/main.rs").read_text()
        enum=re.search(r"enum DraftOperation \{(.*?)\n\}",source,re.S)
        self.assertIsNotNone(enum)
        for name in ("SelectLocalBackup","RestoreLocalBackup"):
            self.assertRegex(enum.group(1),r"#\[serde\(skip_deserializing\)\]\s+"+name+r",")
        review=re.search(r"struct LocalBackupReview \{(.*?)\}",source,re.S)
        self.assertEqual(review.group(1).strip(),"ticket: String, fingerprint: String")
        picker=source[source.index("fn private_backup_folder("):source.index("fn draft_fixture_enabled(")]
        for exact in ("gtk::FileChooserAction::SelectFolder","dialog.set_modal(true)","dialog.set_local_only(true)",
                      "dialog.set_select_multiple(false)","fs::symlink_metadata(path)","fs::canonicalize(path)",
                      "DraftOperation::SelectLocalBackup","DraftOperation::RestoreLocalBackup"):
            self.assertIn(exact,picker)


    def test_unsaved_draft_copy_is_native_only_selected_folder(self):
        source=(DESKTOP/"src/main.rs").read_text()
        writer=(DESKTOP/"src/local_draft_copy.rs").read_text()
        cmd=source[source.index("async fn save_unsaved_draft_copy("):source.index("fn draft_fixture_enabled(")]
        self.assertIn('private_backup_folder(&app,"Save unsaved draft copy","Save private draft copy")',cmd)
        self.assertIn("local_draft_copy::validate(&buffer)",cmd)
        self.assertNotIn("draft_request(",cmd)
        for exact in ("serde(deny_unknown_fields)","O_NOFOLLOW","O_EXCL","RENAME_NOREPLACE","same_parent","parent.starts_with(app_data)"):
            self.assertIn(exact,writer)
