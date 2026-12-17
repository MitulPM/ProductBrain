"""Read-only comparison of one explicitly scoped source snapshot."""

import json
from collections import Counter
from datetime import date, datetime
from difflib import SequenceMatcher
from pathlib import PurePosixPath

from . import entity_lookup, evidence, identity_resolution, review_storage

MAX_BYTES = 256_000
MAX_LINES = 10_000
MAX_PAIRS = 2_000_000
MAX_CHANGES = 100
MAX_PASSAGES = 64
MAX_LINKS = 128


def relative_path(value):
    if value is None:
        return None
    if (not isinstance(value, str) or not value or len(value) > 300
            or any(ord(char) < 32 for char in value) or "\\" in value or ":" in value
            or PurePosixPath(value).is_absolute()
            or any(part in ("", ".", "..") for part in value.split("/"))):
        raise ValueError("Use an authorized relative path without traversal")
    return value


def ranges(before, after):
    """Use exact evidence line splitting, with original terminators for matching."""
    old, new = before.splitlines(keepends=True), after.splitlines(keepends=True)
    if max(len(old), len(new)) > MAX_LINES:
        return [], [], ["line_limit"]
    first = 0
    while first < min(len(old), len(new)) and old[first] == new[first]:
        first += 1
    tail = 0
    while tail < min(len(old), len(new)) - first and old[-tail-1] == new[-tail-1]:
        tail += 1
    end_old, end_new = len(old)-tail, len(new)-tail
    if (end_old-first)*(end_new-first) > MAX_PAIRS:
        return [], [], ["diff_work_limit"]
    counts_old, counts_new = Counter(old), Counter(new)
    codes = [(tag, i+first, j+first, k+first, m+first) for tag,i,j,k,m in
             SequenceMatcher(None, old[first:end_old], new[first:end_new], autojunk=False).get_opcodes()]
    if first:
        codes.insert(0, ("equal", 0, first, 0, first))
    if tail:
        codes.append(("equal", end_old, len(old), end_new, len(new)))
    removed_blocks = {tuple(old[i:j]) for tag, i, j, _, _ in codes if tag == "delete"}
    added_blocks = {tuple(new[k:m]) for tag, _, _, k, m in codes if tag == "insert"}
    exact_moves = removed_blocks & added_blocks
    changes = []
    for tag, i, j, k, m in codes:
        if tag == "equal":
            continue
        correspondence = "deterministic_line_diff"
        if any(line.strip() and (counts_old[line] > 1 or counts_new[line] > 1)
               for line in old[i:j] + new[k:m]):
            correspondence = "uncertain_repeated"
        elif (tag == "delete" and tuple(old[i:j]) in exact_moves
              or tag == "insert" and tuple(new[k:m]) in exact_moves):
            correspondence = "exact_moved_text"
        elif (any(line.strip() and line in counts_new for line in old[i:j])
              or any(line.strip() and line in counts_old for line in new[k:m])):
            correspondence = "possible_move"
        if len(changes) == MAX_CHANGES:
            return changes, codes, ["change_output_limit"]
        changes.append({"kind":{"delete":"removed","insert":"added","replace":"modified"}[tag],
                        "before":_range(i,j), "after":_range(k,m),
                        "before_excerpt": "".join(old[i:j])[:800], "after_excerpt": "".join(new[k:m])[:800],
                        "excerpt_truncated":sum(map(len,old[i:j]))>800 or sum(map(len,new[k:m]))>800,
                        "correspondence":correspondence})
    return changes, codes, []


def _range(start,end):
    return {"start_line":start+1,"end_line":end} if start<end else None


def _passage_status(start, end, codes, before, counts_old, counts_new):
    if start is None or end is None or not 1 <= start <= end <= len(before):
        return "uncertain"
    begin = start - 1
    matching = [(tag, i, j) for tag, i, j, _, _ in codes
                if (i < end and j > begin) or (i == j and begin < i < end)]
    if not matching:
        return "uncertain"
    if len(matching) == 1 and matching[0][0] == "equal":
        return ("unchanged" if all(counts_old[line] == counts_new[line] == 1
                                   for line in before[begin:end]) else "uncertain")
    for tag, i, j in matching:
        if tag != "equal" and any(counts_old[line] > 1 or counts_new[line]
                                  for line in before[max(begin, i):min(end, j)]):
            return "uncertain"
    return "removed" if all(tag == "delete" for tag, _, _ in matching) else "affected"


