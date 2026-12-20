"""Synthetic Claude Code project layout + actual ProductBrain stdio. Never launches an agent host."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from time import sleep, time
import tomllib

from smoke_linux_codex import connector as codex_connector, write_lease
from smoke_linux_mcp import _recv, _send
from smoke_linux_workspace import report as owner_report

TOOL = "productbrain_context_read"
MCP = ".mcp.json"
EDITOR = "Existing paid editors retain edit rights.\r\n"
SEAT = "Guest comments must not create a paid seat.\r\n"


def entry(app, lease, data, runtime):
    return {"type":"stdio", "command":str(app),"args":["mcp","serve"],
            "env":{"PB_MCP_LEASE_FILE":str(lease),"XDG_DATA_HOME":str(data),"XDG_RUNTIME_DIR":str(runtime)}}


def selected_entry(project, chosen, expected):
    """Fixture loader only. No real Claude configuration is read or changed."""
    try:
        if project != chosen or project.resolve(strict=True) != chosen:
            return None
        source=project/MCP
        if source.is_symlink() or not source.is_file():
            return None
        with source.open("rb") as stream:
            raw=stream.read(4097)
        if len(raw)>4096:
            return None
        data=json.loads(raw)
        supplied=data.get("mcpServers",{}).get("productbrain")
        return supplied if supplied==expected else None
    except (OSError,ValueError,AttributeError,TypeError):
        return None


def change_managed_entry(config, known, replacement=None):
    """Update one synthetic fixture entry, refusing a change to its expected bytes."""
    if config.is_symlink():
        raise ValueError("The synthetic host binding changed.")
    data=json.loads(config.read_text())
    servers=data["mcpServers"]
    if servers.get("productbrain")!=known:
        raise ValueError("The synthetic host binding changed.")
    if replacement is None:
        del servers["productbrain"]
    else:
        servers["productbrain"]=replacement
    config.write_text(json.dumps(data,sort_keys=True))


@contextmanager
def bridge(config, project, profile, launch):
    # Deliberately allowlist only a new temporary home/runtime and the
    # selected fixture's binding. No provider credentials or host settings.
    if not launch:
        raise ValueError("No authorized synthetic binding.")
    environment={"HOME":str(profile),"TMPDIR":str(profile),**config["env"]}
    with subprocess.Popen([config["command"],*config["args"]],cwd=project,
        env=environment,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,bufsize=0) as client:
        try:
            _send(client,"initialize",1,{"protocolVersion":"2025-06-18","capabilities":{},
                                       "clientInfo":{"name":"synthetic-host-fixture","version":"1"}})
            hello=_recv(client)
            assert hello.get("id")==1 and hello.get("result",{}).get("protocolVersion")=="2025-06-18"
            _send(client,"notifications/initialized")
            _send(client,"tools/list",2)
            tools=_recv(client)["result"]["tools"]
            assert len(tools)==1 and tools[0]["name"]==TOOL and tools[0]["annotations"]["readOnlyHint"] is True
            number=2
            def call(method,arguments=None):
                nonlocal number
                number+=1
                _send(client,"tools/call",number,{"name":method,"arguments":arguments})
                reply=_recv(client)
                assert reply.get("id")==number
                return reply
            yield call
            client.stdin.close()
            assert client.wait(timeout=10)==0
        finally:
            if client.poll() is None:
                client.kill()
                client.wait(timeout=5)


def run(app, root):
    binary=Path(app).resolve(strict=True)
    root=root.resolve(strict=True)
    runtime=Path(os.environ["XDG_RUNTIME_DIR"]).resolve(strict=True)
    # Distinct temporary project and profile directories, including a second
    # project with the same leaf name. No personal dotfiles are read.
    with TemporaryDirectory(prefix="pb-claude-shaped-",dir="/tmp") as folder:
        base=Path(folder)
        chosen=base/"selected"/"project"
        wrong=base/"different"/"project"
        home=base/"home"
        for directory in (chosen,wrong,home):
            directory.mkdir(parents=True,mode=0o700)
        for folder_name in (".agents", ".codex", ".claude"):
            (chosen/folder_name).mkdir(mode=0o700)
        codex_settings=chosen/".codex/config.toml"
        codex_settings.write_bytes(b'[settings]\nlocal_fixture = true\n')
        claude_settings=chosen/".claude/settings.local.json"
        claude_settings.write_bytes(b'{"fixtureUserPreference":true}')
        old=(codex_settings.read_bytes(),claude_settings.read_bytes())
        config=chosen/MCP
        unmanaged={"not-run":{"type":"stdio","command":"fixture-not-executed","args":[]}}
        native_env={"HOME":str(home),"XDG_DATA_HOME":str(root),"XDG_RUNTIME_DIR":str(runtime),"TMPDIR":str(home)}
        owner_env=dict(native_env)
        for key,label in (("XDG_CACHE_HOME","cache"),("XDG_CONFIG_HOME","config")):
            private=home/label
            private.mkdir(mode=0o700)
            owner_env[key]=str(private)
        for key in ("DISPLAY","WAYLAND_DISPLAY","DBUS_SESSION_BUS_ADDRESS","XAUTHORITY"):
            if key in os.environ:
                owner_env[key]=os.environ[key]
        with subprocess.Popen([str(binary),"--draft-smoke-mcp-host-hold"],cwd=chosen,env=owner_env,
                              stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,bufsize=0) as owner:
            try:
                ready=owner_report(owner,b"PRODUCTBRAIN_DRAFT ")
                assert ready["state"]=="mcp_host_ready" and len(ready["case"])==32
                lease,second,expired=(base/name for name in ("valid-lease","seat-lease","expired-lease"))
                for path,key in ((lease,"token"),(second,"second_token"),(expired,"expired_token")):
                    write_lease(path,ready[key])
                reference,other=ready["reference"],ready["second_reference"]
                assert reference!=other
                targets={}
                for host,location in (("codex",".agents/skills"),("claude-code",".claude/skills")):
                    command=[str(binary),"skill"]
                    preview=subprocess.run([*command,"preview",host,str(chosen)],env=native_env,capture_output=True,check=True,timeout=15)
                    confirm=json.loads(preview.stdout)["confirmation"]
                    installed=subprocess.run([*command,"install",host,str(chosen),confirm],env=native_env,
                                             capture_output=True,check=True,timeout=15)
                    assert json.loads(installed.stdout)["state"]=="installed"
                    targets[host]=chosen/location/"productbrain"
                assert (targets["codex"]/"SKILL.md").read_bytes()==(targets["claude-code"]/"SKILL.md").read_bytes()
                fallback=(targets["claude-code"]/"references/unavailable.md").read_text()
                assert "renew the scoped access" in fallback and "no ProductBrain evidence was read" in fallback
                # A synthetic Codex-shaped entry uses the same documented stdio
                # operation. This is not a second real Codex qualification.
                codex_shape=tomllib.loads(codex_connector(chosen,binary,lease,root,runtime))["mcp_servers"]["productbrain"]
                with bridge(codex_shape,chosen,home,True) as call:
                    first=call(TOOL,{"reference":reference})["result"]
                assert first["structuredContent"]=={"reference":reference,"quote":EDITOR}
                approved=entry(binary,lease,root,runtime)
                with config.open("x") as stream:
                    json.dump({"mcpServers":{**unmanaged,"productbrain":approved}},stream,sort_keys=True)
                assert not any(ready[key] in config.read_text() for key in ("token","second_token","expired_token"))
                assert selected_entry(wrong,chosen,approved) is None
                with bridge(approved,chosen,home,selected_entry(chosen,chosen,approved)) as call:
                    assert call(TOOL,{"reference":reference})["result"]==first
                    assert call(TOOL,{"reference":other})["result"]["isError"] is True
                    assert call("decision_confirm",{"approval":True,"button":"approve"})["error"]["code"]==-32602
                seat_only=entry(binary,second,root,runtime)
                change_managed_entry(config,approved,seat_only)
                with bridge(seat_only,chosen,home,selected_entry(chosen,chosen,seat_only)) as call:
                    assert call(TOOL,{"reference":other})["result"]["structuredContent"]=={"reference":other,"quote":SEAT}
                    assert call(TOOL,{"reference":reference})["result"]["isError"] is True
                expiry=entry(binary,expired,root,runtime)
                change_managed_entry(config,seat_only,expiry)
                delay=ready["expires"]-time()
                assert delay<=2
                if delay>0:
                    sleep(delay+0.05)
                with bridge(expiry,chosen,home,selected_entry(chosen,chosen,expiry)) as call:
                    denied=call(TOOL,{"reference":reference})["result"]
                    assert denied.get("isError") is True and "structuredContent" not in denied
                    assert call("decision_confirm",{"approval":True})["error"]["code"]==-32602
                change_managed_entry(config,expiry,approved)
                with bridge(approved,chosen,home,selected_entry(chosen,chosen,approved)) as call:
                    assert call(TOOL,{"reference":reference})["result"]==first
                assert owner.poll() is None
                preserved=(targets["codex"]/"SKILL.md").read_bytes()
                change_managed_entry(config,approved)
                assert json.loads(config.read_text())["mcpServers"]==unmanaged
                assert selected_entry(chosen,chosen,approved) is None
                removal=subprocess.run([str(binary),"skill","uninstall","claude-code",str(chosen)],env=native_env,
                                       capture_output=True,check=True,timeout=15)
                assert json.loads(removal.stdout)["state"]=="uninstalled"
                assert not targets["claude-code"].exists()
                assert (targets["codex"]/"SKILL.md").read_bytes()==preserved
                assert (codex_settings.read_bytes(),claude_settings.read_bytes())==old
                print("Installed local bridge, synthetic Claude Code layout: exact shared passages, read-only tools, expiry/forgery denied, managed entry removed. No Claude host or model invoked.")
                return {"case":ready["case"],"actual_claude_host":False}
            finally:
                if owner.poll() is None:
                    owner.kill()
                    owner.wait(timeout=5)
