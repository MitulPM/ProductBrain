"""Use the real Codex app-server as a host. No model turn or account is used."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import select
import subprocess
import tempfile
from time import monotonic, sleep, time

from smoke_linux_workspace import report as owner_report

TOOL = "productbrain_context_read"


class HostUnavailable(RuntimeError):
    """The host could not perform the requested operation."""


@contextmanager
def codex(executable, profile, cwd, *, on_start=None):
    private_runtime = profile / "run"
    private_runtime.mkdir(mode=0o700, exist_ok=True)
    config = {
        "HOME": str(profile), "CODEX_HOME": str(profile),
        "PATH": os.environ["PATH"], "TMPDIR": "/tmp", "XDG_RUNTIME_DIR": str(private_runtime),
    }
    with tempfile.TemporaryFile() as diagnostics, subprocess.Popen(
        [str(executable), "app-server", "--listen", "stdio://"], cwd=cwd, env=config,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=diagnostics,
    ) as child:
        sequence = 0
        buffer = b""

        def request(method, params=None, *, notification=False):
            nonlocal sequence, buffer
            sequence += 1
            msg = {"jsonrpc": "2.0", "method": method}
            if not notification:
                msg["id"] = sequence
            if params is not None:
                msg["params"] = params
            child.stdin.write((json.dumps(msg) + "\n").encode())
            child.stdin.flush()
            if notification:
                return None
            deadline = monotonic() + 20
            while monotonic() < deadline:
                if b"\n" not in buffer:
                    if not select.select([child.stdout], [], [], max(0, deadline - monotonic()))[0]:
                        break
                    chunk = os.read(child.stdout.fileno(), 65536)
                    if not chunk:
                        break
                    buffer += chunk
                    if len(buffer) > 2**20:
                        raise HostUnavailable("Codex returned an oversized response.")
                    continue
                line, buffer = buffer.split(b"\n", 1)
                reply = json.loads(line)
                if reply.get("id") == sequence:
                    return reply
            raise HostUnavailable(f"Codex did not respond to {method}.")

        try:
            if on_start is not None:
                on_start(child.pid)
            hello = request("initialize", {"clientInfo": {"name": "productbrain-local-smoke", "version": "1"}})
            assert "result" in hello, "Codex could not initialize."
            request("initialized", notification=True)
            yield request, hello["result"].get("userAgent", "unknown")
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=4)


def selected_tools(request, thread=None):
    params = {"serverName": "productbrain", "limit": 10}
    if thread is not None:
        params["threadId"] = thread
    result = request("mcpServerStatus/list", params)
    if "result" not in result:
        raise HostUnavailable("Codex could not list the selected connector.")
    return {name for server in result["result"]["data"] if server["name"] == "productbrain"
            for name in server["tools"]}


def connector(project, app, lease, data, runtime):
    # No grant bytes enter host configuration or subprocess arguments.
    attrs = (f"command = {json.dumps(str(app))}", 'args = ["mcp", "serve"]',
             f"cwd = {json.dumps(str(project))}", "startup_timeout_sec = 8", "tool_timeout_sec = 10")
    return ("[mcp_servers.productbrain]\n" + "\n".join(attrs) +
            "\n\n[mcp_servers.productbrain.env]\n" +
            f"PB_MCP_LEASE_FILE = {json.dumps(str(lease))}\n" +
            f"XDG_DATA_HOME = {json.dumps(str(data))}\n" +
            f"XDG_RUNTIME_DIR = {json.dumps(str(runtime))}\n")


def start_thread(request, project):
    response = request("thread/start", {
        "cwd": str(project), "ephemeral": True, "approvalPolicy": "never", "sandbox": "read-only",
    })
    if "error" in response:
        error = response["error"]
        # This diagnostic concerns a disposable host only. It contains no token.
        raise HostUnavailable(f"Codex could not start the isolated read-only thread: {error.get('message')}")
    return response["result"]["thread"]["id"]


def write_lease(path, token):
    assert isinstance(token, str) and len(token) == 64
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as stream:
        stream.write(token)


def host_read(call, thread, reference):
    return call("mcpServer/tool/call", {
        "threadId": thread, "server": "productbrain", "tool": TOOL,
        "arguments": {"reference": reference},
    })["result"]


def run(app, root, executable):
    binary = Path(app).resolve(strict=True)
    host = Path(executable).absolute()
    runtime = Path(os.environ["XDG_RUNTIME_DIR"])
    with tempfile.TemporaryDirectory(prefix="pbc-", dir="/tmp") as folder:
        base = Path(folder)
        project = base / "selected"
        wrong = base / "same-project-name"
        profile = base / "codex-home"
        for directory in (project, wrong, profile):
            directory.mkdir(mode=0o700)
        for directory in (project, wrong):
            subprocess.run(["git", "init", "-q", str(directory)], check=True)
        settings = profile / "config.toml"
        user_settings = (
            'model_reasoning_effort = "low"\n' +
            f'\n[projects.{json.dumps(str(project))}]\ntrust_level = "trusted"\n'
        )
        settings.write_text(user_settings)
        lease = base / "lease"
        second_lease = base / "second-lease"
        expired_lease = base / "expired-lease"
        with subprocess.Popen([str(binary), "--draft-smoke-mcp-host-hold"], stdout=subprocess.PIPE, bufsize=0) as owner:
            try:
                report = owner_report(owner, b"PRODUCTBRAIN_DRAFT ")
                assert report.get("state") == "mcp_host_ready"
                ref = report["reference"]
                case = report["case"]
                assert isinstance(case, str) and len(case) == 32
                second_ref = report["second_reference"]
                assert second_ref != ref
                write_lease(lease, report["token"])
                write_lease(second_lease, report["second_token"])
                write_lease(expired_lease, report["expired_token"])
                preview = subprocess.run([binary, "skill", "preview", "codex", project],
                                         capture_output=True, check=True, timeout=20)
                confirmation = json.loads(preview.stdout)["confirmation"]
                subprocess.run([binary, "skill", "install", "codex", project, confirmation],
                               capture_output=True, check=True, timeout=20)
                directory = project / ".codex"
                directory.mkdir(mode=0o700)
                binding = directory / "config.toml"
                content = connector(project, binary, lease, root, runtime)
                assert all(report[name] not in content for name in ("token", "second_token", "expired_token"))
                binding.write_text(content)
                try:
                    with codex(host, profile, project) as (call, version):
                        skills = call("skills/list", {"cwds": [str(project)]})["result"]["data"]
                        found = [entry for group in skills for entry in group["skills"]
                                 if entry["name"] == "productbrain" and entry["enabled"]]
                        assert len(found) == 1 and Path(found[0]["path"]) == (
                            project / ".agents/skills/productbrain/SKILL.md")
                        thread = start_thread(call, project)
                        assert selected_tools(call, thread) == {TOOL}

                        original = host_read(call, thread, ref)
                        assert original["structuredContent"] == {
                            "reference": ref, "quote": "Existing paid editors retain edit rights.\r\n"}
                        assert host_read(call, thread, second_ref).get("isError") is True
                        assert host_read(call, thread, "other#text").get("isError") is True
                        refused = call("mcpServer/tool/call", {
                            "threadId": thread, "server": "productbrain", "tool": "decision_confirm",
                            "arguments": {"approval": True},
                        })
                        assert "error" in refused or refused.get("result", {}).get("isError") is True
                        assert host_read(call, thread, ref) == original and owner.poll() is None
                    binding.write_text(connector(project, binary, second_lease, root, runtime))
                    with codex(host, profile, project) as (call, _):
                        thread = start_thread(call, project)
                        assert host_read(call, thread, second_ref)["structuredContent"] == {
                            "reference": second_ref, "quote": "Guest comments must not create a paid seat.\r\n"}
                        assert host_read(call, thread, ref).get("isError") is True
                    delay = report["expires"] - time()
                    assert delay <= 2, "Fixture lease was not constrained to expire."
                    if delay > 0:
                        sleep(delay + 0.05)
                    binding.write_text(connector(project, binary, expired_lease, root, runtime))
                    with codex(host, profile, project) as (call, _):
                        thread = start_thread(call, project)
                        assert selected_tools(call, thread) == {TOOL}
                        denied = host_read(call, thread, ref)
                        assert denied.get("isError") is True and "structuredContent" not in denied
                    # Reopen with the separately valid owner-issued lease. No
                    # widening, automatic renewal, or reinterpretation of expiry.
                    binding.write_text(content)
                    with codex(host, profile, project) as (call, _):
                        thread = start_thread(call, project)
                        assert host_read(call, thread, ref) == original and owner.poll() is None
                    with codex(host, profile, wrong) as (call, _):
                        wrong_thread = start_thread(call, wrong)
                        assert selected_tools(call, wrong_thread) == set()
                    # Missing installed command does not find a substitute or disclose evidence.
                    binding.write_text(connector(project, base / "missing-productbrain", lease, root, runtime))
                    with codex(host, profile, project) as (call, _):
                        broken_thread = start_thread(call, project)
                        assert selected_tools(call, broken_thread) == set()
                finally:
                    binding.unlink()
                    subprocess.run([binary, "skill", "uninstall", "codex", project],
                                   capture_output=True, check=True, timeout=20)
                with codex(host, profile, project) as (call, _):
                    thread = start_thread(call, project)
                    assert selected_tools(call, thread) == set()
                assert settings.read_text() == user_settings
                print(f"Installed Codex host {version}: two independently scoped exact reads, crossed reference "
                      "and forged owner action refused; expired lease refused, owner-issued access restored the "
                      "same quote; separate project and missing binary have no tool; settings preserved. No model turn.")
                return {"case": case, "observed": True}
            finally:
                if owner.poll() is None:
                    owner.kill()
                    owner.wait(timeout=5)
