"""Own one workspace for the lifetime of a supervising process's stdin."""
from contextlib import closing, contextmanager
from dataclasses import asdict
import json
import os
from pathlib import Path
import secrets
import select
import sqlite3
import stat
import sys
from time import monotonic, sleep

if __package__:
    from .background_fixture import exercise as background_fixture
    from .behavior_fixture import action as behavior_fixture
    from .history_fixture import action as history_fixture
    from .relations_fixture import action as relations_fixture
    from .provenance_fixture import exercise as provenance_fixture
    from .retrieval_fixture import action as retrieval_fixture
    from .coverage_fixture import exercise as coverage_fixture
    from .continuity_fixture import action as continuity_fixture
    from .operation_fixture import exercise as operation_fixture
    from .context_packet_fixture import exercise as context_packet_fixture
    from .investigation import exercise as investigation_fixture, prepare as prepare_investigation
    from .material_review_fixture import action as material_review_fixture
    from .attention_fixture import replay as attention_fixture
    from .local_what_if import action as local_what_if
    from .private_alternatives_fixture import action as private_alternatives_fixture
    from .agent_reply_fixture import exercise as agent_reply_fixture
    from .paired_entrances_fixture import exercise as paired_entrances_fixture
    from .legacy_archive_owner import LegacyArchiveOwner, OPERATIONS as legacy_operations
    from .historical_import import HistoricalImportOwner, OPERATIONS as import_operations
    from .discovery_api import Discovery
    from .discovery_fixture import exercise as discovery_fixture
    from .local_product_diff import read_local_product_diff, read_other_saved_cases
    from .local_attention import read_local_attention
    from .attention_observations import action as attention_observations
    from .local_correction_deferral import action as correction_deferral
    from .local_case_alias import action as case_alias
    from .local_implementation_packet import preview_implementation_packet
    from .local_artifact_document import LocalArtifactDocument
    from .local_skill_owner import LocalSkillOwner
    from .local_backup_owner import LocalBackupOwner
    from .local_pasted_proposal import owner_proposal_action
    from .build_report_owner import read_build_reports
    from .build_investigation_owner import action as build_investigation, OPERATIONS as build_investigation_operations
    from .check_review_owner import CheckReviewOwner, _OPERATIONS as check_review_operations
    from .approval_owner import ApprovalOwner, _OPERATIONS as approval_operations
    from .feature_owner import FeatureOwner, OPERATIONS as feature_operations
    from .product_statement_owner import ProductStatementOwner, OPERATIONS as statement_operations
    from .relationship_owner import RelationshipOwner, OPERATIONS as relationship_operations
    from .draft_api import action as draft_action
    from .evidence_api import action as evidence_action
    from .historical_memos import action as historical_memo_action
    from .local_measurements import action as measurement_action, OPERATIONS as measurement_operations
    from .local_measurement_watch import action as measurement_watch, OPERATIONS as measurement_watch_operations
    from .grant_api import LocalAuthority
    from .overview_api import action as overview
    from .name_fixture import action as explorer_fixture
    from .job_fixture import action as job_fixture, SuspendJobFixture, SUSPEND_ACTIONS
    from .workspace_ipc import (
        Identity, LocalPeerError, _pair_map, _valid_nonce, join, open_listener, owner_identity, serve_hello,
    )
    from .workspace_lock import UnsafeWorkspace, WorkspaceBusy, _open_directory, own_workspace
