"""Sealed fictional PRB-074 replay against the immutable store and reverse index."""

from contextlib import closing
from hashlib import sha256
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

if __package__:
    from .changed_evidence import ChangedEvidence, Citation, Dependencies, Dependency, Scope, SourceRevision
    from .evidence_provenance import PassageKey, Provenance
    from .evidence_store import EvidenceStore
else:
    from changed_evidence import ChangedEvidence, Citation, Dependencies, Dependency, Scope, SourceRevision
    from evidence_provenance import PassageKey, Provenance
    from evidence_store import EvidenceStore

_PRODUCT = "d"*32
_SCOPE = Scope("fixture-workspace",_PRODUCT,"fixture-owner","fixture-epoch")
_OWNER = object()
_PACKET = b"Original accepted handoff bytes.\r\n"
_RECEIPT = b"Fictional receipt, retained exactly.\r\n"
_DECISION = b"Paid editors keep access and guest comments add no seat.\r\n"
_OLD = b"# Guest policy\r\nEarlier invitations keep their existing access.\r\nPaid editors can edit.\r\nGuest comments must not add a paid seat.\r\n"
_NEW = b"# Guest policy\r\nEarlier invitations require a new review.\r\nPaid editors can edit.\nGuest comments must not add a paid seat.\r\n"


def _hash(raw):
    return sha256(raw).hexdigest()


