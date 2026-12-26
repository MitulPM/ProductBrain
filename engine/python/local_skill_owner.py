"""Session-bound ordinary local project skill setup. No agent data grant."""
from pathlib import Path
from uuid import uuid4

if __package__:
    from .skill_install import install
else:
    from skill_install import install


class LocalSkillOwner:
    def __init__(self,workspace):
        self.workspace=Path(workspace).resolve(strict=True)
        self.selected=None
        self.pending=None

    def close(self):
        self.selected=None;self.pending=None
        return {"state":"cancelled"}

    def select(self,value):
        self.close()
        try:
            if value is None:return {"state":"cancelled"}
            if type(value) is not dict or set(value)!={"path","device","inode","uid","mode"} or type(value["path"]) is not str:
                raise ValueError("Select an exact project folder.")
            identity=tuple(value[key] for key in ("device","inode","uid","mode"))
            if any(type(item) is not int or item<0 for item in identity):raise ValueError("Select an exact project identity.")
            root=Path(value["path"])
            if (not root.is_absolute() or root.resolve(strict=True)!=root or root in (Path("/"),Path.home().resolve(strict=True),self.workspace)
                    or root in self.workspace.parents or self.workspace in root.parents):
                raise ValueError("Choose a separate project folder, not your home or ProductBrain workspace.")
            self.selected=(str(root),identity)
            return self.inspect()
        except (OSError,ValueError,RuntimeError):
            self.close()
            return {"state":"unavailable"}

    def inspect(self):
        self.pending=None
        if self.selected is None:return {"state":"unavailable"}
        project,identity=self.selected
        try:
            try:
                result=install("preview","codex",project,expected_root=identity);choice="install"
            except ValueError as error:
                if "productbrain already exists" not in str(error):raise
                result=install("preview_uninstall","codex",project,expected_root=identity);choice="uninstall"
            ticket=uuid4().hex
            self.pending=(ticket,result["confirmation"],choice)
            return {**result,"ticket":ticket,"choice":choice,"project":project,"project_name":Path(project).name,
                    "data_access_granted":False}
        except (ValueError,OSError,RuntimeError):
            return {"state":"unavailable"}

    def apply(self,value):
        pending,self.pending=self.pending,None
        try:
            if self.selected is None or pending is None or type(value) is not dict or set(value)!={"ticket","confirmation","choice"}:
                raise ValueError("Review the exact project setup first.")
            if (value["ticket"],value["confirmation"],value["choice"])!=pending:
                raise ValueError("Review the exact project setup again.")
            project,identity=self.selected
            result=install(pending[2],"codex",project,pending[1],expected_root=identity)
            return {**result,"data_access_granted":False,"host_settings_changed":False}
        except (OSError,ValueError,RuntimeError):
            return {"state":"unavailable"}
