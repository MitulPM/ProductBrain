from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
import os
from engine.python.local_skill_owner import LocalSkillOwner

class LocalSkillOwnerTests(TestCase):
    def test_native_selected_project_review_install_replay_inspect_remove(self):
        with TemporaryDirectory() as folder:
            root=Path(folder);workspace=root/"workspace";workspace.mkdir(mode=0o700)
            project=root/"project";project.mkdir(mode=0o700)
            other=root/"other";other.mkdir(mode=0o700)
            legacy=project/".agents/skills/productbrain-graph"
            for directory in (legacy.parent.parent,legacy.parent,legacy):
                directory.mkdir(mode=0o700)
            (legacy/"SKILL.md").write_text("legacy only")
            settings=project/".agents/settings.json";settings.write_text("unrelated")
            info=project.stat()
            chosen={"path":str(project),"device":info.st_dev,"inode":info.st_ino,
                    "uid":info.st_uid,"mode":info.st_mode&0o7777}
            owner=LocalSkillOwner(workspace)
            preview=owner.select(chosen)
            self.assertEqual(preview["state"],"preview")
            self.assertEqual(preview["legacy_unchanged"],[".agents/skills/productbrain-graph"])
            self.assertFalse(preview["data_access_granted"])
            ticket={key:preview[key] for key in ("ticket","confirmation","choice")}
            self.assertEqual(owner.apply(ticket)["state"],"installed")
            self.assertEqual(owner.apply(ticket),{"state":"unavailable"})
            removal=owner.inspect()
            self.assertEqual(removal["state"],"uninstall_preview")
            self.assertEqual(removal["receipt"]["version"],"1")
            self.assertEqual(owner.apply({key:removal[key] for key in ("ticket","confirmation","choice")})["state"],"uninstalled")
            self.assertFalse((legacy.parent/"productbrain").exists())
            self.assertEqual((legacy/"SKILL.md").read_text(),"legacy only")
            self.assertEqual(settings.read_text(),"unrelated")
            self.assertEqual(list(other.iterdir()),[])
            self.assertEqual(list(workspace.iterdir()),[])

    def test_wrong_project_identity_current_workspace_cancel_and_root_exchange(self):
        with TemporaryDirectory() as folder:
            root=Path(folder);workspace=root/"workspace";workspace.mkdir(mode=0o700)
            project=root/"project";project.mkdir(mode=0o700)
            owner=LocalSkillOwner(workspace)
            info=project.stat()
            chosen={"path":str(project),"device":info.st_dev,"inode":info.st_ino,
                    "uid":info.st_uid,"mode":info.st_mode&0o7777}
            self.assertEqual(owner.select({**chosen,"inode":info.st_ino+1}),{"state":"unavailable"})
            self.assertEqual(owner.select({**chosen,"path":str(workspace)}),{"state":"unavailable"})
            preview=owner.select(chosen);self.assertEqual(preview["state"],"preview")
            self.assertEqual(owner.select(None),{"state":"cancelled"})
            self.assertEqual(owner.apply({key:preview[key] for key in ("ticket","confirmation","choice")}),{"state":"unavailable"})
            preview=owner.select(chosen)
            project.rename(root/"moved");project.mkdir(mode=0o700)
            self.assertEqual(owner.apply({key:preview[key] for key in ("ticket","confirmation","choice")}),{"state":"unavailable"})
            self.assertEqual(list(project.iterdir()),[])
            self.assertEqual(list((root/"moved").iterdir()),[])
