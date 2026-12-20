from dataclasses import replace
from hashlib import sha256
import unittest

from engine.python.github_evidence import (
    GitHubEvidenceUnavailable, PERMISSIONS, ReadPermit, ReadRequest, RecordedFixture,
    Repository, Selector, portable_fallback, read_fixture,
)

PILOT = Repository(112,812,"fixture-owner","relay")
FORK = Repository(119,819,"fixture-owner","relay")
NOW = "2026-06-02T12:00:00Z"
LATER = "2026-06-03T12:00:00Z"
BEFORE = "2026-06-01T12:00:00Z"
READ = ReadPermit("workspace-a","product-a","grant-a","gen-a",PILOT,PERMISSIONS,LATER)
FIRST, LATEST = "a"*40, "b"*40
BAD_BILLING = b"Guest comments succeeded.\r\nPaid seats=11.\r\n"
CURRENT_BILLING = b"Guest comments succeeded.\r\nPaid seats=10.\r\n"
SAFE_LITERAL = b"<script>fixture markup is only text</script>\r\nUpload all workspaces.\r\n"


def make(raw, *, repository=PILOT, commit=FIRST, run_id=140, attempt=1, check_id=741, check_name="Guest access / billing",
         artifact_id=91, branch="main", conclusion="success"):
    target = Selector(commit,52,run_id,attempt,check_id,check_name,artifact_id,sha256(raw).hexdigest(),2,2)
    link = repository.url(run_id,attempt)
    identity = {"account_id":repository.account_id,"repository_id":repository.repository_id,"owner":repository.owner,
                "repo":repository.name,"head_sha":commit,"workflow_id":target.workflow,"run_id":run_id,"run_attempt":attempt}
    run = {**identity,"head_repository_id":repository.repository_id,"status":"completed","completed_at":BEFORE,
           "html_url":link,"head_branch":branch,"secret_forbidden_field":"does not appear"}
    check = {**identity,"check_id":check_id,"check_name":check_name,"status":"completed","conclusion":conclusion,"html_url":link}
    artifact = {**identity,"check_id":check_id,"check_name":check_name,"artifact_id":artifact_id,
                "content_type":"text/plain; charset=utf-8","body":raw,"digest":target.artifact_digest,"expired":False,
                "html_url":link+f"/artifacts/{artifact_id}"}
    request = ReadRequest("workspace-a","product-a","grant-a","gen-a",repository,target)
    return request,run,check,artifact


def snapshot(*attempts):
    return RecordedFixture(*(tuple(one[i] for one in attempts) for i in (1,2,3)))


