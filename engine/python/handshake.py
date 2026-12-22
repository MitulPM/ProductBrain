"""Version negotiation for the bundled local process; no workspace I/O."""
import json
import os
import platform
import re
import sys

ENGINE_VERSION = "0.0.3-dev"
PROTOCOL_VERSION = 1
ARCH = {"x86_64": "x86_64", "amd64": "x86_64", "arm64": "aarch64", "aarch64": "aarch64"}


def respond(arguments):
    if len(arguments) != 2 or arguments[0] != "--handshake" or not re.fullmatch(
        r"[0-9a-f]{32}", arguments[1]
    ):
        raise ValueError("Expected a version handshake with a 32-character hex challenge.")
    target = ARCH.get(platform.machine().lower())
    host = platform.system().lower()
    if not target or host not in {"linux", "darwin", "windows"}:
        raise ValueError("This host is not recognized by the engine.")
    return {
        "engine": "productbrain",
        "engine_version": ENGINE_VERSION,
        "protocol_version": PROTOCOL_VERSION,
        "target_arch": target,
        "target_os": host,
        "challenge": arguments[1],
    }


def main():
    if sys.argv[1:] == ["--changed-evidence-fixture"] and sys.platform == "linux":
        if os.environ.get("PB_CHANGED_EVIDENCE_FIXTURE") != "1":
            return 2
        if __package__:
            from .changed_evidence_replay import replay
        else:
            from changed_evidence_replay import replay
        outcome = replay()
        print(json.dumps(outcome, separators=(",", ":")))
        return 0 if all(value is True for key,value in outcome.items() if key != "state") else 1
    if sys.argv[1:] == ["--portable-host-fixture"] and sys.platform == "linux":
        if os.environ.get("PB_PORTABLE_HOST_FIXTURE") != "1":
            return 2
        if __package__:
            from .portable_host_replay import replay
        else:
            from portable_host_replay import replay
        outcome = replay()
        print(json.dumps(outcome, separators=(",", ":")))
        return 0 if all(value is True for key,value in outcome.items() if key != "state") else 1
    if sys.argv[1:] == ["--connector-containment-fixture"] and sys.platform == "linux":
        if os.environ.get("PB_CONNECTOR_CONTAINMENT_FIXTURE") != "1":
            return 2
        if __package__:
            from .connector_containment_replay import replay
        else:
            from connector_containment_replay import replay
        outcome = replay()
        print(json.dumps(outcome, separators=(",", ":")))
        return 0 if all(value is True for key,value in outcome.items() if key != "state") else 1
    if sys.argv[1:] == ["--notion-references-fixture"] and sys.platform == "linux":
        if os.environ.get("PB_NOTION_REFERENCES_FIXTURE") != "1":
            return 2
        if __package__:
            from .notion_references_replay import replay
        else:
            from notion_references_replay import replay
        outcome = replay()
        print(json.dumps(outcome, separators=(",", ":")))
        return 0 if all(value is True for key,value in outcome.items() if key != "state") else 1
    if sys.argv[1:] == ["--durable-connector-sync-fixture"] and sys.platform == "linux":
        if os.environ.get("PB_DURABLE_CONNECTOR_SYNC_FIXTURE") != "1":
            return 2
        if __package__:
            from .durable_connector_sync_replay import replay
        else:
            from durable_connector_sync_replay import replay
        outcome = replay()
        print(json.dumps(outcome, separators=(",", ":")))
        return 0 if all(value is True for key,value in outcome.items() if key != "state") else 1
    if sys.argv[1:] == ["--aggregate-reconsideration-fixture"] and sys.platform == "linux":
        if os.environ.get("PB_AGGREGATE_RECONSIDERATION_FIXTURE") != "1":
            return 2
        if __package__:
            from .aggregate_reconsideration_replay import replay
        else:
            from aggregate_reconsideration_replay import replay
        outcome = replay()
        print(json.dumps(outcome, separators=(",", ":")))
        return 0 if all(value is True for key,value in outcome.items() if key != "state") else 1
    if sys.argv[1:] == ["--linear-intent-fixture"] and sys.platform == "linux":
        if os.environ.get("PB_LINEAR_INTENT_FIXTURE") != "1":
            return 2
        if __package__:
            from .linear_intent_replay import replay
        else:
            from linear_intent_replay import replay
        outcome = replay()
        print(json.dumps(outcome, separators=(",", ":")))
        return 0 if all(value is True for key,value in outcome.items() if key != "state") else 1
    if sys.argv[1:] == ["--github-evidence-fixture"] and sys.platform == "linux":
        if os.environ.get("PB_GITHUB_EVIDENCE_FIXTURE") != "1":
            return 2
        if __package__:
            from .github_evidence_replay import replay
        else:
            from github_evidence_replay import replay
        outcome = replay()
        print(json.dumps(outcome, separators=(",", ":")))
        return 0 if all(value is True for key,value in outcome.items() if key != "state") else 1
    if sys.argv[1:] == ["--completion-counter-fixture"] and sys.platform == "linux":
        if os.environ.get("PB_COMPLETION_COUNTER_FIXTURE") != "1":
            return 2
        if __package__:
            from .completion_counter_replay import replay
        else:
            from completion_counter_replay import replay
        outcome = replay()
        print(json.dumps(outcome, separators=(",", ":")))
        return 0 if all(value is True for key,value in outcome.items() if key != "state") else 1
    if sys.argv[1:] == ["--selected-file-watch-fixture"] and sys.platform == "linux":
        if os.environ.get("PB_SELECTED_FILE_WATCH_FIXTURE") != "1":
            return 2
        if __package__:
            from .selected_file_watch_replay import replay
        else:
            from selected_file_watch_replay import replay
        outcome = replay()
        print(json.dumps(outcome, separators=(",", ":")))
        return 0 if all(value is True for key,value in outcome.items() if key != "state") else 1
    if sys.argv[1:] == ["--connector-contract-fixture"] and sys.platform == "linux":
        if os.environ.get("PB_CONNECTOR_CONTRACT_FIXTURE") != "1":
            return 2
        if __package__:
            from .connector_contract_replay import replay
        else:
            from connector_contract_replay import replay
        outcome = replay()
        print(json.dumps(outcome, separators=(",", ":")))
        return 0 if all(value is True for key,value in outcome.items() if key != "state") else 1
    if sys.argv[1:] == ["--stakeholder-document-fixture"] and sys.platform == "linux":
        if os.environ.get("PB_STAKEHOLDER_DOCUMENT_FIXTURE") != "1":
            return 2
        if __package__:
            from .stakeholder_document_replay import replay
        else:
            from stakeholder_document_replay import replay
        outcome = replay()
        print(json.dumps(outcome, separators=(",", ":")))
        return 0 if all(value is True for key,value in outcome.items() if key != "state") else 1
    if sys.argv[1:] == ["--build-verification-fixture"] and sys.platform == "linux":
        if os.environ.get("PB_BUILD_VERIFICATION_FIXTURE") != "1":
            return 2
        if __package__:
            from .build_verification_replay import replay
        else:
            from build_verification_replay import replay
        outcome = replay()
        print(json.dumps(outcome, separators=(",", ":")))
        return 0 if all(value is True for key, value in outcome.items() if key != "state") else 1
    if sys.argv[1:] == ["--grouped-approval-fixture"] and sys.platform == "linux":
        if os.environ.get("PB_GROUPED_APPROVAL_FIXTURE") != "1":
            return 2
        if __package__:
            from .grouped_approval_replay import replay
        else:
            from grouped_approval_replay import replay
        outcome = replay()
        print(json.dumps(outcome, separators=(",", ":")))
        return 0 if all(value is True for key, value in outcome.items() if key != "state") else 1
    if sys.argv[1:] == ["--portable-contract-fixture"] and sys.platform == "linux":
        if os.environ.get("PB_PORTABLE_CONTRACT_FIXTURE") != "1":
            return 2
        if __package__:
            from .portable_contract_replay import replay
        else:
            from portable_contract_replay import replay
        outcome = replay()
        print(json.dumps(outcome, separators=(",", ":")))
        return 0 if all(value is True for key, value in outcome.items() if key != "state") else 1
    if sys.argv[1:] == ["--dependency-graph-fixture"] and sys.platform == "linux":
        if os.environ.get("PB_DEPENDENCY_GRAPH_FIXTURE") != "1":
            return 2
        if __package__:
            from .dependency_graph_replay import replay
        else:
            from dependency_graph_replay import replay
        print(json.dumps(replay(), separators=(",", ":")))
        return 0
    if sys.argv[1:] == ["--claim-conflict-fixture"] and sys.platform == "linux":
        if os.environ.get("PB_CLAIM_CONFLICT_FIXTURE") != "1":
            return 2
        if __package__:
            from .claim_conflict_fixture import fixture
        else:
            from claim_conflict_fixture import fixture
        print(json.dumps(fixture(), separators=(",", ":")))
        return 0
    if sys.argv[1:] == ["--signature-review-fixture"] and sys.platform == "linux":
        if os.environ.get("PB_SIGNATURE_FIXTURE") != "1":
            return 2
        if __package__:
            from .product_diff_fixture import signature_fixture
        else:
            from product_diff_fixture import signature_fixture
        print(json.dumps(signature_fixture(), separators=(",", ":")))
        return 0
    if sys.argv[1:2] == ["--skill"] and sys.platform == "linux":
        if __package__:
            from .skill_install import main as skill
        else:
            from skill_install import main as skill
        return skill(sys.argv[2:])
    if sys.argv[1:] == ["--mcp-stdio"] and sys.platform == "linux":
        if __package__:
            from .mcp_stdio import main as mcp
        else:
            from mcp_stdio import main as mcp
        return mcp()
    if sys.argv[1:] == ["--context-stdio"] and sys.platform == "linux":
        if __package__:
            from .context_transport import main as context
        else:
            from context_transport import main as context
        return context()
    if sys.argv[1:] == ["--workspace-recovery"] and sys.platform == "linux":
        if __package__:
            from .workspace_recovery import main as recovery
        else:
            from workspace_recovery import main as recovery
        return recovery()
    if sys.argv[1:] == ["--workspace-owner"] and sys.platform == "linux":
        if __package__:
            from .workspace_service import run
        else:
            from workspace_service import run
        return run()
    try:
        packet = respond(sys.argv[1:])
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2
    print(json.dumps(packet, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
