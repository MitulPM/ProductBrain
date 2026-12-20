"""Read-only routing from exact source edits to scoped dependent cases. No intent writer."""

from dataclasses import asdict, dataclass
from difflib import SequenceMatcher
from hashlib import sha256
import json
import re
import sqlite3

_KEY = re.compile(r"[A-Za-z0-9:_-]{1,96}\Z")
_REF = re.compile(r"[A-Za-z0-9:_-]{1,128}#text\Z")
_DIGEST = re.compile(r"[a-f0-9]{64}\Z")
_EOL = re.compile(rb"\r\n|\r|\n")
_MAX_SOURCE_BYTES = 512 * 1024
_MAX_DIFF_BYTES = 64 * 1024
_MAX_PASSAGE_BYTES = 4 * 1024
_MAX_RESULT_BYTES = 128 * 1024
_MAX_LINES = 256
_MAX_LINKS = 96


def _match(pattern, value):
    return isinstance(value,str) and pattern.fullmatch(value) is not None


def _index(value):
    return type(value) is int and 1<=value<=_MAX_LINES


def _wire(value):
    return json.dumps(value,ensure_ascii=True,sort_keys=True,separators=(",",":")).encode("ascii")


def _hash(raw):
    return sha256(raw).hexdigest()


@dataclass(frozen=True)
class Scope:
    workspace: str
    product: str
    audience: str
    authority_epoch: str

    def __post_init__(self):
        if not all(_match(_KEY,value) for value in (self.workspace,self.product,self.audience,self.authority_epoch)):
            raise ValueError("An exact authorized revision scope is required.")


def _lines(raw):
    """Only CR, LF and CRLF split lines; other Unicode separators remain literal."""
    lines, start = [],0
    for match in _EOL.finditer(raw):
        lines.append(raw[start:match.end()])
        start=match.end()
    if start<len(raw):
        lines.append(raw[start:])
    return tuple(lines)


@dataclass(frozen=True, repr=False)
class SourceRevision:
    scope: Scope
    source: str
    reference: str
    prior: str | None
    recorded_at: int
    digest: str
    raw: bytes

    def __post_init__(self):
        if (not isinstance(self.scope,Scope) or not _match(_KEY,self.source) or not _match(_REF,self.reference)
                or (self.prior is not None and (not _match(_REF,self.prior) or self.prior==self.reference))
                or type(self.recorded_at) is not int or not 0<=self.recorded_at<2**53
                or type(self.raw) is not bytes or not 1<=len(self.raw)<=_MAX_SOURCE_BYTES or b"\x00" in self.raw
                or not _match(_DIGEST,self.digest) or _hash(self.raw)!=self.digest):
            raise ValueError("Exact digest-matching source bytes are required.")
        self.raw.decode("utf-8","strict")


@dataclass(frozen=True)
class Citation:
    reference: str
    first: int
    last: int

    def __post_init__(self):
        if not _match(_REF,self.reference) or not _index(self.first) or not _index(self.last) or self.first>self.last:
            raise ValueError("An exact bounded citation is required.")


@dataclass(frozen=True)
class Dependency:
    """A trusted reverse-index edge, not a markup link or a guessed relation."""

    scope: Scope
    citation: Citation
    case: str
    cohort: str
    decision_revision: str
    previous_packet: str
    previous_receipt: str

    def __post_init__(self):
        if (not isinstance(self.scope,Scope) or not isinstance(self.citation,Citation)
                or not all(_match(_KEY,value) for value in (self.case,self.cohort,self.decision_revision))
                or not all(_match(_DIGEST,value) for value in (self.previous_packet,self.previous_receipt))):
            raise ValueError("A bound, exact dependent case is required.")


@dataclass(frozen=True, repr=False)
class Dependencies:
    scope: Scope
    reference: str
    complete: bool
    edges: tuple[Dependency, ...]

    def __post_init__(self):
        if (not isinstance(self.scope,Scope) or not _match(_REF,self.reference) or type(self.complete) is not bool
                or not isinstance(self.edges,tuple) or len(self.edges)>_MAX_LINKS
                or not all(isinstance(edge,Dependency) and edge.scope==self.scope and
                           edge.citation.reference==self.reference for edge in self.edges)):
            raise ValueError("An exact scoped reverse-index snapshot is required.")


