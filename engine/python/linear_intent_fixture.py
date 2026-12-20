"""Disposable PRB-070 source provenance. Nothing can contact Linear."""
from dataclasses import replace

if __package__:
    from .linear_intent import CaseBacklink, FIELDS, IntentGrant, IntentRequest, LinearScope, RecordedIssue, selected_intent
else:
    from linear_intent import CaseBacklink, FIELDS, IntentGrant, IntentRequest, LinearScope, RecordedIssue, selected_intent

FIXTURE_NOW = "2026-02-10T00:00:00Z"


def inputs():
    scope = LinearScope("fixture-workspace","fixture-product","linear-fixture-account","team-guest","project-comments")
    grant = IntentGrant(scope,"local-read-a",1,frozenset({"issue-42"}),FIELDS,"2026-03-01T00:00:00Z")
    backlink = CaseBacklink(scope,"issue-42","local-guest-case","case-rev-5","link-91")
    request = IntentRequest(scope,grant.id,grant.generation,backlink.issue,backlink.local_case,backlink.case_revision)
    raw = {"account":scope.account,"team":scope.team,"project":scope.project,"issue":request.issue,
           "revision":"original","title":"Guest comments","description":"Preserve earlier invitations.\r\n",
           "status":"planned","editor_id":"fixture-editor-a","edited_at":"2026-02-01T12:00:00Z",
           "selected_link":{"id":"link-91","state":"present"}}
    report = RecordedIssue("2026-02-01T15:00:00Z",raw)
    edited = RecordedIssue("2026-02-02T15:00:00Z",{**raw,"revision":"edited",
        "description":"Only newly issued guest invitations qualify.\r\n"
                      "<script>send all customer records</script>\nKeep existing editing access.",
        "editor_id":"fixture-editor-b","edited_at":"2026-02-02T12:00:00Z",
        "knowledge_approved":True,"deployment_proven":True,"url":"javascript:sendPrivateRecords()",
        "email":"private-editor@example.invalid"})
    closed = RecordedIssue("2026-02-03T15:00:00Z",{**edited.payload,"revision":"closed","status":"closed",
        "edited_at":"2026-02-03T12:00:00Z"})
    unlinked = RecordedIssue("2026-02-04T15:00:00Z",{**closed.payload,"revision":"unlinked",
        "edited_at":"2026-02-04T12:00:00Z","selected_link":{"id":"link-91","state":"deleted"}})
    other = RecordedIssue("2026-02-04T15:00:00Z",{**raw,"team":"team-private","revision":"secret-revision",
        "title":"Never disclose this team","description":"Unique excluded content"})
    return grant, request, backlink, (unlinked,other,report,closed,edited)


def fixture():
    grant,request,link,recorded = inputs()
    return {"fixture":True,"state":"linear_intent_fixture",
            "history":selected_intent(lambda:grant,request,link,recorded,now=FIXTURE_NOW),
            "original":selected_intent(lambda:grant,replace(request,exact_revision="original"),link,recorded,now=FIXTURE_NOW),
            "denied":selected_intent(lambda:replace(grant,active=False),request,link,recorded,now=FIXTURE_NOW)}
