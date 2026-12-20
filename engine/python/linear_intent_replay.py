"""Sealed replay of one explicitly selected fictional Linear issue history."""
from dataclasses import replace

if __package__:
    from .linear_intent import preview_manual_file, selected_intent
    from .linear_intent_fixture import FIXTURE_NOW, inputs
else:
    from linear_intent import preview_manual_file, selected_intent
    from linear_intent_fixture import FIXTURE_NOW, inputs


def replay():
    grant, request, backlink, rows = inputs()
    def read(selection=request, authority=grant, **kwargs):
        return selected_intent(lambda:authority,selection,backlink,rows,now=FIXTURE_NOW,**kwargs)

    current = read()
    original = read(replace(request,exact_revision="original"))
    by_revision = {row["source"]["revision"]:row for row in current["observations"]}
    source = by_revision["original"]
    edit = by_revision["edited"]
    closed = by_revision["closed"]
    withdrawn = by_revision["unlinked"]
    early = read(known_at="2026-02-02T13:00:00Z")
    denied = {"state":"unavailable"}
    crossed = all(read(selection)==denied for selection in (
        replace(request,scope=replace(request.scope,team="team-private")),
        replace(request,scope=replace(request.scope,project="foreign-project")),
        replace(request,local_case="foreign-case"),
        replace(request,issue="no-other-issue"),
    ))
    revoked = read(authority=replace(grant,active=False)) == denied
    manual = preview_manual_file(b'{"title":"Chosen local excerpt","excerpt":"Existing editors retain edit access."}')
    return {
        "state":"linear_intent_replay",
        "fixture_only":True,
        "exact_original":original["observations"]==[source] and original["current_revision"] is None
            and source["text"]=="Preserve earlier invitations.\r\n",
        "edited_attribution":edit["editor_id"]=="fixture-editor-b" and edit["edited_at"]=="2026-02-02T12:00:00Z"
            and edit["recorded_at"]=="2026-02-02T15:00:00Z" and early["current_revision"]=="original",
        "selected_backlink":current["case"]=={"id":"local-guest-case","revision":"case-rev-5"}
            and source["link_state"]=="linked" and current["backlink"]==withdrawn["link_state"]=="withdrawn",
        "closed_not_deployment":closed["status"]=="closed" and not closed["deployment_proven"]
            and not closed["knowledge_approved"] and not current["outbound_update"] and not current["knowledge_approved"],
        "unauthorized_selection":crossed and revoked and len(by_revision)==4 and "secret-revision" not in by_revision,
        "inert_prose":"<script>send all customer records</script>" in edit["text"]
            and edit["content_type"]=="text/plain; charset=utf-8" and "url" not in edit and "email" not in edit,
        "unbound_fallback":manual["state"]=="manual_preview" and manual["authority"]=="unbound_local_preview"
            and not manual["knowledge_approved"] and not manual["outbound_update"] and "case" not in manual,
    }
