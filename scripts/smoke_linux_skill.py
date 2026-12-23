"""Drive the actual packaged installer in an isolated project, with display disabled."""
import json
import os
from pathlib import Path
import subprocess
import tempfile


def run(binary, root):
    with tempfile.TemporaryDirectory(prefix="productbrain-skill-", dir=root) as folder:
        project = Path(folder)
        locations = {"codex": ".agents/skills", "claude-code": ".claude/skills"}
        env = {k: v for k, v in os.environ.items() if k not in {"DISPLAY", "WAYLAND_DISPLAY"}}

        def call(action, host, *extra, code=0):
            result = subprocess.run([binary, "skill", action, host, folder, *extra], env=env,
                                    capture_output=True, text=True, timeout=30)
            reply=json.loads(result.stdout)
            assert result.returncode == code, (action,host,result.returncode,
                {key:reply.get(key) for key in ("state","reason")})
            return reply

        for host, location in locations.items():
            parent = project / location
            legacy = parent / "productbrain-graph"
            # mkdir(parents=True, mode=0o700) sets that mode only on
            # the leaf; ambient umask 0002 can make implicit ancestors
            # group-writable. Build each disposable host directory
            # explicitly, without changing the installer's refusal policy.
            for directory in (parent.parent,parent,legacy):
                directory.mkdir(mode=0o700)
            (legacy / "SKILL.md").write_text("Existing graph workflow.")
            settings = parent.parent / "settings.json"
            settings.write_text("{}")
            preview = call("preview", host)
            assert preview["legacy_unchanged"] == [f"{location}/productbrain-graph"]
            assert len(preview["diff"]) == 4 and not (parent / "productbrain").exists()
            target = parent / "productbrain"
            assert call("install", host, "stale", code=2)["state"] == "refused"
            saved = call("install", host, preview["confirmation"])
            assert saved["receipt"]["version"] == "1"
            assert "name: productbrain\n" in (target / "SKILL.md").read_text()
            read = target / "references/read.md"
            original = read.read_bytes()
            assert b"productbrain_context_read" in original
            settings.write_text('{"user-edit":true}')
            read.write_text("a user edit inside the installed skill")
            assert call("uninstall", host, code=2)["state"] == "refused"
            assert read.read_text() == "a user edit inside the installed skill"
            read.write_bytes(original)
            assert call("uninstall", host)["state"] == "uninstalled"
            assert not target.exists() and settings.read_text() == '{"user-edit":true}'
            assert (legacy / "SKILL.md").read_text() == "Existing graph workflow."
    print("Installed skill: project diff, versioned receipt, protected user edits, legacy skill retained, clean uninstall in disposable Codex and Claude Code layouts.")