else:
    from background_fixture import exercise as background_fixture
    from behavior_fixture import action as behavior_fixture
    from history_fixture import action as history_fixture
    from relations_fixture import action as relations_fixture
    from provenance_fixture import exercise as provenance_fixture
    from retrieval_fixture import action as retrieval_fixture
    from coverage_fixture import exercise as coverage_fixture
    from continuity_fixture import action as continuity_fixture
    from operation_fixture import exercise as operation_fixture
    from context_packet_fixture import exercise as context_packet_fixture
    from investigation import exercise as investigation_fixture, prepare as prepare_investigation
    from material_review_fixture import action as material_review_fixture
    from attention_fixture import replay as attention_fixture
    from local_what_if import action as local_what_if
    from private_alternatives_fixture import action as private_alternatives_fixture
    from agent_reply_fixture import exercise as agent_reply_fixture
    from paired_entrances_fixture import exercise as paired_entrances_fixture
    from legacy_archive_owner import LegacyArchiveOwner, OPERATIONS as legacy_operations
    from historical_import import HistoricalImportOwner, OPERATIONS as import_operations
    from discovery_api import Discovery
    from discovery_fixture import exercise as discovery_fixture
    from local_product_diff import read_local_product_diff, read_other_saved_cases
    from local_attention import read_local_attention
    from attention_observations import action as attention_observations
    from local_correction_deferral import action as correction_deferral
    from local_case_alias import action as case_alias
    from local_implementation_packet import preview_implementation_packet
    from local_artifact_document import LocalArtifactDocument
    from local_skill_owner import LocalSkillOwner
    from local_backup_owner import LocalBackupOwner
    from local_pasted_proposal import owner_proposal_action
    from build_report_owner import read_build_reports
    from build_investigation_owner import action as build_investigation, OPERATIONS as build_investigation_operations
    from check_review_owner import CheckReviewOwner, _OPERATIONS as check_review_operations
    from approval_owner import ApprovalOwner, _OPERATIONS as approval_operations
    from feature_owner import FeatureOwner, OPERATIONS as feature_operations
    from product_statement_owner import ProductStatementOwner, OPERATIONS as statement_operations
    from relationship_owner import RelationshipOwner, OPERATIONS as relationship_operations
    from draft_api import action as draft_action
    from evidence_api import action as evidence_action
    from historical_memos import action as historical_memo_action
    from local_measurements import action as measurement_action, OPERATIONS as measurement_operations
    from local_measurement_watch import action as measurement_watch, OPERATIONS as measurement_watch_operations
    from grant_api import LocalAuthority
    from overview_api import action as overview
    from name_fixture import action as explorer_fixture
    from job_fixture import action as job_fixture, SuspendJobFixture, SUSPEND_ACTIONS
    from workspace_ipc import (
        Identity, LocalPeerError, _pair_map, _valid_nonce, join, open_listener, owner_identity, serve_hello,
    )
    from workspace_lock import UnsafeWorkspace, WorkspaceBusy, _open_directory, own_workspace

MAX_BOOT_BYTES = 4096
RENDEZVOUS = ".productbrain.owner.json"


def _boot(stream):
    data = stream.readline(MAX_BOOT_BYTES + 1)
    if not data.endswith(b"\n") or len(data) > MAX_BOOT_BYTES:
        raise LocalPeerError("The workspace request is incomplete or too large.")
    try:
        result = json.loads(data.decode("utf-8"), object_pairs_hook=_pair_map)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise LocalPeerError("The workspace request is malformed.") from exc
    if (
        not isinstance(result, dict)
        or result.keys() != {"workspace", "runtime"}
        or any(not isinstance(value, str) or "\x00" in value or not Path(value).is_absolute()
               for value in result.values())
    ):
        raise LocalPeerError("Expected explicit absolute workspace and runtime directories.")
    return result


def _report(report, **data):
    report.write(json.dumps(data, separators=(",", ":")) + "\n")
    report.flush()


def _workspace_id(fd):
    info = os.fstat(fd)
    if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise LocalPeerError("The workspace directory is not private.")
    return f"{info.st_dev:x}:{info.st_ino:x}"


def _read_identity(fd):
    source = os.open(
        RENDEZVOUS, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
        dir_fd=fd,
    )
    with os.fdopen(source, "rb") as f:
        info = os.fstat(f.fileno())
        if (
            not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1
            or info.st_size > 512
        ):
            raise LocalPeerError("The current owner's record is not private.")
        try:
            payload = json.loads(f.read(513).decode("utf-8"), object_pairs_hook=_pair_map)
        except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
            raise LocalPeerError("The current owner's record is malformed.") from exc
    if (
        not isinstance(payload, dict) or payload.keys() not in (
            {"workspace", "incarnation", "pid"}, {"workspace", "incarnation", "pid", "desktop_key"},
        )
        or ("desktop_key" in payload and not _valid_nonce(payload["desktop_key"]))
        or payload["workspace"] != _workspace_id(fd)
        or not _valid_nonce(payload["incarnation"])
        or type(payload["pid"]) is not int or payload["pid"] < 1
    ):
        raise LocalPeerError("The current owner's record belongs to another workspace.")
    return Identity(payload["workspace"], payload["incarnation"], payload["pid"])


@contextmanager
def _publish_identity(fd, identity, desktop_key):
    try:
        _read_identity(fd)
    except FileNotFoundError:
        pass
    temporary = ".productbrain.owner-" + secrets.token_hex(16)
    record_fd = os.open(
        temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW | os.O_CLOEXEC,
        0o600, dir_fd=fd,
    )
    try:
        with os.fdopen(record_fd, "w", encoding="utf-8") as f:
            f.write(json.dumps({**asdict(identity), "desktop_key": desktop_key}, separators=(",", ":")))
        os.replace(temporary, RENDEZVOUS, src_dir_fd=fd, dst_dir_fd=fd)
        try:
            yield
        finally:
            if _read_identity(fd) == identity:
                os.unlink(RENDEZVOUS, dir_fd=fd)
    finally:
        try:
            os.unlink(temporary, dir_fd=fd)
        except FileNotFoundError:
            pass