def plan(path, request):
    allowed = {"product","source_id","version_id","content","sha256","path","recorded_cutoff",
               "expected","terms"}
    if not isinstance(request,dict) or request.keys()-allowed or not {"product", "content"} <= request.keys():
        raise ValueError("Supply a scoped source planning request")
    product, source_id, version = request["product"],request.get("source_id"),request.get("version_id")
    proposed_path = relative_path(request.get("path"))
    if version is None and (source_id is not None or not proposed_path):
        raise ValueError("Use an exact baseline or an unassociated path for a new source")
    if version is not None:
        entity_lookup._key(version)
        entity_lookup._key(source_id)
    incoming = request.get("content")
    if incoming is not None and not isinstance(incoming,str):
        raise ValueError("Supply a UTF-8 snapshot")
    raw = incoming.encode("utf-8") if incoming is not None else None
    if raw is not None and len(raw)>MAX_BYTES:
        raise ValueError("Snapshot exceeds 256,000 UTF-8 bytes")
    digest = evidence.fingerprint(raw) if raw is not None else None
    if "sha256" in request and (raw is None or request["sha256"] != digest):
        raise ValueError("Incoming fingerprint does not match the snapshot")
    terms = request.get("terms",[])
    if not isinstance(terms,list) or len(terms)>3 or any(not isinstance(t,str) for t in terms):
        raise ValueError("Supply at most three explicit candidate terms")
    cutoff_value = request.get("recorded_cutoff")
    if cutoff_value is not None:
        if not isinstance(cutoff_value,str):
            raise ValueError("Recorded cutoff must be an ISO date or instant")
        cutoff_value = date.fromisoformat(cutoff_value) if len(cutoff_value)==10 else datetime.fromisoformat(cutoff_value)
    cutoff = identity_resolution._cutoff(cutoff_value)
    with entity_lookup.snapshot(path,product) as reader:
        workspace,incarnation,generation = review_storage.authority(reader._db)
        context = dict(workspace=workspace,incarnation=incarnation,generation=generation,product=product)
        if "expected" in request and request["expected"]!=context:
            raise ValueError("Planning context is stale; compare again")
        original = ""
        previous_path = previous_sha = recorded = None
        legacy = False
        if version:
            row = reader._db.execute("""SELECT source_id,CASE WHEN length(content)<=? THEN content END,
                      content_sha256,metadata,legacy_version_id,recorded_at
               FROM knowledge_source_versions WHERE product_id=? AND version_id=?""",(MAX_BYTES,product,version)).fetchone()
            if not row or row[0]!=source_id or identity_resolution._cutoff(datetime.fromisoformat(row[5]))>cutoff:
                raise ValueError("No eligible immutable baseline for this source and product")
            _, content, previous_sha, metadata, legacy_id, recorded = row
            previous_path = json.loads(metadata).get("relative_path")
            legacy = legacy_id is not None
            if legacy:
                content = reader._db.execute("""
                    SELECT CASE WHEN length(CAST(body AS BLOB))<=? THEN CAST(body AS BLOB) END
                    FROM (SELECT coalesce(json_extract(payload,'$.provenance.snapshot'),
                                          json_extract(payload,'$.text')) AS body
                          FROM versions WHERE version_id=?)
                """, (MAX_BYTES, legacy_id)).fetchone()[0]
            if content is None:
                raise ValueError("Baseline exceeds the interactive comparison byte limit")
            if previous_sha is not None and evidence.fingerprint(content)!=previous_sha:
                raise ValueError("Baseline fingerprint mismatch")
            previous_sha=evidence.fingerprint(content)
            original=content.decode("utf-8")
        status = ("missing" if raw is None else "new" if not version else
                  "unchanged" if previous_sha==digest else "revised")
        if raw is None and not version:
            raise ValueError("Missing-source planning requires an exact known baseline")
        changes, codes, limits = ([],[],[]) if status in ("unchanged","missing") else ranges(original,incoming)
        if any(change["correspondence"] in {"uncertain_repeated", "possible_move"} for change in changes):
            limits.append("uncertain_correspondence")
        references = []
        if version and status!="unchanged":
            references = _impact(reader,version,original,incoming,codes,cutoff,legacy,limits,historical=cutoff_value is not None)
        candidates=[]
        if status not in ("unchanged","missing"):
            for term in terms:
                result=identity_resolution.resolve(reader,label=term,recorded_cutoff=cutoff_value,limit=5)
                candidates.append({"term":term,"status":result.status,"limits":result.limits,"candidates":[
                    {"identity_id":c.identity_id,"label":c.label,"match_basis":c.match_basis}
                    for c in result.candidates]})
        return {"planner_version":"source-plan/1","status":status,"context":context,
                "planning_only":True,"scope":"direct_evidence_only","limits":sorted(set(limits)),
                "complete":not limits,"changes":changes,
                "summary":{"added_lines":sum(m-k for tag,i,j,k,m in codes if tag=="insert"),
                           "removed_lines":sum(j-i for tag,i,j,k,m in codes if tag=="delete"),
                           "modified_ranges":sum(tag=="replace" for tag,*_ in codes),
                           "baseline_lines":len(original.splitlines()),
                           "incoming_lines":len(incoming.splitlines()) if incoming is not None else None},"references":references,"identity_candidates":candidates,
                "baseline":{"source_id":source_id,"version_id":version,"sha256":previous_sha,
                            "path":previous_path,"recorded_at":recorded},
                "incoming":{"sha256":digest,"path":proposed_path,"bytes":len(raw) if raw is not None else None},
                "path_status":("changed_label" if version and proposed_path and previous_path and
                               proposed_path!=previous_path else "no_established_path_change"),
                "suggested_actions": {
                    "missing":["Investigate source availability; retain historical evidence."],
                    "unchanged":[], "new":["Review new material before proposing knowledge."],
                    "revised":["Review changed or uncertain support; retain original citations.",
                               "Investigate new material through a separate reviewed proposal."]
                }[status]}


