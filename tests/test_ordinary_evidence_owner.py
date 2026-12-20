"""Ordinary desktop-owner acceptance over private Unix IPC; not a packaged GUI test."""
import base64
from contextlib import contextmanager
import errno
import json
import os
from pathlib import Path
import secrets
import select
import socket
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from engine.python.draft_api import action as draft_action
from engine.python.evidence_api import action as evidence_action
from engine.python.evidence_store import EvidenceStore
from engine.python.overview_api import action as overview_action

if sys.platform == "linux":
    from engine.python.workspace_ipc import LocalPeerError, MAX_DESKTOP_FRAME, VERSION, _read_frame, _require_peer, _send_frame


@unittest.skipUnless(sys.platform == "linux", "Linux workspace-owner IPC")
class OrdinaryEvidenceOwner(unittest.TestCase):
    @contextmanager
    def owner(self, workspace, runtime):
        env = {key: value for key, value in os.environ.items() if not key.startswith("PRODUCTBRAIN_")}
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        with subprocess.Popen(
            [sys.executable, "-m", "engine.python.handshake", "--workspace-owner"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=env, cwd=Path(__file__).resolve().parents[1],
        ) as child:
            try:
                boot = {"workspace": str(workspace), "runtime": str(runtime)}
                child.stdin.write(json.dumps(boot).encode() + b"\n")
                child.stdin.flush()
                self.assertTrue(select.select([child.stdout], [], [], 5)[0], "owner did not report startup")
                line = child.stdout.readline()
                self.assertTrue(line, "owner exited without startup acknowledgment")
                ready = json.loads(line)
                self.assertEqual(ready["state"], "owned")
                self.assertEqual(ready["pid"], child.pid)
                # Only this test's private, disposable owner record; matches native entry.
                rendezvous = workspace / ".productbrain.owner.json"
                self.assertEqual(rendezvous.stat().st_mode & 0o777, 0o600)
                key = json.loads(rendezvous.read_text(encoding="utf-8"))["desktop_key"]
                base = {"version": VERSION, "workspace": ready["workspace"], "incarnation": ready["incarnation"]}

                def invoke(operation, value, *, mode="owner"):
                    nonce = secrets.token_hex(16)
                    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as stream:
                        stream.settimeout(4)
                        stream.connect(ready["endpoint"])
                        _require_peer(stream, child.pid)
                        packet = dict(base, operation=operation, value=value, nonce=nonce)
                        if mode == "owner":
                            packet["key"] = key
                        elif mode == "wrong_key":
                            packet["key"] = "0" * 32
                        _send_frame(stream, packet, MAX_DESKTOP_FRAME)
                        reply = _read_frame(stream, MAX_DESKTOP_FRAME)
                    self.assertEqual({k: v for k, v in reply.items() if k != "value"},
                                     dict(base, operation=operation + "_result", nonce=nonce))
                    return reply["value"]

                yield invoke
                child.stdin.close()
                self.assertEqual(child.wait(timeout=5), 0)
                self.assertFalse(rendezvous.exists())
                self.assertFalse(Path(ready["endpoint"]).exists())
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait(timeout=5)

    @staticmethod
    @contextmanager
    def direct_actions(workspace, _runtime):
        def invoke(operation, payload):
            if operation == "read_overview":
                return overview_action(workspace, payload)
            action = evidence_action if operation in {"add_evidence", "read_evidence", "search_evidence_attachments"} else draft_action
            return action(workspace, operation, payload)
        yield invoke

    def test_ordinary_storage_actions_reopen_original_and_preserve_draft(self):
        self.exercise(self.direct_actions)

    def test_ordinary_owner_ipc_reopens_original_after_owner_restart(self):
        # An explicitly socket-disabled executor can still run the real storage
        # acceptance above. Do not replace failed owner startup with a mock.
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM):
                pass
        except OSError as error:
            if error.errno in {errno.EPERM, errno.EACCES}:
                self.skipTest("local environment denies AF_UNIX sockets; ordinary owner IPC not exercised")
            raise
        self.exercise(self.owner, owner_boundary=True)

    def test_selected_attachment_search_sqlite_without_owner_process(self):
        self.exercise_search(self.direct_actions)

    def test_selected_attachment_search_requires_native_owner_and_reopens_after_restart(self):
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM):
                pass
        except OSError as error:
            if error.errno in {errno.EPERM, errno.EACCES}:
                self.skipTest("local environment denies AF_UNIX sockets; ordinary owner IPC not exercised")
            raise
        self.exercise_search(self.owner, owner_boundary=True)

    def exercise_search(self, launch, *, owner_boundary=False):
        operation = "search_evidence_attachments"
        with TemporaryDirectory(prefix="pb-owner-") as directory:
            root = Path(directory)
            workspace, runtime = root / "workspace", root / "runtime"
            workspace.mkdir(mode=0o700)
            runtime.mkdir(mode=0o700)
            evidence_path = workspace / "evidence-v1.sqlite3"
            draft_path = workspace / "drafts-v1.sqlite3"
            with launch(workspace, runtime) as invoke:
                missing_scope = {"product":"0" * 32, "query":"guests",
                                 "selections":[{"reference":"absent#text","source_id":"1" * 32}]}
                self.assertEqual(invoke(operation, missing_scope), {"state":"missing"})
                self.assertFalse(draft_path.exists())
                self.assertFalse(evidence_path.exists())
                product = invoke("read_draft", None)["record"]["product"]

                def attach(contents, replaces=None):
                    result = invoke("add_evidence", {"caption":"rules.md",
                        "bytes":base64.b64encode(contents).decode(), "replaces":replaces})
                    self.assertEqual(result["state"], "added")
                    reference = result["reference"]
                    opened = invoke("read_evidence", {"reference":reference,"start_line":None,"end_line":None})
                    self.assertEqual(opened["state"], "passage")
                    return {"reference":reference,"source_id":opened["passage"]["source_id"]}

                old = attach(b"guest refund promise\r\n")
                exact = "Only guests can comment on a Cafe\u0301 invitation.\r\n".encode()
                current = attach(b"Rules\r\n" + exact + b"Guests can read\r", old["reference"])
                other = attach(b"Overview\n" + b"Guests can comment.\n" * 13)
                damaged = attach(b"non-matching text\n")

            # Controlled fixture corruption and foreign-product data, not a
            # write path offered by the operation being tested.
            with sqlite3.connect(evidence_path, isolation_level=None) as db:
                before = db.execute("SELECT source_id FROM evidence_revisions WHERE revision=?",
                                    (damaged["reference"].split("#")[0],)).fetchone()
                self.assertEqual(before, (damaged["source_id"],))
                db.execute("UPDATE evidence_revisions SET content_sha='invalid' WHERE source_id=?",
                           (damaged["source_id"],))
                foreign_reference = EvidenceStore(db).ingest("1" * 32, "rules.md", b"Guests can comment.\n")
                foreign_id = db.execute("SELECT source_id FROM evidence_revisions WHERE revision=?",
                                        (foreign_reference.split("#")[0],)).fetchone()[0]
            foreign = {"reference":foreign_reference, "source_id":foreign_id}
            state_before = (evidence_path.read_bytes(), draft_path.read_bytes())
            with launch(workspace, runtime) as invoke:
                def search(query, selections, **extra):
                    return invoke(operation, {"product":product, "query":query,
                                              "selections":selections, **extra})

                self.assertEqual(search("CAFÉ comment",[current]),
                    {"state":"matches","hits":[{"reference":current["reference"],"source_id":current["source_id"],
                                           "start_line":2,"end_line":2}],"truncated":False})
                opened = invoke("read_evidence", {"reference":current["reference"],"start_line":2,"end_line":2})
                self.assertEqual(base64.b64decode(opened["passage"]["bytes"]), exact)
                self.assertEqual(opened["passage"]["source_id"], current["source_id"])
                self.assertEqual(search("refund",[current]), {"state":"matches","hits":[],"truncated":False})
                self.assertEqual(search("refund",[old])["hits"][0]["reference"], old["reference"])
                self.assertEqual(search("guests",[current, other])["hits"][0]["reference"], current["reference"])
                bounded = search("guests",[other])
                self.assertEqual((len(bounded["hits"]),bounded["truncated"]), (12,True))
                for selections, expected in [
                    ([current,foreign],"missing"),
                    ([current,damaged],"damaged"),
                    ([{**current,"source_id":other["source_id"]}],"missing"),
                    ([{**current,"reference":"latest"}],"invalid_locator"),
                    ([current,current],"invalid_locator"),
                    ([current]*7,"invalid"),
                    ([],"invalid"),
                ]:
                    self.assertEqual(search("guests",selections), {"state":expected})
                for query in ("", "x"*193, "_", "a\0b", " ".join(map(str,range(13)))):
                    self.assertEqual(search(query,[current]), {"state":"invalid"})
                self.assertEqual(search("guests",[current], product="1" * 32), {"state":"missing"})
                self.assertEqual(search("guests",[current], root_path="/tmp"), {"state":"invalid"})
                if owner_boundary:
                    payload = {"product":product,"query":"guests","selections":[current]}
                    for mode in ("no_key", "wrong_key"):
                        with self.assertRaises((LocalPeerError, EOFError, ConnectionResetError)):
                            invoke(operation, payload, mode=mode)
                    self.assertEqual(search("guests",[current])["state"], "matches")
            self.assertEqual((evidence_path.read_bytes(), draft_path.read_bytes()), state_before)

    def test_owner_staged_review_retires_exact_capability_without_approving(self):
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM):
                pass
        except OSError as error:
            if error.errno in {errno.EPERM, errno.EACCES}:
                self.skipTest("local environment denies AF_UNIX sockets; ordinary owner IPC not exercised")
            raise
        with TemporaryDirectory(prefix="pb-discovery-owner-") as directory:
            root = Path(directory)
            workspace, runtime, chosen = root / "workspace", root / "runtime", root / "chosen"
            for item in (workspace, runtime, chosen):
                item.mkdir(mode=0o700)
            exact = "Earlier invite rules — keep this wording.\r\n".encode()
            (chosen / "policy.md").write_bytes(b"Draft source\r\n" + exact)
            stage_path = workspace / "discovery-staging-v1.sqlite3"
            with self.owner(workspace, runtime) as invoke:
                invoke("read_draft", None)
                # This source test deliberately passes the path that a native
                # picker would return; it does not exercise the picker itself.
                preview = invoke("discover_preview", {"path":str(chosen)})
                self.assertEqual(preview["state"], "preview")
                selection = {"selection":preview["selection"]}
                step = invoke("discover_step", selection)
                self.assertEqual(step["state"], "staging")
                locator = {**selection, "staged":step["files"][0]["staged"], "start_line":2, "end_line":2}
                before = stage_path.read_bytes()
                for mode in ("no_key", "wrong_key"):
                    with self.assertRaises((LocalPeerError, EOFError, ConnectionResetError)):
                        invoke("inspect_staged_source", locator, mode=mode)
                moved = chosen.rename(root / "moved")
                viewed = invoke("inspect_staged_source", locator)
                self.assertEqual(viewed["state"], "staged_passage")
                self.assertEqual(base64.b64decode(viewed["passage"]["bytes"], validate=True), exact)
                self.assertEqual(stage_path.read_bytes(), before)
                self.assertFalse((workspace / "evidence-v1.sqlite3").exists())
                self.assertEqual(invoke("discover_discard", selection), {"state":"discarded"})
                self.assertEqual(invoke("inspect_staged_source", locator), {"state":"unavailable"})
                self.assertEqual((moved / "policy.md").read_bytes(), b"Draft source\r\n" + exact)

    def test_ordinary_owner_reads_prior_case_after_restart(self):
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM):
                pass
        except OSError as error:
            if error.errno in {errno.EPERM, errno.EACCES}:
                self.skipTest("local environment denies AF_UNIX sockets; ordinary owner IPC not exercised")
            raise
        with TemporaryDirectory(prefix="pb-history-") as directory:
            root = Path(directory)
            workspace, runtime = root / "workspace", root / "runtime"
            workspace.mkdir(mode=0o700)
            runtime.mkdir(mode=0o700)
            with self.owner(workspace, runtime) as invoke:
                body = invoke("read_draft", None)["record"]["body"]
                body["cases"][0].update(name="Same case", condition="Original scope", outcome="Draft only")
                self.assertEqual(invoke("save_draft", {"revision":0, "body":body})["state"], "saved")
                body["cases"][0].update(condition="New scope", outcome=None)
                self.assertEqual(invoke("save_draft", {"revision":1, "body":body})["state"], "saved")
                saved = invoke("read_draft", None)["record"]
            with self.owner(workspace, runtime) as invoke:
                payload = {key:saved[key] for key in ("product", "draft", "revision", "receipt")}
                payload.update(mode="previous_saved_case", case_id=body["active_case"])
                result = invoke("read_draft", payload)
                self.assertEqual(result["state"], "previous_saved_case")
                self.assertEqual(result["previous"]["revision"], 1)
                self.assertEqual(result["previous"]["case"]["condition"], "Original scope")
                self.assertEqual(result["current"]["case"]["condition"], "New scope")
                self.assertEqual(invoke("read_draft", None)["record"], saved)

    def assert_no_approved_intent(self, workspace, invoke, saved, *, owner_boundary):
        query = {"scope": "current", "request": secrets.token_hex(16)}
        store = workspace / "drafts-v1.sqlite3"
        before = store.read_bytes()
        with sqlite3.connect(store.as_uri() + "?mode=ro", uri=True) as db:
            schema_before = db.execute("SELECT type,name,sql FROM sqlite_schema ORDER BY name").fetchall()
            self.assertEqual(db.execute("SELECT receipt FROM draft_revisions").fetchall(), [(saved["receipt"],)])
        view = invoke("read_overview", query)
        self.assertEqual(view["state"], "overview")
        self.assertEqual(view["product"], saved["product"])
        self.assertEqual(view["request"], query["request"])
        self.assertEqual(view["focus"], saved["body"]["title"])  # Available for navigation only.
        self.assertFalse(view["dimensions"]["intent"])
        self.assertFalse(view["dimensions"]["behavior"])
        self.assertTrue(all(
            not row["perspectives"]["intended"]["evidence"]
            for rows in view["dimensions"].values() for row in rows
        ))
        if owner_boundary:
            # An ordinary save receipt is not a review credential. The
            # installed fixture-only command must not admit it as policy.
            self.assertEqual(invoke("material_review_fixture", {
                "action": "confirm",
                "receipt": saved["receipt"],
                "revision": saved["revision"],
                "selection": [saved["body"]["active_case"]],
            }), {"state": "unavailable"})
        self.assertEqual(store.read_bytes(), before)
        with sqlite3.connect(store.as_uri() + "?mode=ro", uri=True) as db:
            self.assertEqual(db.execute("SELECT type,name,sql FROM sqlite_schema ORDER BY name").fetchall(),
                             schema_before)
            self.assertFalse(any(name.startswith("grouped_review_") for _, name, _ in schema_before))

    def exercise(self, launch, *, owner_boundary=False):
        with TemporaryDirectory(prefix="pb-owner-") as directory:
            root = Path(directory)
            workspace, runtime = root / "workspace", root / "runtime"
            workspace.mkdir(mode=0o700)
            runtime.mkdir(mode=0o700)
            with launch(workspace, runtime) as invoke:
                if owner_boundary:
                    self.assertEqual(invoke("provenance_fixture", None), {"state": "unavailable"})
                initial = invoke("read_draft", None)["record"]
                self.assertEqual(initial["revision"], 0)
                initial["body"]["title"] = "Guest invitation conditions"
                initial["body"]["cases"][0].update(
                    name="Earlier invitations", condition="The guest was invited before the policy changed.",
                    outcome=None,
                )
                self.assertEqual(invoke("save_draft", {"revision": 0, "body": initial["body"]})["state"], "saved")
                saved = invoke("read_draft", None)["record"]

                def attach(content, replaces=None):
                    reply = invoke("add_evidence", {"caption": "Invitations.md",
                                   "bytes": base64.b64encode(content).decode("ascii"), "replaces": replaces})
                    self.assertEqual(reply["state"], "added")
                    return reply["reference"]

                prior_line = "Earlier invitations must be reviewed before changing access. ₹\r\n".encode()
                original = attach(b"Original rules\r\n" + prior_line)
                correction_line = b"New invitations only.\n"
                replaced = attach(b"Corrected rules\n" + correction_line, original)
                self.assertNotEqual(original, replaced)
                self.assertEqual(invoke("read_draft", None)["record"], saved)
                self.assert_no_approved_intent(workspace, invoke, saved, owner_boundary=owner_boundary)

            with launch(workspace, runtime) as invoke:
                def read(reference, start=2, end=2):
                    return invoke("read_evidence", {"reference": reference, "start_line": start,
                                  "end_line": end, "include_prior": True})

                earlier = read(original)
                self.assertEqual(earlier["state"], "passage")
                self.assertEqual(earlier["passage"]["reference"], original)
                self.assertEqual(base64.b64decode(earlier["passage"]["bytes"]), prior_line)
                current = read(replaced)
                self.assertEqual(current["state"], "passage")
                self.assertEqual(current["passage"]["reference"], replaced)
                self.assertEqual(current["passage"]["prior"], original)
                self.assertEqual(base64.b64decode(current["passage"]["bytes"]), correction_line)
                self.assertEqual(read(original, 3, 3), {"state": "invalid_locator"})
                self.assertEqual(read(original, 2, 1), {"state": "invalid_locator"})
                self.assertEqual(read(secrets.token_hex(16) + "#text"), {"state": "missing"})
                self.assertEqual(read("latest"), {"state": "invalid_locator"})
                scope = {key:saved[key] for key in ("product", "draft", "revision", "receipt")}
                scope["case_id"] = saved["body"]["active_case"]
                self.assertEqual(invoke("read_draft", scope), {
                    "state":"saved_case",
                    "record": {**{key:saved[key] for key in ("product", "draft", "revision", "receipt")},
                               "title":saved["body"]["title"], "case":saved["body"]["cases"][0]},
                })
                self.assertEqual(invoke("read_draft", {**scope, "revision":0}), {"state": "invalid"})
                self.assertEqual(invoke("read_draft", {**scope, "revision":scope["revision"] + 1}), {"state": "stale"})
                self.assertEqual(invoke("read_draft", {**scope, "case_id":"0" * 32}), {"state": "stale"})
                reload_scope = {"product": saved["product"], "draft": saved["draft"], "mode": "latest_saved"}
                self.assertEqual(invoke("read_draft", reload_scope), {"state": "draft", "record": saved})
                self.assertEqual(invoke("read_draft", {**reload_scope, "draft":"0" * 32}), {"state": "unavailable"})
                self.assertEqual(invoke("read_draft", None)["record"], saved)
                self.assert_no_approved_intent(workspace, invoke, saved, owner_boundary=owner_boundary)
