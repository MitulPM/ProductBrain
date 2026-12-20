"""Sealed PRB-071 fixture. Only fixed fictional provider metadata and bytes."""
from dataclasses import replace

if __package__:
    from .connector_contract import Binding, Grant, ProviderIdentity
    from .notion_references import NotionUnavailable, RecordedSnapshot, SelectedPage, capture, open_exact
else:
    from connector_contract import Binding, Grant, ProviderIdentity
    from notion_references import NotionUnavailable, RecordedSnapshot, SelectedPage, capture, open_exact

_PAGE, _PARENT, _POLICY, _NOTE, _CHILD = tuple(char*32 for char in "abcde")
_IDENTITY = ProviderIdentity("notion","fictional-owner-account",_PAGE)
_BINDING = Binding("fixture-connector","fixture-workspace","fixture-product",_IDENTITY)
_GRANT = Grant(_BINDING,"fixture-read",1,frozenset({"passage","reference"}),300)
_PICK = SelectedPage(_BINDING,_GRANT.id,_GRANT.generation,_PAGE,_PARENT,(_NOTE,_POLICY))
_ORIGINAL = "Only guests may comment without a paid seat.\r\n"
_CORRECTION = "Only newly invited guests may comment without a paid seat.\r\n"
_PRIVATE = "UNAVAILABLE CHILD PRIVATE WORDING"


def _slice(edit=1, captured=100):
    text = _ORIGINAL if edit == 1 else _CORRECTION

    def segment(text):
        return {"type":"text","plain_text":text,"href":"https://invalid.example/fixture-link"}

    scope = {"page":_PAGE,"identity":_IDENTITY,"type":"paragraph","has_children":False,"parent":_PAGE}
    note = {**scope,"id":_NOTE,"ordinal":47,"source_revision":"note-r1","segments":(segment("Separate exact note.\r\n"),)}
    child = {**scope,"id":_CHILD,"ordinal":12,"source_revision":"child-r1","parent":_POLICY,
             "title":"HIDDEN TITLE","segments":(segment(_PRIVATE),)}
    policy = {**scope,"id":_POLICY,"ordinal":23,"source_revision":f"policy-r{edit}","source_edited_at":95+edit,
              "has_children":True,"child_metadata":{"id":_CHILD,"count":9,"title":"NESTED TITLE"},
              "segments":(segment("Guest policy\r\n"),segment(text))}
    return RecordedSnapshot(_IDENTITY,_PAGE,_PARENT,captured,"fixture-definition-r1",(note,child,policy),True)


def _denied(read):
    try:
        read()
    except NotionUnavailable:
        return True
    return False


def replay():
    initial = capture(_PICK,_GRANT,_slice(),now=120)
    current = capture(_PICK,_GRANT,_slice(2,110),now=121)
    repeated = capture(_PICK,_GRANT,_slice(1,110),now=125)
    original, revised = initial.passages[0], current.passages[0]
    held = initial.passages + current.passages
    old_quote = open_exact(_PICK,_GRANT,held,original.reference,start_line=2,end_line=2,now=122)
    new_quote = open_exact(_PICK,_GRANT,held,revised.reference,start_line=2,end_line=2,now=122)
    held_while_paused = capture(_PICK,_GRANT,None,now=123,paused=True)
    refreshed_quote = open_exact(_PICK,_GRANT,held,original.reference,start_line=2,end_line=2,now=123)
    denied_child = capture(replace(_PICK,blocks=(_CHILD,)),_GRANT,_slice(),now=123)
    no_text_forbidden = (_PRIVATE.encode() not in b"".join(row.raw for row in held)
                         and _CHILD not in repr(initial.gaps) and "NESTED TITLE" not in repr(initial.gaps))
    return {"state":"notion_references_replay","fixture_only":True,
            "exact_original":old_quote["raw"] == _ORIGINAL.encode("utf-8"),
            "exact_revised":new_quote["raw"] == _CORRECTION.encode("utf-8") and original.reference != revised.reference,
            "stable_reference":original.reference == repeated.passages[0].reference
                and original.provider_record(_BINDING) == repeated.passages[0].provider_record(_BINDING),
            "ordered_selected_segments":original.segments == ("Guest policy\r\n",_ORIGINAL)
                and [row.block for row in initial.passages] == [_POLICY,_NOTE]
                and [row.ordinal for row in initial.passages] == [0,1],
            "nested_withheld":initial.state == "partial" and initial.gaps[0]["reason"] == "unavailable_nested_content"
                and not denied_child.passages and no_text_forbidden,
            "moved_page_denied":_denied(lambda:capture(_PICK,_GRANT,replace(_slice(),parent=_CHILD),now=123)),
            "paused_local_exact":held_while_paused.state == "paused" and not held_while_paused.passages
                and refreshed_quote == old_quote,
            "wrong_revision_denied":_denied(lambda:open_exact(_PICK,_GRANT,current.passages,original.reference,now=123)),
            "revoked_denied":_denied(lambda:open_exact(_PICK,None,held,original.reference,now=123))
                and _denied(lambda:capture(_PICK,replace(_GRANT,generation=2),_slice(),now=123))}