def _position(sequence, needle):
    width=len(needle)
    return [index for index in range(len(sequence)-width+1) if sequence[index:index+width]==needle]


def _passage(ref, raw_lines, lo, hi):
    if not 0<=lo<hi<=len(raw_lines):
        return None
    exact=b"".join(raw_lines[lo:hi])
    if len(exact)>_MAX_PASSAGE_BYTES:
        return None
    return {"reference":ref,"first":lo+1,"last":hi,"digest":_hash(exact),"text":exact.decode("utf-8")}


def _classify(old, new, old_raw, new_raw, old_lines, new_lines, diff, citation):
    lo,hi=citation.first-1,citation.last
    previous=_passage(old.reference,old_raw,lo,hi)
    if previous is None:
        return None

    # A matched display location is only suggested, never written into the old citation.
    needle=old_lines[lo:hi]
    impacts = [op for op in diff if op[0]!="equal" and (
        (op[1]<hi and op[2]>lo) or (op[1]==op[2] and lo<op[1]<hi)
    )]
    equal = next((op for op in diff if op[0]=="equal" and op[1]<=lo and hi<=op[2]),None)
    original_positions,new_positions=_position(old_lines,needle),_position(new_lines,needle)
    ambiguous = len(original_positions)>1 or len(new_positions)>1
    if equal is not None and not impacts:
        offset=equal[3]-equal[1]
        if offset and ambiguous:
            return {"status":"mapping_unresolved","reason":"Repeated wording prevents safe locator matching.",
                    "before":previous,"after":None}
        current=_passage(new.reference,new_raw,lo+offset,hi+offset)
        if current is None:
            return {"status":"mapping_unresolved","reason":"Exact changed passage exceeds review scope.",
                    "before":previous,"after":None}
        status=("relocated" if offset else "formatting_only" if previous["digest"]!=current["digest"] else "unchanged")
        return {"status":status,"reason":None,"before":previous,"after":current}
    if len(original_positions)==len(new_positions)==1 and original_positions[0]==lo:
        next_start=new_positions[0]
        current=_passage(new.reference,new_raw,next_start,next_start+len(needle))
        if current is None:
            return {"status":"mapping_unresolved","reason":"Exact changed passage exceeds review scope.",
                    "before":previous,"after":None}
        return {"status":"relocated","reason":"Exact wording exists at a different location.",
                "before":previous,"after":current}
    if not impacts:
        # Never infer impact merely because a nearby range moved or changed.
        return {"status":"unchanged","reason":None,"before":previous,"after":None}
    if ambiguous:
        return {"status":"mapping_unresolved","reason":"Repeated wording prevents safe locator matching.",
                "before":previous,"after":None}

    coordinates=[]
    for tag,a,b,c,d in diff:
        if tag=="equal":
            start,end=max(lo,a),min(hi,b)
            if start<end:
                coordinates.extend((c+start-a,c+end-a))
        elif (a<hi and b>lo) or (a==b and lo<a<hi):
            if a<lo or b>hi:
                return {"status":"mapping_unresolved","reason":"One edit overlaps neighboring uncited lines.",
                        "before":previous,"after":None}
            coordinates.extend((c,d))
    current=None if not coordinates else _passage(new.reference,new_raw,min(coordinates),max(coordinates))
    if coordinates and min(coordinates)<max(coordinates) and current is None:
        return {"status":"mapping_unresolved","reason":"Exact changed passage exceeds review scope.",
                "before":previous,"after":None}
    return {"status":"candidate_material","reason":"The source wording cited by this case was edited."
            if current is not None else "The source wording cited by this case was removed.",
            "before":previous,"after":current}