def _impact(reader,version,original,incoming,codes,cutoff,legacy,limits,*,historical):
    db=reader._db
    passages=db.execute("""SELECT evidence_id,span_id,start_line,end_line,quote FROM knowledge_passages
        INDEXED BY knowledge_passages_version WHERE product_id=? AND version_id=? LIMIT ?""",
        (reader.product_id,version,MAX_PASSAGES+1)).fetchall()
    if len(passages)>MAX_PASSAGES:
        limits.append("passage_limit")
    old=original.splitlines(keepends=True)
    new=incoming.splitlines(keepends=True) if incoming is not None else []
    counts_old, counts_new = Counter(old), Counter(new)
    logical_lines = original.splitlines()
    budget=MAX_LINKS
    result=[]
    for key,span,start,end,quote in sorted(passages[:MAX_PASSAGES]):
        if incoming is None or not codes:
            classification="uncertain"
        elif legacy and start is None:
            classification="affected"
        elif not (type(start) is int and type(end) is int and 1 <= start <= end <= len(logical_lines)
                  and (legacy or "\n".join(logical_lines[start-1:end]) == quote)):
            classification="uncertain"
        else:
            classification=_passage_status(start,end,codes,old,counts_old,counts_new)
        links=db.execute("""WITH hits AS MATERIALIZED (
            SELECT product_id,category,identity_id,revision_id FROM knowledge_revision_evidence
            INDEXED BY knowledge_revision_by_evidence WHERE product_id=? AND evidence_id=? LIMIT ?
        ) SELECT r.category,r.identity_id,r.revision_id,r.subject_id,r.object_id,r.recorded_at,json_extract(r.metadata,'$.name')
          FROM hits AS h CROSS JOIN knowledge_revisions AS r WHERE r.product_id=h.product_id
          AND r.category=h.category AND r.identity_id=h.identity_id AND r.revision_id=h.revision_id""",
            (reader.product_id,key,budget+1)).fetchall()
        if len(links)>budget:
            limits.append("association_limit")
        visible=links[:budget]
        budget-=len(visible)
        knowledge = [dict(category=category,identity_id=identity,revision_id=revision,
                          entity_id=identity if category=="entity" else subject,object_id=object_id,
                          label=label)
                     for category,identity,revision,subject,object_id,recorded,label in visible
                     if identity_resolution._cutoff(datetime.fromisoformat(recorded))<=cutoff]
        # Passages have no independent recorded timestamp. An eligible recorded
        # knowledge revision proves the reference was available in an earlier view.
        if historical and not knowledge:
            continue
        result.append({"evidence_id":key,"span_id":span,"range":_range(start-1,end) if start is not None else None,
                       "classification":classification,"knowledge":knowledge})
    if any(row["classification"]=="uncertain" for row in result):
        limits.append("uncertain_correspondence")
    return result
