"""Check actual offline installed draft persistence and restored keyboard focus."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from time import monotonic, sleep

from smoke_linux_workspace import report as live_report
from smoke_linux_mcp import run as mcp_cli
from smoke_linux_skill import run as installed_skill
from smoke_linux_codex import run as installed_codex
from smoke_linux_claude_bridge import run as synthetic_claude_bridge

MARKER = "PRODUCTBRAIN_DRAFT "


def invoke(binary, phase):
    run = subprocess.run(
        [binary, f"--draft-smoke-{phase}"], capture_output=True, text=True, timeout=25,
    )
    records = [json.loads(line.removeprefix(MARKER)) for line in run.stdout.splitlines()
               if line.startswith(MARKER)]
    assert run.returncode == 0 and len(records) == 1, (phase, run.returncode, run.stdout, run.stderr)
    return records[0]


def evidence(binary):
    result = subprocess.run([binary, "--evidence-smoke"], capture_output=True, text=True, timeout=25)
    rows = [json.loads(line.removeprefix(MARKER)) for line in result.stdout.splitlines()
            if line.startswith(MARKER)]
    assert result.returncode == 0 and rows == [{
        "state": "evidence_verified", "original_bytes": True,
        "missing_distinct": True, "invalid_locator_distinct": True,
    }], (result.returncode, result.stdout, result.stderr)
    print("Installed evidence smoke: exact original CRLF/Unicode, valid replacement, invalid and absent results distinct.")


def grants(binary):
    result = subprocess.run([binary, "--grants-smoke"], capture_output=True, text=True, timeout=25)
    rows = [json.loads(line.removeprefix(MARKER)) for line in result.stdout.splitlines()
            if line.startswith(MARKER)]
    assert result.returncode == 0 and rows == [{
        "state": "grants_verified", "exact": True, "private_denial": True,
        "revocation": True, "unrelated_read": True,
    }], (result.returncode, rows)
    print("Installed synthetic agent smoke: exact scoped read, private denial, owner revocation, unrelated read retained.")


def verify_blocked_argv(child, args, secret, *, timeout=1):
    """Observe the exec-complete child before sending any private stdin."""
    expected = b"\0".join(os.fsencode(arg) for arg in args) + b"\0"
    proc = Path(f"/proc/{child.pid}/cmdline")
    deadline = monotonic() + timeout
    while child.poll() is None:
        argv = proc.read_bytes()
        if argv:
            # Only an empty cmdline during exec may be retried; no unexpected
            # nonempty command or secret-bearing argv is ever tolerated.
            if argv != expected or secret in argv:
                raise AssertionError("Unexpected arguments for the context executable.")
            return
        if monotonic() >= deadline:
            break
        sleep(0.01)
    raise AssertionError("Could not observe complete context executable arguments.")


def context_cli(binary, root):
    env = dict(os.environ)
    env.pop("DISPLAY",None)
    env.pop("WAYLAND_DISPLAY",None)
    def stop(child):
        if child.poll() is None:
            child.kill()
        child.wait(timeout=5)
    with subprocess.Popen([binary,"--draft-smoke-cli-hold"],stdout=subprocess.PIPE,bufsize=0) as owner:
        try:
            marker = live_report(owner,MARKER.encode("ascii"))
            if marker.get("state") != "cli_ready" or not isinstance(marker.get("token"),str):
                raise AssertionError("The isolated CLI workspace was not ready.")
            token,ref = marker["token"],marker["reference"]
            payload = json.dumps({"grant":token,"request":{"id":"cli-1","version":1,
                "operation":"context.read","args":{"reference":ref}}}).encode("utf-8")
            with subprocess.Popen([binary,"context","read"],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE,env=env) as client:
                verify_blocked_argv(client, [binary,"context","read"], token.encode())
                out,err = client.communicate(payload,timeout=20)
                if client.returncode != 0 or err or token.encode() in out:
                    raise AssertionError("The headless authorized context read did not complete.")
                value = json.loads(out)
            if value.get("result",{}).get("reference") != ref or value["result"]["quote"] != (
                    "Existing paid editors retain edit rights.\r\n"):
                raise AssertionError("The exact authorized context wording was not returned.")
            truncated = subprocess.run([binary,"context","read"],input=payload[:-1],env=env,
                                       capture_output=True,timeout=20)
            if truncated.returncode != 2 or json.loads(truncated.stdout)["error"]["code"] != "invalid":
                raise AssertionError("Truncated JSON was not refused.")
            with tempfile.TemporaryDirectory(dir=root) as other:
                (Path(other) / ".productbrain-draft-smoke").write_text("fixture!\n",encoding="utf-8")
                other_env = env | {"XDG_DATA_HOME":other}
                graphical = dict(os.environ) | {"XDG_DATA_HOME":other}
                with subprocess.Popen([binary,"--draft-smoke-cli-hold"],env=graphical,
                                      stdout=subprocess.PIPE,bufsize=0) as other_owner:
                    try:
                        if live_report(other_owner,MARKER.encode("ascii")).get("state") != "cli_ready":
                            raise AssertionError("The other synthetic workspace did not start.")
                        denied = subprocess.run([binary,"context","read"],input=payload,
                                                env=other_env,capture_output=True,timeout=20)
                        if (denied.returncode != 3 or json.loads(denied.stdout)["error"]["code"] != "denied"
                                or token.encode() in denied.stdout + denied.stderr + truncated.stdout + truncated.stderr):
                            raise AssertionError("The foreign workspace grant was not refused without echo.")
                    finally:
                        stop(other_owner)
            replay = subprocess.run([binary,"context","read"],input=payload,env=env,capture_output=True,timeout=20)
            if replay.returncode != 0 or json.loads(replay.stdout) != value:
                raise AssertionError("The earlier exact local context changed after rejected reads.")
        finally:
            stop(owner)
    print("Installed CLI: display-free stdin query, exact JSON response, no grant in argv or diagnostics; truncated/cross-workspace inputs refused and original evidence unchanged.")


def pre_seed(binary, root):
    sample = invoke(binary, "sample")
    assert sample == {"state":"sample", "visible":True, "returned":True, "focus":True, "local_font":True, "storage_recovery":True}, sample
    assert not (root / "org.productbrain.desktop/workspace-v1").exists(), "Read-only example created a workspace."
    print("Installed first-launch example: offline font, no workspace seeded, and actual ENOSPC recovery diagnostic.")
    for compact, phase in [(False, "signature-review-ui"), (True, "signature-review-compact-ui")]:
        signature = invoke(binary, phase)
        assert signature["state"] == "signature_review_ui" and signature["compact"] is compact, signature
        assert signature["verified"] is True and len(signature["report"]) == 9, signature
        assert all(signature["report"].values()), signature
    assert not (root / "org.productbrain.desktop/workspace-v1").exists(), "Signature fixture created a workspace."
    print("Installed signature review fixture: four outcomes on desktop and 320px, exact source and focus, stale selection, fixed table, no writer.")
    relations = invoke(binary, "relationship-graph-ui")
    assert relations["state"] == "relationship_graph_ui" and relations["verified"] is True, relations
    assert all(relations["report"][key] is True for key in ("engine", "ordered", "exactSource", "focus", "expanded",
                                                           "graphParity", "compact", "fallback", "returnFocus")), relations
    print("Installed relationship replay: stateless packaged dependency trace, exact evidence and focus; bounded graph/list parity and compact fallback.")
    assert not (root / "org.productbrain.desktop/workspace-v1").exists(), "Relationship fixture created a workspace."
    conflict = invoke(binary, "claim-conflict-ui")
    assert conflict["state"] == "claim_conflict_ui" and conflict["verified"] is True, conflict
    assert len(conflict["report"]) == 9 and all(conflict["report"].values()), conflict
    assert not (root / "org.productbrain.desktop/workspace-v1").exists(), "Claim conflict fixture created a workspace."
    print("Installed claim comparison: exact paired passages, context gate, inspection-only handoff and denial; no workspace writer.")
    matrices = invoke(binary, "fixed-comparison-ui")
    assert matrices == {"state": "fixed_comparison_ui", "verified": True, "report": dict.fromkeys(
        ("wide", "typed", "parity", "protections", "selection", "keyboard", "exactSource", "compact", "expiry", "readOnly"), True)}, matrices
    assert not (root / "org.productbrain.desktop/workspace-v1").exists(), "Fixed comparison fixture created a workspace."
    print("Installed fixed comparison: 1280 and 390 layouts, exact fact/source parity, typed unknowns, retained selection/focus and no writer.")
    comparison = invoke(binary, "opportunity-comparison-ui")
    assert comparison["state"] == "opportunity_comparison_ui" and comparison["verified"] is True, comparison
    assert len(comparison["report"]) == 12 and all(value is True for value in comparison["report"].values()), comparison
    assert not (root / "org.productbrain.desktop/workspace-v1").exists(), "Opportunity comparison fixture created a workspace."
    print("Installed opportunity comparison fixture: same-name scope, cited brief, observed threshold, no rank/write, desktop and mobile focus.")
    grouped = invoke(binary, "grouped-approval")
    assert grouped == {"state":"grouped_approval_replay","fixture_only":True,
        "stale_bytes":True,"stale_generation":True,"crossed_scope":True,"extra_or_missing_case":True,
        "denied_no_effect":True,"single_winner":True,"rollback":True,"exact_read_only_lookup":True,
        "original_unchanged":True}, grouped
    assert not (root / "org.productbrain.desktop/workspace-v1").exists(), "Grouped replay opened an ordinary workspace."
    print("Installed packaged grouped replay: stale/extra/crossed requests wrote nothing, SQL race recorded once, injected receipt failure rolled back completely; exact lookup only.")

    artifact = invoke(binary, "artifact-studio-ui")
    assert artifact["state"] == "artifact_studio_ui" and artifact["verified"] is True and artifact["step"] == "done", artifact
    assert len(artifact["report"]) == 8 and all(artifact["report"].values()), artifact
    assert not (root / "org.productbrain.desktop/workspace-v1").exists(), "Artifact Studio fixture created a workspace."
    print("Installed Artifact Studio: QA to investor withheld private wording, kept safeguards, blocked an unreviewed recipient and restored focus.")
    portable = invoke(binary, "portable-contract")
    flags = ("fixture_only", "reopened_exact", "payload_mutation_denied", "qualifier_change_stale",
             "crossed_scope", "expired_reply", "required_coverage", "scope_and_check_parity", "seat_protection",
             "open_stays_blocked", "literal_markdown", "formula_neutralized", "audience_redacted",
             "gherkin_disabled", "transfer_disabled")
    assert portable == {"state":"portable_contract_replay", **dict.fromkeys(flags, True)}, portable
    assert not (root / "org.productbrain.desktop/workspace-v1").exists(), "Portable replay opened an ordinary workspace."
    print("Installed packaged portable contract: exact local reopen, stale/scope/expiry denial, shared protected Markdown/JSON/CSV, no send.")
    verification = invoke(binary, "build-verification")
    flags = ("fixture_only", "build12_mismatch", "build13_pass", "older_receipt_preserved",
             "crossed_build_denied", "inadmissible_proof_denied", "self_verification_denied", "correction_preview_only",
             "expired_and_replay_denied", "single_completion_recovered")
    assert verification == {"state":"build_verification_replay", **dict.fromkeys(flags, True)}, verification
    assert not (root / "org.productbrain.desktop/workspace-v1").exists(), "Build replay opened an ordinary workspace."
    print("Installed packaged build verification: Build 12 seat mismatch, Build 13 audited pass, earlier receipt unchanged; expired/repeated correction denied and one result recovered.")
    study = invoke(binary, "completion-counter")
    flags = ("fixture_only", "default_off", "explicit_consent", "agent_and_ui_once", "repeat_excluded",
             "missing_partial_internal_excluded", "diagnostics_separate", "opt_out_stops", "study_rows_purged",
             "product_bytes_preserved")
    assert study == {"state":"completion_counter_replay", **dict.fromkeys(flags, True)}, study
    assert not (root / "org.productbrain.desktop/workspace-v1").exists(), "Study replay opened an ordinary workspace."
    print("Installed packaged local study: off by default, agent and UI qualify once with scoped proof, diagnostics separately, study purge preserves product bytes.")
    reconsideration = invoke(binary, "aggregate-reconsideration")
    flags = ("fixture_only", "delta_exact", "comparison_suppressed", "threshold_question_once", "two_episodes",
             "reasoning_linked", "partial_reset_blocked", "wrong_and_expired_denied", "suspended_history_retained",
             "no_policy_change")
    assert reconsideration == {"state":"aggregate_reconsideration_replay", **dict.fromkeys(flags, True)}, reconsideration
    assert not (root / "org.productbrain.desktop/workspace-v1").exists(), "Aggregate replay opened an ordinary workspace."
    print("Installed packaged aggregate reconsideration: +4pp, one scoped threshold question, two episodes, and no policy write; expired, wrong and partial data denied.")
    changes = invoke(binary, "changed-evidence")
    flags = ("fixture_only", "one_material_question", "exact_old_and_new", "format_only_and_unrelated_unchanged",
             "relocation_not_remapped", "repeat_stable", "revoked_fail_closed", "dated_fallback",
             "decision_packet_receipt_unchanged")
    assert changes == {"state":"changed_evidence_replay", **dict.fromkeys(flags, True)}, changes
    assert not (root / "org.productbrain.desktop/workspace-v1").exists(), "Changed evidence replay opened an ordinary workspace."
    print("Installed packaged changed evidence: one scoped review question, exact old/new passages, unrelated and formatting-only unaffected; revocation and date-only fallback.")




    containment = invoke(binary, "connector-containment")
    flags = ("fixture_only", "private_quiet", "approved_hosts_fields_only", "read_only",
             "quarantined_after_revoke", "scoped_dated_retention", "unrelated_available",
             "global_off", "deletion_separate", "manifest_live_unverified")
    assert containment == {"state":"connector_containment_replay", **dict.fromkeys(flags, True)}, containment
    assert not (root / "org.productbrain.desktop/workspace-v1").exists(), "Containment replay opened an ordinary workspace."
    print("Installed connector containment: fictional envelope trace only, private/off quiet, scoped simulated reads, late data discarded, dated retention kept; no live or packet-capture claim.")

    connector = invoke(binary, "connector-contract")
    flags = ("fixture_only", "misbound_identity", "mismatched_grant", "queued_cancelled",
             "cancelled_not_checkpointed", "revoked_inflight", "retained_typed", "unrelated_available",
             "redacted", "explicit_tombstone")
    assert connector == {"state":"connector_contract_replay", **dict.fromkeys(flags, True)}, connector
    assert not (root / "org.productbrain.desktop/workspace-v1").exists(), "Connector replay opened an ordinary workspace."
    print("Installed connector contract: identity/grant denial, cancellation and revocation, typed dated records, redaction, tombstones and unrelated reads; fake adapter only.")


    release = invoke(binary, "artifact-release-ui")
    assert release["state"] == "artifact_release_ui" and release["verified"] is True and release["step"] == "done", release
    assert len(release["report"]) == 8 and all(release["report"].values()), release
    assert not (root / "org.productbrain.desktop/workspace-v1").exists(), "Owner review fixture created a workspace."
    print("Installed owner release rehearsal: exact review, local selection, recipient and digest invalidation, one synthetic receipt and no uncertain retry.")

    refused = subprocess.run([binary, "--draft-smoke-stakeholder-document", "--input=untrusted.html"],
                             capture_output=True, text=True, timeout=12)
    assert refused.returncode == 2 and MARKER not in refused.stdout, (refused.returncode, refused.stdout)
    document = invoke(binary, "stakeholder-document")
    flags = ("fixture_only", "deterministic", "accessible_headings", "eight_citations", "rtl_preserved",
             "figure_alt_caption", "no_remote_or_active", "protected_exact", "reviewed_public_redaction",
             "audience_binding_removed", "manifest_required", "markdown_fallback")
    assert document == {"state":"stakeholder_document_replay", **dict.fromkeys(flags, True)}, document
    assert not (root / "org.productbrain.desktop/workspace-v1").exists(), "Stakeholder replay opened an ordinary workspace."
    print("Installed stakeholder document: deterministic accessible HTML, eight citations, reviewed public redaction, no send.")
    refused = subprocess.run([binary, "--draft-smoke-selected-file-watch", "--input=ordinary-workspace"],
                             capture_output=True, text=True, timeout=12)
    assert refused.returncode == 2 and MARKER not in refused.stdout, (refused.returncode, refused.stdout)
    watched = invoke(binary, "selected-file-watch")
    flags = ("fixture_only", "coalesced", "unstable_denied", "exact_history", "missed_reconciled",
             "symlink_denied", "revoked_no_effect", "unrelated_unread", "no_daemon")
    assert watched == {"state":"selected_file_watch_replay", **dict.fromkeys(flags, True)}, watched
    assert not (root / "org.productbrain.desktop/workspace-v1").exists(), "Selected file replay opened an ordinary workspace."
    print("Installed selected file fixture: one coalesced update, exact original, scoped missed-event recovery, no symlink, post-revoke or daemon effect.")
    refused = subprocess.run([binary, "--draft-smoke-durable-connector-sync", "--input=ordinary-workspace"],
                             capture_output=True, text=True, timeout=12)
    assert refused.returncode == 2 and MARKER not in refused.stdout, (refused.returncode, refused.stdout)
    sync = invoke(binary, "durable-connector-sync")
    flags = ("fixture_only", "atomic_restart", "last_good_retained", "expired_fence_refused",
             "one_revision", "reply_loss_replay", "account_isolated")
    assert sync == {"state":"durable_connector_sync_replay", **dict.fromkeys(flags, True)}, sync
    assert not (root / "org.productbrain.desktop/workspace-v1").exists(), "Sync replay opened an ordinary workspace."
    print("Installed durable sync fixture: truncated page rolled back, fenced stale worker refused, last-good preserved, exact restart across two accounts.")

    github = invoke(binary, "github-evidence")
    flags = ("fixture_only", "recorded_consent", "exact_build12", "exact_build13", "ci_not_behavior_proof",
             "crossed_repository", "crossed_sha", "crossed_attempt", "crossed_cursor", "unsafe_link_refused",
             "inert_excerpt", "revoked", "portable_fallback")
    assert github == {"state":"github_evidence_replay", **dict.fromkeys(flags, True)}, github
    assert not (root / "org.productbrain.desktop/workspace-v1").exists(), "GitHub replay opened an ordinary workspace."
    print("Installed packaged GitHub replay: fake consent and exact immutable builds, wrong scope denied, revocation leaves portable fallback.")

    notion = invoke(binary, "notion-references")
    flags = ("fixture_only", "exact_original", "exact_revised", "stable_reference", "ordered_selected_segments",
             "nested_withheld", "moved_page_denied", "paused_local_exact", "wrong_revision_denied", "revoked_denied")
    assert notion == {"state":"notion_references_replay", **dict.fromkeys(flags, True)}, notion
    assert not (root / "org.productbrain.desktop/workspace-v1").exists(), "Notion replay opened an ordinary workspace."
    print("Installed packaged Notion replay: exact selected fixture citations, nested data withheld, retained original through pause, revocation denied.")

    linear = invoke(binary, "linear-intent")
    flags = ("fixture_only", "exact_original", "edited_attribution", "selected_backlink",
             "closed_not_deployment", "unauthorized_selection", "inert_prose", "unbound_fallback")
    assert linear == {"state":"linear_intent_replay", **dict.fromkeys(flags, True)}, linear
    assert not (root / "org.productbrain.desktop/workspace-v1").exists(), "Linear replay opened an ordinary workspace."
    print("Installed packaged Linear replay: attributed exact versions, selected backlink withdrawal, closed is not deployment, scoped denial and unbound manual fallback.")

    refused = subprocess.run([binary, "--draft-smoke-portable-host", "--input=ordinary-workspace"],
                             capture_output=True, text=True, timeout=12)
    assert refused.returncode == 2 and MARKER not in refused.stdout, (refused.returncode, refused.stdout)
    portable_host = invoke(binary, "portable-host")
    flags = ("fixture_only", "cloud_file_exchange", "cloud_redacted_minimum", "cloud_exact_protection",
             "cloud_stale_historical", "cloud_forged_action_refused", "cloud_intake_off_text", "cloud_no_apply",
             "host_text_parity", "host_escaped", "host_passive", "host_network_denied", "host_unsupported_text_only",
             "host_exact_local_open", "host_foreign_open_denied", "host_expired_scope_generic", "host_resource_reauthorizes",
             "host_no_policy_effect")
    assert portable_host == {"state":"portable_host_replay", **dict.fromkeys(flags, True)}, portable_host
    assert not (root / "org.productbrain.desktop/workspace-v1").exists(), "Portable host replay opened an ordinary workspace."
    print("Installed benign portable host replay: reviewed file exchange only, no apply, passive text parity and exact local inspect action.")

    adaptive = invoke(binary, "adaptive-catalog-ui")
    flags = ("catalog", "compact", "allowed", "escaped", "fixedPosition", "authored", "denied",
             "rejected", "stale", "fixedFallback", "keyboard")
    assert adaptive == {"state":"adaptive_catalog_ui", "verified":True, "step":"keyboard-return",
                        "report":dict.fromkeys(flags,True)}, adaptive
    assert not (root / "org.productbrain.desktop/workspace-v1").exists(), "Adaptive catalog fixture opened an ordinary workspace."
    print("Installed compact adaptive catalog: fixture read gates, static catalog, fixed protections and unknowns, denied layout and keyboard return.")


def verify_unmarked_denials(binary, root):
    for scenario in ("signature-review-ui", "relationship-graph-ui", "opportunity-comparison-ui", "grouped-approval", "portable-contract", "stakeholder-document", "build-verification", "github-evidence", "completion-counter", "selected-file-watch", "notion-references", "connector-contract", "durable-connector-sync", "aggregate-reconsideration", "linear-intent", "changed-evidence", "portable-host", "connector-containment", "fixed-comparison-ui"):
        denied = subprocess.run([binary, "--draft-smoke-" + scenario],
                                capture_output=True, text=True, timeout=20)
        assert denied.returncode == 2 and MARKER not in denied.stdout, (scenario, denied.returncode, denied.stdout, denied.stderr)
    assert not (root / "org.productbrain.desktop/workspace-v1").exists(), "Denied fixture created a workspace."
    print("Installed unmarked fixture launches: refused without creating a workspace.")


def main(binary, *, readonly_only=False, draft_only=False,
         denials_only=False, readonly_cases_only=False):
    root = Path(os.environ["XDG_DATA_HOME"])
    marker = root / ".productbrain-draft-smoke"
    if not draft_only and not readonly_cases_only:
        verify_unmarked_denials(binary, root)
    if denials_only:
        return
    with marker.open("x", encoding="utf-8") as handle:
        handle.write("fixture!\n")
    try:
        if not draft_only:
            pre_seed(binary, root)
        if readonly_only or readonly_cases_only:
            return
        seed = invoke(binary, "seed")
        assert seed["state"] == "saved" and seed["revision"] == 1 and seed["receipt"], seed
        stale = invoke(binary, "conflict")
        assert stale == {"state": "conflict", "revision": 1}, stale
        reopened = invoke(binary, "reopen")
        assert reopened == {
            "state": "focus", "case_id": "a" * 32, "case_name": "Paid editor control",
            "outcome": "Keep editing rights", "revision": 1, "focused": True,
        }, reopened
        print("Installed draft smoke: durable receipt, stale save refused, saved case content and keyboard focus restored after restart.")
        evidence(binary)
        grants(binary)
        committed = invoke(binary, "jobs-commit")
        reopened = invoke(binary, "jobs-reopen")
        assert reopened == committed and committed["state"] == "job_fixture", (committed, reopened)
        assert committed["identical"] and committed["results"] == 1 and len(committed["receipt"]) == 64, committed
        print("Installed investigation fixture: one result, one durable receipt across restart and two replays.")
        settings_root = Path(os.environ["XDG_CONFIG_HOME"]) / "autostart"
        registrations = list(settings_root.iterdir()) if settings_root.exists() else []
        lifecycle = invoke(binary, "background")
        assert lifecycle == {"state":"background_fixture", "default_off":True, "revoked_blocked":True,
                             "wake_rechecked":True, "local_reads":1, "window_restored":True}, lifecycle
        after = list(settings_root.iterdir()) if settings_root.exists() else []
        assert after == registrations, after
        assert not (root / "org.productbrain.desktop/workspace-v1/.productbrain.owner.json").exists()
        print("Installed background fixture: hidden window restored, default off, wake/revoke gates, clean quit and no autostart.")
        overview = invoke(binary, "overview")
        assert overview["state"] == "overview", overview
        assert all(overview[k] is True for k in ("sparse", "scoped", "restored", "cohort_scoped", "incomparable", "links")), overview
        assert len(overview["original"]) == 32 and len(overview["withdrawal"]) == 32, overview
        assert overview["original"] != overview["withdrawal"], overview
        assert invoke(binary, "overview") == overview, "Explorer receipts changed across app restart."
        print("Installed explorer fixture: two cohorts, aliased name on page two, exact incomparable revisions, focus and scope restored; link and withdrawal receipts survived restart.")
        print("Installed overview fixture: sparse and populated perspectives remained scoped after same-name product switch and a late reply.")
        explorer = invoke(binary, "product-explorer-ui")
        assert explorer["state"] == "product_explorer_ui", explorer
        assert all(explorer["report"][key] is True for key in ("verified", "sparseSafe", "scoped", "focus", "rebase")), explorer
        print("Installed explorer: 10,000 disposable records, scoped alias, exact page-two inspection, restored focus and explicit snapshot rebase.")
        feature = invoke(binary, "feature-detail-ui")
        assert feature["state"] == "feature_detail_ui", feature
        assert all(feature["report"][key] is True for key in ("verified", "unchangedGuard", "originals", "deniedHidden", "missingSafe", "readOnly")), feature
        print("Installed feature fixture: unchanged editor safeguard, scoped exception, two contradictory originals, restricted metadata withheld, missing evidence and read-only scenario.")
        settings = invoke(binary, "workspace-settings-ui")
        assert settings["state"] == "workspace_settings_ui", settings
        assert all(settings["report"][key] is True for key in ("verified", "expired", "revoked", "backgroundOff", "denialSafe", "retrySafe", "redacted", "focus", "localDraft")), settings
        print("Installed settings fixture: revoked queued read, expired health, recoverable storage denial, redaction, Escape focus and preserved local work.")
        assert invoke(binary, "discovery") == {"state":"discovery_fixture", "bounded":True, "resumed":True,
            "distinct_origins":True, "no_duplicates":True, "discarded":True, "bridge":True, "rejected_root_recovered":True,
                                             "draft_unchanged":True}
        print("Installed discovery fixture: bounded root, corrupt and hostile inputs isolated, resume, distinct origins and replay without duplicates.")
        behavior, raw = invoke(binary, "behavior"), invoke(binary, "behavior-raw")
        assert behavior["state"] == raw["state"] == "behavior_fixture"
        assert all(behavior[k] is True for k in ("guest", "enterprise", "editor", "unknown", "all_vs_unspecified", "next_only"))
        assert (behavior["exception"], behavior["outside"]) == ("applies", "inapplicable")
        assert [r["evidence"] for r in behavior["reports"]] == [["report-a"], ["report-b"]]
        assert raw["exception"] == "not_evaluated" and raw["reports"] == behavior["reports"]
        assert raw["stored"] == behavior["stored"]
        print("Installed behavior boundary: explicit guest scope, enterprise unknown, protected editor, next-not-series, both reports preserved, and exact raw records reopened with evaluation off.")
        history_lens = invoke(binary, "history-lens-ui")
        history_keys = ("ownerScope", "recipient", "earlier", "separate", "exactBytes", "restored", "current",
                        "hidden", "preserved", "fallbackExact", "back")
        assert history_lens == {"state":"history_lens_ui","verified":True,"step":"fallback",
                                "assertions":dict.fromkeys(history_keys, True)}, history_lens
        print("Installed history lens: exact owner-scoped fixture bytes, separate cutoffs, correction, receipt, denied revision, fallback and restored focus.")
        history = invoke(binary, "history")
        assert history == {
            "state":"history_fixture", "earlier":["v1"], "pilot":["v2"], "general":["v1"],
            "unknown":["v3"], "open":["open"], "exact":True,
            "stamps":["2026-04-01T00:00:00Z", "2026-04-09T00:00:00Z", "2026-04-09T00:00:00Z"],
            "receiver":"product-team", "raw":"historical_selector_off",
            "retained_selection":["v1","v1","v1"],
        }, history
        assert invoke(binary, "history-reopen") == history
        print("Installed history boundary: late memo excluded from earlier knowledge, exact CRLF citation retained, scoped supersession and unknown/open separated after restart.")
        relations = invoke(binary, "relations")
        assert relations == {
            "state":"relations_fixture", "predicate_count":14, "cycle":True, "truncated":True,
            "indexes":[True,True], "scoped":True, "exact_after_disable":True,
            "first":["seat-impact","disagreement","edge-000","edge-001","edge-002","edge-003"],
            "second":["edge-004","edge-005","edge-006","edge-007","edge-008","edge-009"],
            "reverse":"Prerequisite for", "conflict":"symmetric_conflict", "overlap":"incomparable",
            "nodes_unique":True, "receipt":[["seat-impact","trial#bill"]],
        }, relations
        assert invoke(binary, "relations-reopen") == relations
        print("Installed relationships boundary: both index directions, stable page two, unique nodes and cycle, explicit cap, incomparable contradiction and exact evidence path retained after restart.")
        origins = invoke(binary, "provenance")
        assert origins == {"state":"provenance","opened_old":True,"compare":True,"compare_focus":True,"restored":True,
                           "data":{"state":"origins_fixture","origin_count":1,"unknown":1,"before":True,
                                   "after":True,"reverse":True,"recovery":True}}, origins
        print("Installed evidence provenance: same-name versions compared in WebView, original exact citation reopened, draft edit/focus restored; one origin plus unknown, separate correction and reverse links.")
        retrieval = invoke(binary, "retrieval")
        assert retrieval["state"] == "retrieval_fixture", retrieval
        assert all(retrieval[k] is True for k in ("scope","exact","paging","interrupted")), retrieval
        assert retrieval["bytes"] > 0 and [m["queries"] for m in retrieval["metrics"]] == [12,36], retrieval
        assert all(m["recall_at_3"] == 1.0 and m["p95_ms"] >= 0 for m in retrieval["metrics"]), retrieval
        print("Installed scoped retrieval boundary: foreign and wrong-action rows excluded, exact passage survives index-off, stable page after failure, synthetic metrics: "
              + json.dumps({"metrics":retrieval["metrics"],"bytes":retrieval["bytes"]},sort_keys=True))
        coverage = invoke(binary, "coverage")
        assert coverage == {"state":"coverage_fixture","unaffected":True,"revoked":True,"stale":True,
                            "changed_only":True,"corrupt_local":True,"hidden":True,
                            "timestamps_only":True,"questions":True}, coverage
        print("Installed partial knowledge boundary: revoked and stale inputs shown, unaffected source remains usable, only changed dependent refreshed, and rollback shows verified timestamps only.")
        with subprocess.Popen([binary,"--draft-smoke-continuity-cut"],stdout=subprocess.PIPE,bufsize=0) as native:
            try:
                ready = live_report(native,MARKER.encode("ascii"))
                assert ready["state"] == "continuity_ready" and ready["new"] == ready["old"] + 1, ready
                assert native.poll() is None, "The app quit before the forced restart."
                native.kill()
                assert native.wait(timeout=5) < 0
            finally:
                if native.poll() is None:
                    native.kill()
        owner = root / "org.productbrain.desktop/workspace-v1/.productbrain.owner.json"
        deadline = monotonic() + 10
        while owner.exists() and monotonic() < deadline:
            sleep(.05)
        assert not owner.exists(), "The killed app's workspace lease was not released."
        assert invoke(binary,"continuity-reopen") == {
            "state":"continuity_reopened","stable_draft":True,"changed_once":True,"control":True,
            "original_bytes":True,"new_bytes":True,"prior_policy":True,
        }
        print("Installed decision continuity: injected write failure, forced native process kill after evidence update, exact original and revised quotes, protected editor and prior policy recovered.")
        operations = invoke(binary,"operations")
        assert operations == {"state":"operation_fixture","parity":True,"expiry":True,"strict":True,
                              "reloaded":True,"unchanged":True,"compatible":True}, operations
        print("Installed registry boundary: in-process/JSON parity, invalid self-approval field and expired lease refused, exact evidence unchanged, local reauthorization restores read.")
        packet = invoke(binary, "context-packet")
        assert packet["state"] == "context_packet_fixture"
        assert all(packet[name] is True for name in (
            "unchanged", "scope", "deterministic", "sensitive_excluded", "atomic_budget"))
        assert len(packet["digest"]) == 64
        preview = packet["markdown"]
        assert "## Original qualifiers" in preview and "only at the next scheduled renewal" in preview
        assert "Existing editors keep edit access" in preview
        assert "Guest comments must not add a paid seat" in preview
        assert "## Open questions" in preview and "## Rejected alternatives" in preview
        assert "This preview has not been sent" in preview and "BILLING-8137" not in preview
        print("Installed context packet: exact scoped renewal and seat controls, mandatory budget stop, deterministic digest, unrelated billing excluded, inspected local Markdown.")
        overview_packet = invoke(binary, "investigation-ui")
        assert overview_packet == {"state": "investigation_ui", "verified": True, "step": "reopen-identical", "case": "e" * 32}
        investigation = invoke(binary, "investigation-replay")
        assert investigation == {"state": "investigation_fixture", "same_id": True, "local_receipt": True,
                                 "replay_refused": True, "unchanged": True, "scope": True}, investigation
        print("Installed investigation: prepared from the saved case in WebView, inspected and selected Markdown without launch, restored focus, reopened same question, recovered one result after expiry and rejected two replays.")
        material_review = invoke(binary, "material-review-ui")
        assert material_review == {"state":"material_review_ui","verified":True,"step":"recover"}
        print("Installed material review: actual UI showed one question with no default, leave-open preserved dependent work, stale approval refused, an explicit choice generated one receipt, and disabling confirmation preserved it.")
        reply = invoke(binary, "agent-reply")
        assert reply == {"state":"agent_reply_fixture","rolled_back":True,"crossed":True,
                         "expired":True,"history":True,"approval_refused":True,"rollback":True,
                         "one_effect":True}, reply
        print("Installed reply correlation: interrupted write rolled back, expired and crossed responses denied, one receipt after two replays, authorized history only, intake disabled with request retained.")
        navigation = invoke(binary, "workspace-nav-ui")
        assert navigation == {"state":"workspace_nav_ui","verified":True,"step":"return"}, navigation
        print("Installed workspace navigation: two same-name synthetic products kept scope, then selection, focus, scroll and unsaved draft survived return.")
        print("Installed measurement fixture: WebView table and chart showed +4 percentage points; a missing denominator and a different cohort cleared comparison; keyboard focus reached the table.")
        attention = invoke(binary, "attention-home-ui")
        assert attention == {"state":"attention_home_ui","verified":True,"step":"fallback"}, attention
        print("Installed attention Home: groups, exact citation, stable repeated scan, deferral retained after policy change, and failed coverage keeps saved work.")
        search = invoke(binary, "command-search-ui")
        assert search == {"state":"command_search_ui","verified":True,"step":"revoke"}, search
        print("Installed command search: keyboard shortcut, ambiguous former names, keyboard inspection and query return, native form fallback and revocation clear.")
        context_cli(binary,root)
        owner = root / "org.productbrain.desktop/workspace-v1/.productbrain.owner.json"
        deadline = monotonic() + 10
        while owner.exists() and monotonic() < deadline:
            sleep(.05)
        assert not owner.exists(), "CLI owner did not release its workspace before MCP verification."
        mcp_cli(binary,root)
        installed_skill(binary,root)
        host = os.environ.get("PB_CODEX_FIXTURE_EXE")
        if host:
            deadline = monotonic() + 10
            while owner.exists() and monotonic() < deadline:
                sleep(.05)
            assert not owner.exists(), "MCP fixture owner lifetime overlapped actual-host qualification."
            codex_trace = installed_codex(binary, root, host)
            deadline = monotonic() + 10
            while owner.exists() and monotonic() < deadline:
                sleep(.05)
            assert not owner.exists(), "Host fixture owner did not release the workspace."
            paired = invoke(binary, "paired-entrances")
            assert paired["state"] == "paired_entrances_fixture"
            assert paired["case"] == overview_packet["case"] == codex_trace["case"] and codex_trace["observed"]
            assert all(paired[name] is True for name in ("manual", "scope", "one_evidence_receipt", "stale_denied", "no_agent_approval"))
            assert len(paired["owner_receipt"]) == 64 and paired["work"].startswith("investigation-")
            print("Installed paired entrances: actual Codex scoped read and ProductBrain manual handoff matched the same saved case; explicit isolated owner exception, correlated seat evidence and restart recovery; no direct host launch.")
        deadline = monotonic() + 10
        while owner.exists() and monotonic() < deadline:
            sleep(.05)
        assert not owner.exists(), "Previous fixture owner did not release the workspace before the synthetic Claude bridge."
        claude_bridge = synthetic_claude_bridge(binary,root)
        assert claude_bridge == {"case":overview_packet["case"], "actual_claude_host":False}, claude_bridge
        deadline = monotonic() + 10
        while owner.exists() and monotonic() < deadline:
            sleep(.05)
        assert not owner.exists(), "Synthetic Claude bridge owner did not release the workspace."
        trial = invoke(binary, "what-if-ui")
        assert trial == {"state":"what_if_ui","verified":True,"step":"discard"}, trial
        reopened_trial = invoke(binary, "what-if-reopen")
        assert reopened_trial == {"state":"what_if_reopened","a_absent":True,"b_survived":True,
            "decision_unchanged":True,"receipts_unchanged":True,"evidence_unchanged":True}, reopened_trial
        print("Installed what-if: exact expiry, enterprise and protected cohorts, preview and export; after discard and app restart, B and byte-exact originals survived.")
        lifecycle = invoke(binary, "review-lifecycle-ui")
        assert lifecycle == {"state":"review_lifecycle_ui","verified":True,"step":"lookup"}, lifecycle
        print("Installed fictional review lifecycle: real XState and WebView choice, cancellation, stale preview, lost reply, in-memory rehydration and exact simulated receipt; no policy effect or durable write.")
        # Last because this explicit UI save intentionally changes the disposable draft.
        canvas = invoke(binary, "read-first-canvas-ui")
        assert canvas == {"state":"read_first_canvas_ui","verified":True,"step":"reopen"}, canvas
        print("Installed read-first canvas: one focused field, blur saved nothing, simulated failure kept local copy, explicit save reopened and second edit canceled.")
    finally:
        marker.unlink()


if __name__ == "__main__":
    args = sys.argv[1:]
    mode = args[1] if len(args) == 2 else ""
    modes = ("--readonly-only", "--draft-only", "--denials-only", "--readonly-cases-only")
    if not 1 <= len(args) <= 2 or mode not in ("", *modes):
        raise SystemExit(f"Usage: smoke_linux_draft.py BINARY [{'|'.join(modes)}]")
    main(args[0], readonly_only=mode == "--readonly-only", draft_only=mode == "--draft-only",
         denials_only=mode == "--denials-only", readonly_cases_only=mode == "--readonly-cases-only")