class ChangedEvidence:
    """Read both immutable revisions and the exact reverse index in one authorized snapshot.

    resolve(db, credential, scope, ref) returns only a currently authorized exact
    SourceRevision or None. dependencies(db, credential, scope, old_ref) returns
    a scoped Dependencies snapshot, already excluding denied cases. Incomplete
    visibility must be marked incomplete. There is deliberately no apply method.
    """

    def __init__(self, db, resolve, dependencies, *, enabled=False):
        if not callable(resolve) or not callable(dependencies) or type(enabled) is not bool:
            raise ValueError("An explicit local read boundary is required.")
        self.db,self._resolve,self._dependencies,self.enabled=db,resolve,dependencies,enabled

    @staticmethod
    def _history(old,new,reason):
        return {"state":"revision_list","reason":reason,
                "revisions":[{"reference":item.reference,"recorded_at":item.recorded_at,"digest":item.digest}
                             for item in (old,new)]}

    def preview(self, credential, scope, old_ref, new_ref):
        unavailable={"state":"unavailable"}
        if (not isinstance(scope,Scope) or not all(_match(_REF,ref) for ref in (old_ref,new_ref))
                or old_ref==new_ref):
            return unavailable
        try:
            with self.db:
                self.db.execute("BEGIN")
                old=self._resolve(self.db,credential,scope,old_ref)
                new=self._resolve(self.db,credential,scope,new_ref)
                if (not isinstance(old,SourceRevision) or not isinstance(new,SourceRevision)
                        or old.scope!=scope or new.scope!=scope or old.reference!=old_ref or new.reference!=new_ref
                        or old.source!=new.source or new.prior!=old.reference or new.recorded_at<old.recorded_at):
                    return unavailable
                if not self.enabled:
                    return self._history(old,new,"prioritization_disabled")
                edges=self._dependencies(self.db,credential,scope,old_ref)
                if (not isinstance(edges,Dependencies) or not edges.complete
                        or edges.scope!=scope or edges.reference!=old_ref):
                    return self._history(old,new,"dependency_coverage_incomplete")
                return self._route(old,new,edges)
        except (LookupError,ValueError,TypeError,OSError,sqlite3.Error):
            return unavailable

    def _route(self,old,new,snapshot):
        if max(len(old.raw),len(new.raw))>_MAX_DIFF_BYTES:
            return self._history(old,new,"revision_too_large_for_passage_routing")
        old_raw,new_raw=_lines(old.raw),_lines(new.raw)
        if max(len(old_raw),len(new_raw))>_MAX_LINES:
            return self._history(old,new,"revision_too_large_for_passage_routing")
        # Normalize only encoding of line endings, not indentation, spaces, punctuation or case.
        old_lines=tuple(line.rstrip(b"\r\n") for line in old_raw)
        new_lines=tuple(line.rstrip(b"\r\n") for line in new_raw)
        diff=tuple(SequenceMatcher(None,old_lines,new_lines,autojunk=False).get_opcodes())
        cases, locator_notes, classifications, lineage = {},[],{},{}
        for edge in sorted(set(snapshot.edges),key=lambda item:(item.case,item.cohort,item.decision_revision,
                           item.previous_packet,item.previous_receipt,item.citation.first,item.citation.last)):
            prior = (edge.decision_revision,edge.previous_packet,edge.previous_receipt)
            if lineage.setdefault((edge.case,edge.cohort),prior)!=prior:
                return self._history(old,new,"dependency_lineage_ambiguous")
            citation=edge.citation
            if citation not in classifications:
                classifications[citation]=_classify(old,new,old_raw,new_raw,old_lines,new_lines,diff,citation)
            match=classifications[citation]
            if match is None:
                return self._history(old,new,"dependency_locator_unavailable")
            if match["status"] in ("relocated","formatting_only"):
                locator_notes.append({"case":edge.case,"cohort":edge.cohort,**match,"automatically_remapped":False})
            if match["status"] in ("candidate_material","mapping_unresolved"):
                key=(edge.case,edge.cohort,edge.decision_revision,edge.previous_packet,edge.previous_receipt)
                cases.setdefault(key,[]).append(match)
        proposals = []
        for (case,cohort,decision,packet,receipt),passages in cases.items():
            identity = _hash(_wire((asdict(old.scope),old.reference,new.reference,old.digest,new.digest,
                                    case,cohort,decision,packet,receipt,
                                    [(item["before"]["first"],item["before"]["last"],item["before"]["digest"])
                                     for item in passages])))
            proposals.append({"id":identity,"case":case,"cohort":cohort,"prior_decision_revision":decision,
                              "prior_packet":packet,"prior_receipt":receipt,"passages":passages,
                              "options":["keep","revise","defer"],"default":None,"authority":"preview_only"})
        result={"state":"routed","revisions":self._history(old,new,None)["revisions"],"proposals":proposals,
                "locator_notes":locator_notes,"intent_changed":False}
        return result if len(_wire(result))<=_MAX_RESULT_BYTES else self._history(old,new,"passage_preview_budget_exceeded")
