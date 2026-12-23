from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import sqlite3
import unittest

from engine.python import workspace_recovery as recovery
from engine.python.approval_owner import ApprovalOwner
from engine.python.draft_api import action as draft_action
from engine.python.evidence_store import EvidenceStore
from engine.python.local_what_if import action as what_if
from engine.python.workspace_lock import own_workspace
from engine.python.workspace_service import _workspace_id


class PrivateVariantRecovery(unittest.TestCase):
    def test_real_private_journal_refuses_offline_backup_without_loss(self):
        with TemporaryDirectory() as temp:
            parent=Path(temp).resolve()
            workspace=parent/"live"
            workspace.mkdir(mode=0o700)
            journal=workspace/"local-private-variants-v1.sqlite3"
            with own_workspace(workspace) as fd:
                initial=draft_action(workspace,"read_draft",None)["record"]
                body=initial["body"]
                case=body["cases"][0]
                case.update(name="Guest comment",condition="Next invitation",outcome="No extra seat")
                self.assertEqual(draft_action(workspace,"save_draft",{"revision":initial["revision"],"body":body})["state"],"saved")
                saved=draft_action(workspace,"read_draft",None)["record"]
                product=saved["product"]
                with closing(sqlite3.connect(workspace/"evidence-v1.sqlite3")) as db:
                    ref=EvidenceStore(db).ingest(product,"policy",b"Paid editors retain access.\r\n")
                owner=ApprovalOwner(workspace,workspace_identity=_workspace_id(fd),session="9"*32,
                    clock=lambda:datetime(2026,12,20,17,tzinfo=timezone.utc))
                scope={"product":product,"case_id":case["id"]}
                metadata={"conditions":[{"condition":"Next invitation"}],"outcome":"No extra seat",
                    "protections":{"state":"recorded","items":["Paid editors retain access."]},
                    "exclusions":{"state":"none","items":[]},"questions":{"state":"unknown","items":[]},
                    "effective_from":"2026-12-20T16:00:00Z","effective_end":{"state":"open"}}
                request={**scope,"draft":saved["draft"],"draft_revision":saved["revision"],"draft_receipt":saved["receipt"],
                    "locators":[{"reference":ref,"start_line":None,"end_line":None}],"metadata":metadata}
                prepared=owner("prepare_baseline",request)
                approved=owner("approve_baseline",{**request,"review_digest":prepared["review_digest"],
                    "choice":"approve_selected","attempt":"1"*32})
                self.assertEqual(approved["state"],"recorded")
                exact={"scope":{**scope,**{k:saved[k] for k in ("draft","revision","receipt")}},
                    "baseline_receipt":approved["receipt"]}
                mapping={"action":"comment","object":"document","actor":"guest","cohort":"new-guests",
                    "secondary_cohort":"enterprise","extent":"single","condition":"Next invitation","outcome":"No extra seat",
                    "controls":[{"text":"Paid editors retain access.","actor":"paid-editor"}],"exclusions":[],
                    "options":[{"outcome":"Can comment without extra seat","effects":[]},{"outcome":"No extra seat","effects":[]}],
                    "confirmed":True}
                payload={**exact,"mapping":mapping}
                before={p.name:p.read_bytes() for p in workspace.iterdir()}
                for invalid in ({**payload,"action":"typo"},{**payload,"action":"model","extra":True},
                    {**payload,"action":"fork","digest":"0"*64,"change":{"label":"X","outcome":"No extra seat","excludes":[],"expires_at":None}},
                    {**payload,"action":"export","variant":"x","local_only":False},
                    {**exact,"action":"basis","mapping":mapping}):
                    self.assertEqual(what_if(owner,invalid),{"state":"unavailable"})
                    self.assertFalse(journal.exists())
                    self.assertEqual({p.name:p.read_bytes() for p in workspace.iterdir()},before)
                self.assertEqual(what_if(owner,{**exact,"action":"basis"})["state"],"model_basis")
                self.assertFalse(journal.exists())
                prepared_model=what_if(owner,{**payload,"action":"prepare_model"})
                self.assertEqual(prepared_model["state"],"model_ready")
                self.assertFalse(journal.exists())
                self.assertEqual({p.name:p.read_bytes() for p in workspace.iterdir()},before)
                pure={**payload,"action":"trial","digest":prepared_model["digest"],
                    "change":{"outcome":"Can comment without extra seat","excludes":["enterprise"],"expires_at":None}}
                self.assertEqual(what_if(owner,pure)["state"],"trial_preview")
                self.assertFalse(journal.exists())
                invalid={**pure,"action":"save_trial","attempt":"a"*32,"change":{**pure["change"],"label":"Invalid","outcome":"Unreviewed"}}
                self.assertEqual(what_if(owner,invalid),{"state":"unavailable"})
                self.assertFalse(journal.exists())
                # A single explicit atomic save binds mapping and variant;
                # repeated exact attempts do not duplicate, and conflicting
                # replay cannot alter an already saved variant.
                save={**pure,"action":"save_trial","attempt":"a"*32,"change":{**pure["change"],"label":"Reviewed trial"}}
                first_save=what_if(owner,save)
                self.assertEqual(first_save["state"],"private_variant")
                saved_journal=journal.read_bytes()
                self.assertEqual(what_if(owner,save),first_save)
                self.assertEqual(what_if(owner,{**save,"change":{**save["change"],"label":"Changed attempt"}}),{"state":"unavailable"})
                self.assertEqual(journal.read_bytes(),saved_journal)
                self.assertEqual(what_if(owner,{**exact,"action":"basis"})["remembered"],mapping)
                self.assertEqual(what_if(owner,{**payload,"action":"prepare_model"})["variants"][0]["id"],first_save["variant"])
                # An actual SQLite insert refusal after the mapping write
                # rolls the mapping and variant back as one transaction.
                changed_mapping={**mapping,"options":[{"outcome":"Alternate reviewed outcome","effects":[]},mapping["options"][1]]}
                changed_payload={**payload,"mapping":changed_mapping}
                changed_preparation=what_if(owner,{**changed_payload,"action":"prepare_model"})
                with sqlite3.connect(journal) as db:
                    db.execute("CREATE TRIGGER refuse_variant BEFORE INSERT ON private_alternatives BEGIN SELECT RAISE(ABORT,'Injected owner save denial'); END")
                before_failed_save=journal.read_bytes()
                rejected={**changed_payload,"action":"save_trial","digest":changed_preparation["digest"],"attempt":"b"*32,
                          "change":{"label":"Rollback witness","outcome":"Alternate reviewed outcome","excludes":[],"expires_at":None}}
                self.assertEqual(what_if(owner,rejected),{"state":"unavailable"})
                self.assertEqual(journal.read_bytes(),before_failed_save)
                self.assertEqual(what_if(owner,{**exact,"action":"basis"})["remembered"],mapping)
                with sqlite3.connect(journal) as db:db.execute("DROP TRIGGER refuse_variant")
                # Preserve the old explicitly authorized model/fork API and
                # its private journal and recovery assertions below.
                model=what_if(owner,{**payload,"action":"model"})
                self.assertEqual(model["state"],"model_ready")
                trial_request={**payload,"action":"trial","digest":model["digest"],
                    "change":{"outcome":"Can comment without extra seat","excludes":[],"expires_at":None}}
                model_bytes={p.name:p.read_bytes() for p in workspace.glob("*.sqlite3")}
                trial=what_if(owner,trial_request)
                self.assertEqual(trial["state"],"trial_preview")
                self.assertNotIn("variant",trial);self.assertNotIn("discard_token",trial)
                self.assertEqual({r["id"]:r["state"] for r in trial["cases"]}[case["id"]],"changed")
                self.assertEqual(next(r for r in trial["cases"] if r["id"]=="secondary-cohort")["state"],"changed")
                selected=what_if(owner,{**trial_request,"change":{**trial_request["change"],"excludes":["enterprise"]}})
                self.assertEqual(next(r for r in selected["cases"] if r["id"]=="secondary-cohort")["reason"],"excluded")
                self.assertEqual(next(r for r in selected["cases"] if r["id"]=="protection-0")["state"],"protected")
                self.assertEqual(next(r for r in selected["cases"] if r["id"]=="unknown-cohort")["state"],"unknown")
                self.assertEqual(selected["unaffected"],"not_established")
                for bad in ({**trial_request,"digest":"0"*64},{**trial_request,"baseline_receipt":"0"*32},
                    {**trial_request,"scope":{**exact["scope"],"product":"f"*32}},
                    {**trial_request,"change":{**trial_request["change"],"excludes":["unmapped"]}},
                    {**trial_request,"change":{**trial_request["change"],"outcome":"Not an explicit option"}}):
                    self.assertEqual(what_if(owner,bad),{"state":"unavailable"})
                self.assertEqual({p.name:p.read_bytes() for p in workspace.glob("*.sqlite3")},model_bytes)
                # Exact model digest is enough for a pure trial; an absent
                # private journal must not be created by a preview.
                journal.unlink()
                self.assertEqual(what_if(owner,trial_request),trial)
                self.assertFalse(journal.exists())
                journal.write_bytes(model_bytes[journal.name]);journal.chmod(0o600)
                variant=what_if(owner,{**payload,"action":"fork","digest":model["digest"],
                    "change":{"label":"A","outcome":"Can comment without extra seat","excludes":["enterprise"],"expires_at":1800000000}})
                self.assertEqual(variant["state"],"private_variant")
                self.assertEqual(journal.stat().st_mode & 0o777,0o600)
                after={p.name:p.read_bytes() for p in workspace.iterdir()}
                self.assertEqual({name:after[name] for name in before},before)
                self.assertEqual(what_if(owner,{**payload,"action":"model","extra":True}),{"state":"unavailable"})
                self.assertEqual({p.name:p.read_bytes() for p in workspace.iterdir()},after)
            # Only the private simulation journal is new. The backup is refused
            # by the existing exact file inventory, not by an active writer.
            original={p.name:p.read_bytes() for p in workspace.iterdir()}
            target=parent/"refused"
            self.assertEqual(set(original)-set(recovery.ACTIVE+recovery.HISTORICAL)-{".productbrain.writer"},{journal.name})
            parent_entries={p.name for p in parent.iterdir()}
            with self.assertRaisesRegex(ValueError,"Unknown, active, or unsupported workspace contents; nothing exported"):
                recovery.create_backup(workspace,target)
            self.assertEqual({p.name for p in parent.iterdir()},parent_entries)
            self.assertFalse(target.exists())
            self.assertEqual({p.name:p.read_bytes() for p in workspace.iterdir()},original)
            with own_workspace(workspace):
                self.assertEqual(what_if(owner,{**exact,"action":"basis"})["remembered"],mapping)
