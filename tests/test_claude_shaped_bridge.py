"""Synthetic layout tests, not a Claude Code invocation or support claim."""
from contextlib import contextmanager
import json
from pathlib import Path
import socket
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
import unittest

from engine.python.mcp_stdio import serve
from engine.python.skill_install import install

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from smoke_linux_claude_bridge import EDITOR, SEAT, TOOL, change_managed_entry, entry, selected_entry
from smoke_linux_mcp import _recv, _send


@contextmanager
def local_stdio(read):
    # Only local byte streams; no external listener, agent profile or credentials.
    client,server=socket.socketpair()
    errors=[]
    def run():
        try:
            with server, server.makefile("rb") as rx, server.makefile("w",encoding="utf-8") as tx:
                serve(rx,tx,read)
        except Exception as error:
            errors.append(error)
    worker=Thread(target=run,daemon=True)
    worker.start()
    try:
        with client.makefile("wb",buffering=0) as tx,client.makefile("rb",buffering=0) as rx:
            fd=SimpleNamespace(stdin=tx,stdout=rx)
            _send(fd,"initialize",1,{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"synthetic","version":"1"}})
            assert _recv(fd)["result"]["protocolVersion"]=="2025-06-18"
            _send(fd,"notifications/initialized")
            _send(fd,"tools/list",2)
            tools=_recv(fd)["result"]["tools"]
            assert [record["name"] for record in tools]==[TOOL] and tools[0]["annotations"]["readOnlyHint"] is True
            i=2
            def call(name,args):
                nonlocal i
                i+=1
                _send(fd,"tools/call",i,{"name":name,"arguments":args})
                reply=_recv(fd)
                assert reply["id"]==i
                return reply
            yield call
    finally:
        client.close()
        worker.join(timeout=4)
        assert not worker.is_alive() and not errors


class ClaudeSyntheticFixtureTest(unittest.TestCase):
    def test_project_binding_settings_and_managed_only_removal(self):
        with TemporaryDirectory() as work:
            home=Path(work)
            project=home/"allowed"/"same-name"
            other=home/"untrusted"/"same-name"
            project.mkdir(parents=True)
            other.mkdir(parents=True)
            (project/".codex").mkdir()
            (project/".claude").mkdir()
            codex=project/".codex/config.toml"
            claude=project/".claude/settings.local.json"
            codex.write_bytes(b"unchanged Codex settings")
            claude.write_bytes(b"unchanged Claude settings")
            for host in ("codex","claude-code"):
                revision=install("preview",host,str(project))["confirmation"]
                self.assertEqual(install("install",host,str(project),revision)["state"],"installed")
            original=project/".agents/skills/productbrain/SKILL.md"
            target=project/".claude/skills/productbrain/SKILL.md"
            self.assertEqual(original.read_bytes(),target.read_bytes())
            self.assertIn("renew the scoped access",(target.parent/"references/unavailable.md").read_text())
            app=home/"explicit-app"
            known=entry(app,home/"private-fixture-lease",home/"data",home/"runtime")
            unmanaged={"unrelated":{"type":"stdio","command":"not-executed","args":[]}}
            config=project/".mcp.json"
            config.write_text(json.dumps({"mcpServers":{**unmanaged,"productbrain":known}}))
            (other/".mcp.json").write_bytes(config.read_bytes())
            self.assertIsNone(selected_entry(other,project,known))
            self.assertEqual(selected_entry(project,project,known),known)
            self.assertIsNone(selected_entry(project,project,entry(app,home/"new-lease",home/"data",home/"runtime")))
            change_managed_entry(config,known)
            self.assertEqual(json.loads(config.read_text())["mcpServers"],unmanaged)
            self.assertIsNone(selected_entry(project,project,known))
            install("uninstall","claude-code",str(project))
            self.assertFalse(target.exists())
            self.assertTrue(original.is_file())
            self.assertEqual(codex.read_bytes(),b"unchanged Codex settings")
            self.assertEqual(claude.read_bytes(),b"unchanged Claude settings")

    def test_shared_exact_read_text_fallback_expiry_and_forged_approval(self):
        first,second="editor-fixture#text","seat-fixture#text"
        def permitted(expected,text):
            return lambda ref: {"reference":ref,"quote":text} if ref==expected else None
        with local_stdio(permitted(first,EDITOR)) as codex:
            original=codex(TOOL,{"reference":first})["result"]
        with local_stdio(permitted(first,EDITOR)) as synthetic_claude:
            self.assertEqual(synthetic_claude(TOOL,{"reference":first})["result"],original)
            self.assertEqual(original["structuredContent"]["quote"],EDITOR)
            self.assertEqual(original["content"],[{"type":"text","text":EDITOR}])
            self.assertTrue(synthetic_claude(TOOL,{"reference":second})["result"]["isError"])
            self.assertEqual(synthetic_claude("decision_confirm",{"approval":True})["error"]["code"],-32602)
        with local_stdio(permitted(second,SEAT)) as seat_lease:
            self.assertEqual(seat_lease(TOOL,{"reference":second})["result"]["structuredContent"]["quote"],SEAT)
            self.assertTrue(seat_lease(TOOL,{"reference":first})["result"]["isError"])
        with local_stdio(lambda _:None) as expired:
            denied=expired(TOOL,{"reference":first})["result"]
            self.assertTrue(denied["isError"])
            self.assertNotIn("structuredContent",denied)
            self.assertEqual(expired("decision_confirm",{"approval":True})["error"]["code"],-32602)
        with local_stdio(permitted(first,EDITOR)) as reloaded:
            self.assertEqual(reloaded(TOOL,{"reference":first})["result"],original)