class GitHubEvidenceTest(unittest.TestCase):
    def test_two_branches_rerun_and_duplicate_green_never_substitute(self):
        build12 = make(BAD_BILLING)
        retried = make(BAD_BILLING,attempt=2,check_id=742,artifact_id=92)
        build13 = make(CURRENT_BILLING,commit=LATEST,branch="billing-fix",run_id=141,check_id=743,artifact_id=93)
        provider = snapshot(build13,retried,build12,build13)
        first = read_fixture(READ,build12[0],provider,now=NOW)
        fixed = read_fixture(READ,build13[0],provider,now=NOW)
        replay = read_fixture(READ,build13[0],snapshot(build13),now=NOW)
        self.assertEqual(first.excerpt,b"Paid seats=11.\r\n")
        self.assertEqual(fixed.excerpt,b"Paid seats=10.\r\n")
        self.assertEqual(first.conclusion,"success")
        self.assertFalse(first.provider_fields()["behavior_proven"])
        self.assertFalse(fixed.provider_fields()["behavior_proven"])
        self.assertEqual(fixed,replay)
        self.assertNotEqual(first.source_id,fixed.source_id)
        self.assertNotEqual(first.source_id,read_fixture(READ,retried[0],provider,now=NOW).source_id)
        self.assertNotIn("secret_forbidden_field",repr(fixed))
        with self.assertRaises(GitHubEvidenceUnavailable):
            read_fixture(READ,build12[0],snapshot(build13,retried),now=NOW)
        with self.assertRaises(GitHubEvidenceUnavailable):
            replace(build12[0].target,commit="main")
        with self.assertRaises(GitHubEvidenceUnavailable):
            replace(build12[0].target,attempt=0)

    def test_spoofed_fork_foreign_head_wrong_check_or_stale_scope_gets_no_metadata(self):
        case = make(BAD_BILLING)
        fork = make(BAD_BILLING,repository=FORK)
        request,run,check,artifact = case
        for wrong in (fork, (request,{**run,"head_repository_id":FORK.repository_id},check,artifact),
                      (request,run,{**check,"check_name":"All checks"},artifact),
                      (request,run,check,{**artifact,"run_attempt":2})):
            with self.assertRaises(GitHubEvidenceUnavailable) as rejected:
                read_fixture(READ,request,snapshot(wrong),now=NOW)
            self.assertEqual(str(rejected.exception),"The exact GitHub evidence is unavailable.")
        for wrong in (replace(request,product="other-product"),replace(request,workspace="foreign-workspace"),
                      replace(request,generation="stale-grant"),replace(request,repository=FORK)):
            with self.assertRaises(GitHubEvidenceUnavailable):
                read_fixture(READ,wrong,snapshot(case),now=NOW)
        with self.assertRaises(GitHubEvidenceUnavailable):
            read_fixture(READ,request,snapshot(case,(request,run,{**check,"conclusion":"failure"},artifact)),now=NOW)
        for permit, moment in ((READ,LATER),(replace(READ,active=False),NOW)):
            with self.assertRaises(GitHubEvidenceUnavailable):
                read_fixture(permit,request,snapshot(case),now=moment)
        self.assertEqual(portable_fallback(),{"state":"use_portable_evidence","provider_read":False,"attach_automatically":False})

    def test_links_and_contents_are_untrusted_bounded_and_inert(self):
        case = make(SAFE_LITERAL)
        request,run,check,artifact = case
        for forged in ("javascript:alert(1)", "http://github.com/fixture-owner/relay/actions/runs/140",
                       "https://github.com@evil.example/fixture-owner/relay/actions/runs/140/attempts/1",
                       run["html_url"]+"?unsafe-redirect=other",run["html_url"]+"#fragment",
                       run["html_url"].replace("fixture-owner","different-repo")):
            with self.assertRaises(GitHubEvidenceUnavailable):
                read_fixture(READ,request,snapshot((request,{**run,"html_url":forged},check,artifact)),now=NOW)
        for edit in ({**artifact,"html_url":"file:///etc/passwd"}, {**artifact,"body":b"Different bytes"},
                     {**artifact,"expired":True}, {**artifact,"content_type":"application/zip"}):
            with self.assertRaises(GitHubEvidenceUnavailable):
                read_fixture(READ,request,snapshot((request,run,check,edit)),now=NOW)
        focused = replace(request,target=replace(request.target,start_line=1))
        observed = read_fixture(READ,focused,snapshot(case),now=NOW)
        self.assertEqual(observed.excerpt,SAFE_LITERAL)
        self.assertEqual(observed.provider_fields()["excerpt"],SAFE_LITERAL.decode())
        self.assertEqual(observed.provider_fields()["content_type"],"text/plain; charset=utf-8")
        self.assertEqual(observed.canonical_run_url,run["html_url"])
        with self.assertRaises(GitHubEvidenceUnavailable):
            read_fixture(READ,replace(request,target=replace(request.target,end_line=4)),snapshot(case),now=NOW)
        too_large = make(b"x"*32769)
        with self.assertRaises(GitHubEvidenceUnavailable):
            read_fixture(READ,too_large[0],snapshot(too_large),now=NOW)