def replay():
    with TemporaryDirectory(prefix="pb-changed-evidence-") as scratch:
        path=Path(scratch)/"fictional-evidence.sqlite"
        with closing(sqlite3.connect(path,isolation_level=None)) as db:
            store=EvidenceStore(db)
            old=store.ingest(_PRODUCT,"Fixture policy.md",_OLD)
            new=store.ingest(_PRODUCT,"Fixture policy.md",_NEW,old)
            relocated=store.ingest(_PRODUCT,"Fixture policy.md",b"A synthetic heading.\r\n"+_OLD,old)
            stamps={old:100,new:200,relocated:300}

            def exact(product, passage):
                return store.passage(product,passage.reference,passage.first,passage.last)["reference"]==passage.reference

            provenance=Provenance(db,exact)
            db.execute("BEGIN IMMEDIATE")
            with db:
                db.execute("""CREATE TABLE fixture_existing_decisions (
                           case_id TEXT PRIMARY KEY,cohort TEXT NOT NULL,version TEXT NOT NULL,
                           policy BLOB NOT NULL,packet BLOB NOT NULL,receipt BLOB NOT NULL)""")
                for case,cohort,line in (
                    ("earlier-invites","existing-guest",2),("paid-editors","paid",3),("guest-billing","new-guest",4),
                ):
                    db.execute("INSERT INTO fixture_existing_decisions VALUES (?,?,'accepted-r7',?,?,?)",
                               (case,cohort,_DECISION,_PACKET,_RECEIPT))
                    cite=PassageKey(old,line,line)
                    provenance.add(_PRODUCT,cite,origin=f"fixture-source-{line}")
                    provenance.link(_PRODUCT,cite,case)
            prior_rows=db.execute("SELECT * FROM fixture_existing_decisions ORDER BY case_id").fetchall()
            revoked=set()
            index_access=[True]

            def resolve(current, credential, scope, reference):
                if (current is not db or not current.in_transaction or credential is not _OWNER
                        or scope!=_SCOPE or reference in revoked or reference not in stamps):
                    return None
                source=store.passage(scope.product,reference)
                return SourceRevision(scope,source["source_id"],source["reference"],store.prior_of(scope.product,reference),
                                      stamps[reference],source["content_sha"],source["raw"])

            def reverse(current, credential, scope, reference):
                if current is not db or not current.in_transaction or credential is not _OWNER or scope!=_SCOPE:
                    return None
                if not index_access[0]:
                    return Dependencies(scope,reference,False,())
                rows=current.execute("""SELECT a.reference,a.first,a.last,b.case_id,b.cohort,b.version,b.packet,b.receipt
                       FROM evidence_assertion_links a JOIN fixture_existing_decisions b ON a.assertion=b.case_id
                       WHERE a.product=? AND a.reference=? ORDER BY b.case_id""",(scope.product,reference))
                edges=tuple(Dependency(scope,Citation(ref,first,last),case,cohort,version,_hash(packet),_hash(receipt))
                            for ref,first,last,case,cohort,version,packet,receipt in rows)
                return Dependencies(scope,reference,True,edges)

            router=ChangedEvidence(db,resolve,reverse,enabled=True)
            result=router.preview(_OWNER,_SCOPE,old,new)
            questions=result.get("proposals",[])
            one=len(questions)==1 and questions[0]["case"]=="earlier-invites"
            quoted=False
            if one:
                question=questions[0]
                passages=question["passages"]
                if len(passages)==1:
                    item=passages[0]
                    def exact_quote(hint):
                        expected=store.passage(_PRODUCT,hint["reference"],hint["first"],hint["last"])["raw"]
                        return expected==hint["text"].encode("utf-8") and _hash(expected)==hint["digest"]
                    quoted=(item["before"]["reference"]==old and item["after"]["reference"]==new
                            and exact_quote(item["before"]) and exact_quote(item["after"])
                            and item["reason"]=="The source wording cited by this case was edited.")
                one=(one and question["options"]==["keep","revise","defer"] and question["default"] is None
                     and question["authority"]=="preview_only" and question["prior_decision_revision"]=="accepted-r7"
                     and question["prior_packet"]==_hash(_PACKET) and question["prior_receipt"]==_hash(_RECEIPT))
            notes=result.get("locator_notes",[])
            unrelated=(len(notes)==1 and notes[0]["case"]=="paid-editors" and notes[0]["status"]=="formatting_only"
                       and notes[0]["automatically_remapped"] is False and "guest-billing" not in str(result))
            stable=router.preview(_OWNER,_SCOPE,old,new)==result
            moved=router.preview(_OWNER,_SCOPE,old,relocated)
            moved_notes=moved.get("locator_notes",[])
            relocation=(not moved.get("proposals") and len(moved_notes)==3 and
                        all(note["status"]=="relocated" and not note["automatically_remapped"] and
                            note["before"]["digest"]==note["after"]["digest"] for note in moved_notes))
            disabled=ChangedEvidence(db,resolve,reverse,enabled=False).preview(_OWNER,_SCOPE,old,new)
            index_access[0]=False
            incomplete=router.preview(_OWNER,_SCOPE,old,new)
            revoked.add(new)
            denied=(router.preview(_OWNER,_SCOPE,old,new)=={"state":"unavailable"}
                    and ChangedEvidence(db,resolve,reverse,enabled=False).preview(_OWNER,_SCOPE,old,new)==
                    {"state":"unavailable"})
            fallback=(disabled["state"]==incomplete["state"]=="revision_list"
                      and disabled["reason"]=="prioritization_disabled"
                      and incomplete["reason"]=="dependency_coverage_incomplete"
                      and disabled["revisions"]==incomplete["revisions"]
                      and [row["recorded_at"] for row in disabled["revisions"]]==[100,200]
                      and all(set(row)=={"reference","recorded_at","digest"} for row in disabled["revisions"]))
            unchanged=(db.execute("SELECT * FROM fixture_existing_decisions ORDER BY case_id").fetchall()==prior_rows
                       and store.passage(_PRODUCT,old)["raw"]==_OLD and store.passage(_PRODUCT,new)["raw"]==_NEW
                       and result.get("intent_changed") is False)
    return {
        "state":"changed_evidence_replay","fixture_only":True,"one_material_question":one,
        "exact_old_and_new":quoted,"format_only_and_unrelated_unchanged":unrelated,
        "relocation_not_remapped":relocation,"repeat_stable":stable,"revoked_fail_closed":denied,
        "dated_fallback":fallback,"decision_packet_receipt_unchanged":unchanged,
    }