def _join_owner(target):
    fd = _open_directory(target["workspace"])
    try:
        # Another launcher can see the lock just before the owner announces
        # its bound socket. Wait only for the missing atomic identity record.
        until = monotonic() + 1.0
        while True:
            try:
                identity = _read_identity(fd)
                break
            except FileNotFoundError:
                if monotonic() >= until:
                    raise
                sleep(0.025)
        runtime = Path(target["runtime"]).resolve(strict=True)
        info = runtime.stat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise LocalPeerError("The local runtime directory is not private.")
        return join(runtime / f"{identity.incarnation}.sock", identity)
    finally:
        os.close(fd)


def _is_fixture(workspace):
    # No general agent gateway at this checkpoint. Only an explicit marker in
    # the disposable profile allows the read-only adapter to start.
    selected = Path(workspace)
    # A managed alternate profile can never opt into old native fixtures.
    if selected.name != "workspace-v1" or selected.parent.name != "org.productbrain.desktop":
        return False
    path = selected.parent.parent / ".productbrain-draft-smoke"
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as marker:
            info = os.fstat(marker.fileno())
            return (stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid()
                    and info.st_size == 9 and marker.read(10) == b"fixture!\n")
    except OSError:
        return False


def _job_fixture_action(workspace_root, value, suspend_jobs):
    """Called only by the already-authenticated desktop owner dispatcher.

    The private fixture instance is constructed once for the explicitly
    marked workspace incarnation; ordinary owners have None. Existing
    commit/reopen and the four fixed recovery actions share that same gate.
    """
    if suspend_jobs is None or not isinstance(value, str):
        return {"state":"unavailable"}
    if value in SUSPEND_ACTIONS:
        return suspend_jobs(value)
    return job_fixture(workspace_root, value)


