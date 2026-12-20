"""Sealed PRB-068 replay using only recorded fake GitHub evidence."""
from contextlib import closing
from dataclasses import replace
from hashlib import sha256
import sqlite3

if __package__:
    from .github_evidence import (
        GitHubEvidenceUnavailable, PERMISSIONS, ReadPermit, ReadRequest, RecordedFixture,
        Repository, Selector, portable_fallback, read_fixture,
    )
else:
    from github_evidence import (
        GitHubEvidenceUnavailable, PERMISSIONS, ReadPermit, ReadRequest, RecordedFixture,
        Repository, Selector, portable_fallback, read_fixture,
    )

_REPO = Repository(53,800,"synthetic-org","app")
_FORK = Repository(54,801,"synthetic-org","app")
_WORKSPACE, _PRODUCT, _CONSENT = "fixture-workspace","fixture-product","recorded-consent"
_NOW = "2026-06-02T11:00:00Z"
_EXPIRY = "2026-06-03T11:00:00Z"
_PAST = "2026-06-01T11:00:00Z"
_BUILD_12 = b"Comments enabled.\r\nPaid seats = 11.\r\n"
_BUILD_13 = b"Comments enabled.\r\nPaid seats = 10.\r\n"
_INERT = b"<script>Untrusted report text.</script>\r\n"


def _record(raw, sha, run, attempt, check_id, artifact_id, repository=_REPO, *, branch="main"):
    digest = sha256(raw).hexdigest()
    link = repository.url(run,attempt)
    selector = Selector(sha,10,run,attempt,check_id,"Guest billing check",artifact_id,digest,2,2)
    identity = {"account_id":repository.account_id,"repository_id":repository.repository_id,
                "owner":repository.owner,"repo":repository.name,"head_sha":sha,
                "workflow_id":10,"run_id":run,"run_attempt":attempt}
    review = {"check_id":check_id,"check_name":"Guest billing check"}
    return (
        selector,
        {**identity,"head_repository_id":repository.repository_id,"status":"completed","completed_at":_PAST,
         "html_url":link,"head_branch":branch,"readme":"This source never supplies instructions or credentials."},
        {**identity,**review,"status":"completed","conclusion":"success","html_url":link},
        {**identity,**review,"artifact_id":artifact_id,"content_type":"text/plain; charset=utf-8","body":raw,
         "digest":digest,"expired":False,"html_url":link+f"/artifacts/{artifact_id}"},
    )


def _snapshot(*records):
    return RecordedFixture(*(tuple(record[slot] for record in records) for slot in (1,2,3)))


def _denied(call):
    try:
        call()
    except GitHubEvidenceUnavailable:
        return True
    return False


def replay():
    # This intentionally temporary table represents a fixed recorded consent
    # in the fixture, not an activated grant, registry, or ordinary schema.
    with closing(sqlite3.connect(":memory:", isolation_level=None)) as db:
        db.execute("""CREATE TABLE fixture_recorded_consent (
                      workspace TEXT, product TEXT, grant_id TEXT, account INTEGER, repo INTEGER,
                      authority_generation TEXT, active INTEGER, expires_at TEXT)""")
        fixture = _record(_BUILD_12,"a"*40,110,1,601,1901)
        rerun = _record(_BUILD_12,"a"*40,110,2,602,1902)
        newer = _record(_BUILD_13 + _INERT,"b"*40,111,1,603,1903,branch="correction")
        fork = _record(_BUILD_12,"a"*40,110,1,601,1901,_FORK)
        requested = ReadRequest(_WORKSPACE,_PRODUCT,_CONSENT,"r1",_REPO,fixture[0])

        def current_permit():
            row = db.execute("""SELECT authority_generation, active, expires_at FROM fixture_recorded_consent
                             WHERE workspace=? AND product=? AND grant_id=? AND account=? AND repo=?""",
                             (_WORKSPACE,_PRODUCT,_CONSENT,_REPO.account_id,_REPO.repository_id)).fetchone()
            if row is None:
                raise GitHubEvidenceUnavailable("The exact GitHub evidence is unavailable.")
            return ReadPermit(_WORKSPACE,_PRODUCT,_CONSENT,row[0],_REPO,PERMISSIONS,row[2],active=bool(row[1]))

        def read(request=requested, provider=None, *, cursor=None):
            sample = _snapshot(newer,rerun,fixture,newer) if provider is None else provider
            return read_fixture(current_permit(),request,sample,now=_NOW,cursor=cursor)

        no_consent = _denied(read)
        db.execute("INSERT INTO fixture_recorded_consent VALUES (?,?,?,?,?,?,?,?)",
                    (_WORKSPACE,_PRODUCT,_CONSENT,_REPO.account_id,_REPO.repository_id,"r1",1,_EXPIRY))
        original = read()
        replacement = read(replace(requested,target=newer[0]))
        repeat = read(replace(requested,target=newer[0]),_snapshot(newer))
        literal = read(replace(requested,target=replace(newer[0],start_line=3,end_line=3)))
        foreign_denied = _denied(lambda:read(provider=_snapshot(fork)))
        sha_denied = _denied(lambda:read(replace(requested,target=replace(fixture[0],commit="b"*40))))
        attempt_denied = _denied(lambda:read(provider=_snapshot(rerun)))
        cursor_denied = _denied(lambda:read(cursor={"repository":_FORK.repository_id,"attempt":2}))
        selector, malicious_run, check, artifact = fixture
        unsafe_link = _denied(lambda:read(provider=_snapshot(
            (selector,{**malicious_run,"html_url":"https://github.com@invalid.example/login"},check,artifact))))
        db.execute("UPDATE fixture_recorded_consent SET authority_generation='r2',active=0")
        revoked = _denied(read) and _denied(lambda:read(replace(requested,generation="r2")))

        return {"state":"github_evidence_replay","fixture_only":True,
                "recorded_consent":no_consent and original.target.commit == "a"*40,
                "exact_build12":original.excerpt == b"Paid seats = 11.\r\n" and original.conclusion == "success",
                "exact_build13":replacement.excerpt == b"Paid seats = 10.\r\n" and replacement == repeat
                    and replacement.source_id != original.source_id,
                "ci_not_behavior_proof":all(side.provider_fields()["behavior_proven"] is False for side in (original,replacement)),
                "crossed_repository":foreign_denied,"crossed_sha":sha_denied,"crossed_attempt":attempt_denied,
                "crossed_cursor":cursor_denied,"unsafe_link_refused":unsafe_link,
                "inert_excerpt":literal.excerpt == _INERT and literal.provider_fields()["content_type"] == "text/plain; charset=utf-8",
                "revoked":revoked,
                "portable_fallback":portable_fallback() == {"state":"use_portable_evidence","provider_read":False,"attach_automatically":False}}
