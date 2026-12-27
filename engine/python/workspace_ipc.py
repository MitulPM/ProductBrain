"""Bounded, versioned local identity handshake for the Linux workspace owner.

Fixed operation classes only: hello, authenticated desktop and optional
read-only fixture. Unrestricted same-user processes remain outside this
boundary. Call only while the workspace writer lock is held.
"""
from contextlib import contextmanager
from dataclasses import dataclass
import json
import hmac
import os
from pathlib import Path
import secrets
import socket
import stat
import struct

VERSION = 1
MAX_FRAME = 1024
MAX_DESKTOP_FRAME = 274432
TIMEOUT = 2.0


class LocalPeerError(ValueError):
    """The endpoint could not prove the expected local identity."""


@dataclass(frozen=True)
class Identity:
    workspace: str
    incarnation: str
    pid: int


def owner_identity(workspace_fd):
    info = os.fstat(workspace_fd)
    return Identity(f"{info.st_dev:x}:{info.st_ino:x}", secrets.token_hex(16), os.getpid())


def _require_peer(sock, pid=None):
    proc, uid, _ = struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    if uid != os.geteuid() or (pid is not None and proc != pid):
        raise LocalPeerError("The private endpoint has the wrong process identity.")


def _pair_map(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise LocalPeerError("A hello field was duplicated.")
    return result


def _read_frame(sock, limit=MAX_FRAME):
    # The frame limit and monotonic deadline together prevent drip-feed hangs.
    from time import monotonic
    deadline = monotonic() + TIMEOUT
    content = bytearray()
    original_timeout = sock.gettimeout()
    try:
        while len(content) < limit:
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise LocalPeerError("The hello frame timed out.")
            sock.settimeout(remaining)
            part = sock.recv(min(4096, limit - len(content)))
            if not part:
                raise LocalPeerError("An incomplete hello frame was received.")
            content += part
            if b"\n" in content:
                body, tail = content.split(b"\n", 1)
                if tail:
                    raise LocalPeerError("Only one hello frame is accepted.")
                packet = json.loads(body.decode("utf-8"), object_pairs_hook=_pair_map)
                if not isinstance(packet, dict):
                    raise LocalPeerError("The hello frame is not an object.")
                return packet
        raise LocalPeerError("The hello frame crossed its size limit.")
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise LocalPeerError("The hello frame is malformed.") from exc
    finally:
        sock.settimeout(original_timeout)


def _send_frame(sock, packet, limit=MAX_FRAME):
    data = json.dumps(packet, separators=(",", ":"), ensure_ascii=True).encode() + b"\n"
    if len(data) > limit:
        raise LocalPeerError("The hello reply crossed its size limit.")
    sock.sendall(data)


def _base(identity):
    return {
        "version": VERSION,
        "workspace": identity.workspace,
        "incarnation": identity.incarnation,
    }


def _valid_nonce(nonce):
    return (
        isinstance(nonce, str) and len(nonce) == 32
        and all(c in "0123456789abcdef" for c in nonce)
    )


def serve_hello(listener, identity, desktop_key=None, draft_action=None, read_grant=None, read_cli=None, read_mcp=None):
    stream, _ = listener.accept()
    with stream:
        stream.settimeout(TIMEOUT)
        _require_peer(stream)
        request = _read_frame(stream, MAX_DESKTOP_FRAME if draft_action else MAX_FRAME)
        nonce = request.get("nonce")
        operation = request.get("operation")
        if (operation in ("cli_context_read","mcp_context_read") and _valid_nonce(nonce)
                and type(request.get("version")) is int
                and request == {**_base(identity), "operation": operation, "nonce": nonce,
                                "value":request.get("value")}):
            host_read = read_cli if operation == "cli_context_read" else read_mcp
            result = host_read(request["value"]) if host_read else {"ok":False,"error":{
                "code":"denied","trace":secrets.token_hex(16),"retryable":False}}
            _send_frame(stream,{**_base(identity),"operation":operation+"_result",
                               "nonce":nonce,"value":result},MAX_DESKTOP_FRAME)
            return
        if (
            read_grant is not None and operation == "granted_read"
            and _valid_nonce(nonce) and type(request.get("version")) is int
            and request == {**_base(identity), "operation": operation, "nonce": nonce,
                            "value": request.get("value")}
        ):
            result = read_grant(request["value"])
            _send_frame(stream, {**_base(identity), "operation": "granted_read_result",
                                 "nonce": nonce, "value": result}, MAX_DESKTOP_FRAME)
            return
        if (
            draft_action is not None and isinstance(operation, str) and operation in {
                "select_legacy_archive", "read_legacy_archive_record", "recheck_legacy_archive", "close_legacy_archive",
                "select_historical_import", "publish_historical_import", "close_historical_import", "read_historical_import_source", "read_imported_history",
                "prepare_local_artifact_document", "cancel_local_artifact_document", "save_local_artifact_document",
                "select_project_skill_folder", "inspect_project_skill", "apply_project_skill", "close_project_skill",
                "select_local_backup", "restore_local_backup", "close_local_backup",
                "record_historical_memo", "read_historical_memos", "read_local_measurements", "prepare_local_measurement", "retain_local_measurement", "read_measurement_citation", "read_measurement_watch", "review_measurement_watch", "retain_measurement_watch", "evaluate_measurement_watch", "suspend_measurement_watch", "read_draft", "save_draft", "add_evidence", "read_evidence", "search_evidence_attachments", "read_ingestion_policy", "change_ingestion_policy",
                "retain_staged_source", "list_retained_sources",
                "list_evidence_lineage", "read_evidence_lineage", "record_evidence_lineage",
                "read_local_connector", "authorize_local_connector", "queue_local_connector", "run_local_connector", "revoke_local_connector",
                "inspect_staged_source", "prepare_baseline", "approve_baseline", "read_baseline", "read_local_product_diff", "read_product_impact", "read_other_saved_cases", "preview_diff_source_correction", "read_correction_route", "recover_baseline_receipt", "read_baseline_history", "read_historical_decision",
                "read_product_statements", "read_product_statement_history", "list_product_statement_sources", "prepare_product_statement", "confirm_product_statement", "decline_product_statement",
                "list_relationship_context", "prepare_relationship", "approve_relationship", "read_relationship", "recover_relationship_receipt", "prepare_relationship_view", "read_relationship_page", "read_relationship_citation",
                "read_case_aliases", "review_case_alias", "record_case_alias", "review_case_alias_withdrawal", "withdraw_case_alias",
                "list_features", "prepare_feature", "approve_feature", "read_current_feature", "read_feature", "recover_feature_receipt", "search_feature_approved_passages",
                "prepare_build_checks", "approve_build_checks", "read_build_checks", "read_current_build_checks", "read_build_verification_history", "preview_implementation_packet",
                "prepare_build_investigation", "read_build_investigation", "run_build_investigation", "cancel_build_investigation",
                "stage_pasted_proposal", "review_pasted_proposal", "adopt_pasted_proposal",
                "attention_observations", "read_attention", "read_current_correction_deferral", "defer_current_correction", "attention_fixture", "private_alternatives_fixture", "local_what_if",
                "review_protected_passage", "issue_evidence_grant", "revoke_evidence_grant", "job_fixture", "background_fixture", "read_overview", "discovery_fixture",
                "discover_preview", "discover_step", "discover_discard", "explorer_fixture", "behavior_fixture", "history_fixture", "relations_fixture", "provenance_fixture", "retrieval_fixture", "coverage_fixture", "continuity_fixture", "operation_fixture", "context_packet_fixture", "prepare_investigation", "review_investigation_drain", "confirm_investigation_drain", "investigation_fixture", "material_review_fixture", "agent_reply_fixture", "paired_entrances_fixture",
            }
            and isinstance(desktop_key, str)
            and _valid_nonce(nonce)
            and type(request.get("version")) is int
            and isinstance(request.get("key"), str) and _valid_nonce(request.get("key"))
            and hmac.compare_digest(request["key"], desktop_key)
            and request == {**_base(identity), "operation": operation, "nonce": nonce,
                            "key": desktop_key, "value": request.get("value")}
        ):
            result = draft_action(operation, request["value"])
            _send_frame(stream, {**_base(identity), "operation": operation + "_result",
                                 "nonce": nonce, "value": result}, MAX_DESKTOP_FRAME)
            return
        if (
            not _valid_nonce(nonce)
            or type(request.get("version")) is not int
            or request != {**_base(identity), "operation": "hello", "nonce": nonce}
        ):
            raise LocalPeerError("The local hello does not match this workspace and protocol.")
        _send_frame(stream, {**_base(identity), "operation": "hello_ok", "nonce": nonce})


@contextmanager
def open_listener(directory, identity):
    path = Path(directory).resolve(strict=True)
    mode = path.stat()
    if not stat.S_ISDIR(mode.st_mode) or mode.st_uid != os.geteuid() or stat.S_IMODE(mode.st_mode) != 0o700:
        raise LocalPeerError("A private runtime directory is required.")
    if not _valid_nonce(identity.incarnation) or identity.pid != os.getpid():
        raise LocalPeerError("The endpoint identity is not owned by this process.")
    endpoint = path / f"{identity.incarnation}.sock"
    if len(os.fsencode(endpoint)) > 107:
        raise LocalPeerError("The runtime directory path is too long for local connections.")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
        # Names are unique to the new incarnation. Never unlink a pre-existing
        # file, including a socket from another service or a previous run.
        listener.bind(str(endpoint))
        original = endpoint.lstat()
        try:
            os.chmod(endpoint, 0o600)
            listener.listen(8)
            listener.settimeout(TIMEOUT)
            yield listener, endpoint
        finally:
            try:
                actual = endpoint.lstat()
            except FileNotFoundError:
                pass
            else:
                if (actual.st_dev, actual.st_ino) == (original.st_dev, original.st_ino):
                    endpoint.unlink()


def join(endpoint, identity):
    nonce = secrets.token_hex(16)
    hello = _base(identity)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as stream:
        stream.settimeout(TIMEOUT)
        stream.connect(str(endpoint))
        _require_peer(stream, pid=identity.pid)
        _send_frame(stream, {**hello, "operation": "hello", "nonce": nonce})
        reply = _read_frame(stream)
        if type(reply.get("version")) is not int or reply != {
            **hello, "operation": "hello_ok", "nonce": nonce,
        }:
            raise LocalPeerError("The hello reply could not prove this workspace and incarnation.")
        return identity