def run(stream=None, report=None):
    """The private pipe provides startup input and a parent-liveness lease."""
    stream = sys.stdin.buffer if stream is None else stream
    report = sys.stdout if report is None else report
    target = None
    try:
        target = _boot(stream)
        fd = stream.fileno()
        with own_workspace(target["workspace"]) as workspace_fd:
            identity = owner_identity(workspace_fd)
            desktop_key = secrets.token_hex(16)
            workspace_root = f"/proc/self/fd/{workspace_fd}"
            is_fixture = _is_fixture(target["workspace"])
            with closing(sqlite3.connect(":memory:", isolation_level=None)) as grant_db, \
                    open_listener(target["runtime"], identity) as (listener, endpoint), \
                    _publish_identity(workspace_fd, identity, desktop_key):
                authority = LocalAuthority(workspace_root, identity.incarnation, grant_db) if is_fixture else None

                legacy_archive = LegacyArchiveOwner()
                historical_import=HistoricalImportOwner(workspace_root)
                approvals = ApprovalOwner(workspace_root, workspace_identity=identity.workspace, session=identity.incarnation)
                discovery = Discovery(workspace_root, approval_owner=approvals,owner_binding=(identity.workspace,identity.incarnation))

                statements=ProductStatementOwner(approvals)
                check_reviews=CheckReviewOwner(approvals)
                artifact_document=LocalArtifactDocument(approvals)
                local_skill=LocalSkillOwner(workspace_root)
                local_backup=LocalBackupOwner(workspace_root)
                features=FeatureOwner(approvals)
                relationships=RelationshipOwner(approvals)
                suspend_jobs=SuspendJobFixture(workspace_root) if is_fixture else None

                def desktop_action(name, payload):
                    if name in measurement_watch_operations:
                        return measurement_watch(approvals,name,payload)
                    if name in measurement_operations:
                        return measurement_action(approvals,name,payload)
                    if name in {"record_historical_memo","read_historical_memos"}:
                        return historical_memo_action(workspace_root,name,payload)
                    if name in legacy_operations:
                        return legacy_archive(name, payload)
                    if name in import_operations:
                        return historical_import(name,payload) if not is_fixture else {"state":"unavailable"}
                    if name in {"read_case_aliases","review_case_alias","record_case_alias","review_case_alias_withdrawal","withdraw_case_alias"}:
                        return case_alias(approvals,name,payload)
                    if name == "read_other_saved_cases":
                        return read_other_saved_cases(workspace_root, approvals, payload)
                    if name in {"read_local_product_diff", "preview_diff_source_correction"}:
                        return read_local_product_diff(workspace_root, approvals, payload,
                            correction_preview=name == "preview_diff_source_correction")
                    if name=="preview_implementation_packet":
                        return preview_implementation_packet(approvals,payload)
                    if name=="select_local_backup":return local_backup.inspect(payload)
                    if name=="restore_local_backup":return local_backup.restore(payload)
                    if name=="close_local_backup":return local_backup.close() if payload is None else {"state":"unavailable"}
                    if name=="select_project_skill_folder":return local_skill.select(payload)
                    if name=="inspect_project_skill":return local_skill.inspect() if payload is None else {"state":"unavailable"}
                    if name=="apply_project_skill":return local_skill.apply(payload)
                    if name=="close_project_skill":return local_skill.close() if payload is None else {"state":"unavailable"}
                    if name=="prepare_local_artifact_document":
                        return artifact_document.prepare(payload)
                    if name=="cancel_local_artifact_document":
                        return artifact_document.cancel(payload)
                    if name=="save_local_artifact_document":
                        if type(payload) is not dict or set(payload)!={"confirmation","destination"}:
                            return {"state":"unavailable"}
                        return artifact_document.save_reviewed(payload["confirmation"],payload["destination"])
                    if name in {"stage_pasted_proposal", "review_pasted_proposal", "adopt_pasted_proposal"}:
                        return owner_proposal_action(approvals, name, payload)
                    if name=="read_build_verification_history":
                        return read_build_reports(check_reviews,payload)
                    if name in build_investigation_operations:
                        return build_investigation(check_reviews,name,payload)
                    if name in check_review_operations:
                        return check_reviews(name,payload)
                    if name in statement_operations:
                        return statements(name,payload)
                    if name in relationship_operations:
                        return relationships(name,payload)
                    if name in feature_operations:
                        return features(name,payload)
                    if name in approval_operations:
                        return approvals(name,payload)
                    if name in {"change_ingestion_policy", "discover_preview", "discover_step", "discover_discard", "inspect_staged_source", "retain_staged_source", "read_local_connector", "authorize_local_connector", "queue_local_connector", "run_local_connector", "revoke_local_connector"}:
                        return discovery(name, payload)
                    if name == "discovery_fixture":
                        if is_fixture and payload is None:
                            try:
                                return discovery_fixture(workspace_root)
                            except (OSError, sqlite3.Error, ValueError):
                                return {"state": "unavailable"}
                        return {"state": "unavailable"}
                    if name in {"review_investigation_drain","confirm_investigation_drain"}:
                        if is_fixture:return {"state":"unavailable"}
                        if __package__:
                            from .investigation_drain import action as drain
                        else:
                            from investigation_drain import action as drain
                        return drain(approvals,payload,confirm=name=="confirm_investigation_drain")
                    if name == "prepare_investigation":
                        return prepare_investigation(workspace_root, payload)
                    if name == "paired_entrances_fixture":
                        return paired_entrances_fixture(workspace_root, identity.incarnation) if is_fixture and payload is None else {"state":"unavailable"}
                    if name == "agent_reply_fixture":
                        return agent_reply_fixture(workspace_root) if is_fixture and payload is None else {"state":"unavailable"}
                    if name == "read_product_impact":
                        if __package__:
                            from .local_product_impact import action as product_impact
                        else:
                            from local_product_impact import action as product_impact
                        return product_impact(approvals,payload)
                    if name == "read_correction_route":
                        if __package__:
                            from .local_correction_route import action as correction_route
                        else:
                            from local_correction_route import action as correction_route
                        return correction_route(approvals,payload)
                    if name in {"read_current_correction_deferral", "defer_current_correction"}:
                        return correction_deferral(approvals,name,payload)
                    if name == "attention_observations":
                        return attention_observations(approvals,payload)
                    if name == "read_attention":
                        return read_local_attention(workspace_root,approvals) if payload is None else {"state":"unavailable"}
                    if name == "local_what_if":
                        return local_what_if(approvals, payload)
                    if name == "private_alternatives_fixture":
                        return private_alternatives_fixture(workspace_root, payload) if is_fixture else {"state":"unavailable"}
                    if name == "attention_fixture":
                        return attention_fixture(workspace_root, payload) if is_fixture else {"state":"unavailable"}
                    if name == "material_review_fixture":
                        return material_review_fixture(workspace_root, payload) if is_fixture else {"state":"unavailable"}
                    if name == "investigation_fixture":
                        return investigation_fixture(workspace_root) if is_fixture and payload is None else {"state":"unavailable"}
                    if name == "context_packet_fixture":
                        return context_packet_fixture(workspace_root) if is_fixture and payload is None else {"state":"unavailable"}
                    if name == "operation_fixture":
                        return operation_fixture(workspace_root) if is_fixture and payload is None else {"state":"unavailable"}
                    if name == "continuity_fixture":
                        return continuity_fixture(workspace_root, payload, enabled=is_fixture)
                    if name == "coverage_fixture":
                        return coverage_fixture() if is_fixture and payload is None else {"state":"unavailable"}
                    if name == "retrieval_fixture":
                        return retrieval_fixture(workspace_root) if is_fixture and payload is None else {"state":"unavailable"}
                    if name == "provenance_fixture":
                        return provenance_fixture(workspace_root) if is_fixture and payload is None else {"state":"unavailable"}
                    if name == "relations_fixture":
                        return relations_fixture(workspace_root, payload, enabled=is_fixture)
                    if name == "history_fixture":
                        return history_fixture(workspace_root, payload, enabled=is_fixture)
                    if name == "behavior_fixture":
                        return behavior_fixture(workspace_root, payload, enabled=is_fixture)
                    if name == "explorer_fixture":
                        return explorer_fixture(workspace_root, payload, enabled=is_fixture)
                    if name == "read_overview":
                        return overview(workspace_root, payload, is_fixture=is_fixture, approval_owner=approvals)
                    if name == "background_fixture":
                        if is_fixture and payload is None:
                            try:
                                return background_fixture()
                            except AssertionError:
                                return {"state": "unavailable"}
                        return {"state": "unavailable"}
                    if name == "job_fixture":
                        return _job_fixture_action(workspace_root, payload, suspend_jobs)
                    if name == "review_protected_passage":
                        # An authenticated desktop owner may inspect the exact candidate.
                        # No verified adapter exists here. No grant/confirm/revoke operation.
                        if __package__:
                            from .protected_recipient_owner import review_without_recipient
                        else:
                            from protected_recipient_owner import review_without_recipient
                        return review_without_recipient(approvals,payload)
                    if name in {"issue_evidence_grant", "revoke_evidence_grant"}:
                        # Only the existing disposable workspace marker permits a
                        # shorter test lease. The public CLI/MCP cannot issue any lease.
                        if (authority and is_fixture and name == "issue_evidence_grant"
                                and isinstance(payload, dict)
                                and payload.keys() == {"principal", "reference", "fixture_expiry"}
                                and payload["fixture_expiry"] is True):
                            return authority.owner_action(name, {
                                "principal": payload["principal"], "reference": payload["reference"],
                            }, fixture_expiry=True)
                        return authority.owner_action(name, payload) if authority else {"state": "unavailable"}
                    if name in {"list_evidence_lineage", "read_evidence_lineage", "record_evidence_lineage"}:
                        if __package__:
                            from .ordinary_evidence_lineage import action as lineage_action
                        else:
                            from ordinary_evidence_lineage import action as lineage_action
                        return lineage_action(workspace_root, name, payload, approval_owner=approvals)
                    action = evidence_action if name in {"add_evidence", "read_evidence", "search_evidence_attachments",
                                                         "list_retained_sources", "read_ingestion_policy"} else draft_action
                    return action(workspace_root, name, payload)

                _report(report, state="owned", workspace=identity.workspace,
                        incarnation=identity.incarnation, pid=identity.pid,
                        endpoint=str(endpoint))
                try:
                    while True:
                        readable, _, _ = select.select([fd, listener], [], [])
                        # Any further input, including EOF on parent exit, ends this
                        # lease. No command or policy operation on the parent pipe.
                        if fd in readable:
                            return 0
                        if listener in readable:
                            try:
                                serve_hello(
                                    listener, identity, desktop_key,
                                    desktop_action, authority.agent_read if authority else None,
                                    authority.cli_read if authority else None,
                                    authority.mcp_read if authority else None,
                                )
                            except (LocalPeerError, TimeoutError, ConnectionError):
                                continue
                finally:
                    # Parent pipe is the real ordinary owner lease. No
                    # successful owner exit until exact local cleanup holds.
                    if not discovery.close_session():
                        raise OSError("Local owner cleanup unavailable.")
    except WorkspaceBusy:
        try:
            current = _join_owner(target)
        except (LocalPeerError, OSError, RuntimeError):
            _report(report, state="busy")
            return 3
        _report(report, state="joined", workspace=current.workspace,
                incarnation=current.incarnation, pid=current.pid)
        return 0
    except (LocalPeerError, UnsafeWorkspace, OSError):
        _report(report, state="unavailable")
        return 2
