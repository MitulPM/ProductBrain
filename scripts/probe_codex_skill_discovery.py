"""No-model discovery probe for a locally installed Codex CLI."""
import json
import os
from pathlib import Path
import select
import shutil
import subprocess
import sys
from time import monotonic
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.python.skill_install import install  # noqa: E402


def probe(executable, env, project):
    with subprocess.Popen([executable, "app-server", "--listen", "stdio://"], env=env,
                          cwd=project, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, bufsize=0) as process:
        try:
            for payload in (
                {"id": 0, "method": "initialize",
                 "params": {"clientInfo": {"name": "productbrain-discovery", "version": "1"}}},
                {"method": "initialized"},
                {"id": 1, "method": "skills/list", "params": {"cwds": [str(project)]}},
            ):
                process.stdin.write((json.dumps({"jsonrpc": "2.0", **payload}) + "\n").encode())
            deadline = monotonic() + 8
            while select.select([process.stdout], [], [], max(0, deadline - monotonic()))[0] and monotonic() < deadline:
                line = process.stdout.readline()
                if not line:
                    break
                reply = json.loads(line)
                if reply.get("id") == 1:
                    return {s["name"]: s for row in reply["result"]["data"] for s in row["skills"]
                            if s["name"] in {"productbrain", "productbrain-graph"}}
            raise RuntimeError("Codex skills/list did not complete")
        finally:
            process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()


def main():
    executable = shutil.which("codex")
    if not executable:
        raise SystemExit("Codex is not installed; discovery not tested.")
    with TemporaryDirectory(prefix="pb-skill-probe-") as folder:
        root = Path(folder).resolve()
        home = root / "home"
        project = root / "project"
        home.mkdir(mode=0o700)
        project.mkdir(mode=0o700)
        env = {"PATH": os.defpath, "HOME": str(home), "CODEX_HOME": str(home)}
        subprocess.run(["git", "init", "-q", str(project)], check=True, env=env)
        skills = project / ".agents/skills"
        legacy = skills / "productbrain-graph"
        for directory in (skills.parent, skills, legacy):
            directory.mkdir(mode=0o700)
        (legacy / "SKILL.md").write_text(
            "---\nname: productbrain-graph\ndescription: Use for legacy graph-only requests.\n---\n")
        assert set(probe(executable, env, project)) == {"productbrain-graph"}
        args = ("codex", str(project))
        install("install", *args, install("preview", *args)["confirmation"])
        discovered = probe(executable, env, project)
        assert set(discovered) == {"productbrain", "productbrain-graph"}
        entry = discovered["productbrain"]
        assert entry["enabled"] and entry["path"] == str(project / ".agents/skills/productbrain/SKILL.md")
        assert "CSS-only" in entry["description"]
        install("uninstall", *args)
        assert set(probe(executable, env, project)) == {"productbrain-graph"}
    print("Real Codex skills/list: ProductBrain absent before install, enabled after, absent after uninstall; legacy retained. No model turn started.")


if __name__ == "__main__":
    main()
