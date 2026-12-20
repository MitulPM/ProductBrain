from dataclasses import replace
import unittest

from engine.python.connector_contract import (
    Binding, Grant, ProviderIdentity, ProviderPage, normalize_page,
)
from engine.python.notion_references import (
    NotionUnavailable, RecordedSnapshot, SelectedPage, capture, open_exact,
)

PAGE = "a"*32
PARENT = "b"*32
FIRST = "c"*32
SECOND = "d"*32
FORBIDDEN = "e"*32
UNSUPPORTED = "f"*32
SCOPE = ProviderIdentity("notion","workspace-account",PAGE)
BINDING = Binding("notion-fixture","workspace-a","product-a",SCOPE)
FIELDS = frozenset({"passage","reference","content_digest"})
GRANT = Grant(BINDING,"grant-owner",1,FIELDS,200)
SELECTED = SelectedPage(BINDING,"grant-owner",1,PAGE,PARENT,(SECOND,FIRST,UNSUPPORTED))
ORIGINAL = b"Policy title\r\nGuests can comment without an extra seat.\r\n"
CHANGED = b"Policy title\r\nOnly newly invited guests can comment.\r\n"


def block(ident,ordinal,parts,*,kind="paragraph",revision="r1",has_children=False,parent=PAGE):
    return {"id":ident,"ordinal":ordinal,"source_revision":revision,"identity":SCOPE,"page":PAGE,"parent":parent,
            "type":kind,"has_children":has_children,"segments":tuple({"type":"text","plain_text":part,
            "href":"javascript:ignored-fixture-href"} for part in parts)}


def snapshot(text=ORIGINAL,*,revision="r1",captured=90,complete=True):
    old_first = block(FIRST,81,("Secondary exact note.",))
    second = block(SECOND,14,("Policy title\r\n",text.decode().split("\r\n")[1],"\r\n"),
                   revision=revision,has_children=True)
    second["child_metadata"] = {"id":FORBIDDEN,"title":"SENSITIVE CHILD NAME","count":45}
    unselected = block(FORBIDDEN,1,("SENSITIVE RAW CHILD",),parent=SECOND)
    unsupported = block(UNSUPPORTED,13,("Do not turn this into exact text.",),kind="synced_block")
    return RecordedSnapshot(SCOPE,PAGE,PARENT,captured,"provider-def-r1",
                            (old_first,unselected,unsupported,second),complete)


class NotionReferencesTest(unittest.TestCase):
    def test_ordered_selected_segments_original_unchanged_after_correction(self):
        initial = capture(SELECTED,GRANT,snapshot(),now=100)
        changed = capture(SELECTED,GRANT,snapshot(CHANGED,revision="r2",captured=95),now=105)
        again = capture(SELECTED,GRANT,snapshot(captured=96),now=106)
        first_pass = initial.passages[0]
        updated = changed.passages[0]
        self.assertEqual(initial.state,"partial")
        self.assertEqual(initial.captured_at,90)
        self.assertEqual([x.block for x in initial.passages],[SECOND,FIRST])
        self.assertEqual([x.ordinal for x in initial.passages],[0,1])
        self.assertEqual(first_pass.segments,("Policy title\r\n","Guests can comment without an extra seat.","\r\n"))
        self.assertEqual(first_pass.source_id,updated.source_id)
        self.assertNotEqual(first_pass.reference,updated.reference)
        self.assertEqual(first_pass.reference,again.passages[0].reference)
        self.assertEqual(first_pass.provider_record(BINDING),again.passages[0].provider_record(BINDING))
        self.assertEqual(open_exact(SELECTED,GRANT,initial.passages+changed.passages,first_pass.reference,now=110)["raw"],ORIGINAL)
        self.assertEqual(open_exact(SELECTED,GRANT,initial.passages+changed.passages,updated.reference,
                                    start_line=2,end_line=2,now=110)["raw"],CHANGED.splitlines(keepends=True)[1])
        with self.assertRaises(NotionUnavailable):  # Never fall back to latest.
            open_exact(SELECTED,GRANT,changed.passages,first_pass.reference,now=110)

    def test_nested_gap_no_metadata_or_unselected_ordinal_and_scoped_connector_payload(self):
        current = capture(SELECTED,GRANT,snapshot(complete=False),now=100)
        self.assertEqual({item["reason"] for item in current.gaps},
                         {"unavailable_nested_content","unsupported_block","incomplete_page_snapshot"})
        events = tuple(item.provider_record(BINDING) for item in current.passages)
        for text in ("SENSITIVE","href",FORBIDDEN,"://"):
            self.assertNotIn(text,repr((current.gaps,[event.fields for event in events])))
        self.assertFalse(any(name=="passage" for event in events for name,_ in event.fields))
        # A deliberately narrower complete selection can enter PRB-066.
        # The incomplete snapshot above is not advertised as a complete page.
        complete = capture(replace(SELECTED,blocks=(FIRST,)),GRANT,snapshot(),now=100)
        self.assertEqual(complete.state,"ready")
        complete_rows = tuple(item.provider_record(BINDING) for item in complete.passages)
        metadata = normalize_page(BINDING,GRANT,ProviderPage(SCOPE,complete_rows,None,True),recorded_at=100)
        self.assertEqual(len(metadata),1)
        self.assertEqual(metadata[0].coverage,"complete")
        hidden_path = replace(SELECTED,blocks=(FORBIDDEN,))
        inaccessible = capture(hidden_path,GRANT,snapshot(),now=100)
        self.assertEqual(inaccessible.passages,())
        self.assertEqual(inaccessible.gaps[0]["reason"],"selected_block_unavailable")
        # Unsupported inline nodes make the entire citation unavailable.
        original = snapshot()
        selected_row = {**original.blocks[-1],"segments":({"type":"mention","plain_text":"Reference not allowed"},)}
        altered = capture(SELECTED,GRANT,replace(original,blocks=(*original.blocks[:-1],selected_row)),now=100)
        self.assertEqual([record.block for record in altered.passages],[FIRST])

    def test_moved_parent_revoked_and_paused_exact_fallback(self):
        initial = capture(SELECTED,GRANT,snapshot(),now=100)
        ref = initial.passages[0].reference
        with self.assertRaises(NotionUnavailable):
            capture(SELECTED,GRANT,replace(snapshot(),parent=FORBIDDEN),now=101)
        with self.assertRaises(NotionUnavailable):
            capture(SELECTED,GRANT,replace(snapshot(),identity=replace(SCOPE,account="other-account")),now=101)
        with self.assertRaises(NotionUnavailable):
            capture(SELECTED,GRANT,snapshot(captured=155),now=101)
        self.assertEqual(capture(SELECTED,GRANT,None,paused=True,now=101).state,"paused")
        self.assertEqual(open_exact(SELECTED,GRANT,initial.passages,ref,now=101)["raw"],ORIGINAL)
        for grant,when in ((None,101),(replace(GRANT,generation=2),101),(GRANT,GRANT.expires_at),
                           (replace(GRANT,fields=frozenset({"reference"})),101)):
            with self.assertRaises(NotionUnavailable):
                open_exact(SELECTED,grant,initial.passages,ref,now=when)
        with self.assertRaises(NotionUnavailable):
            open_exact(SELECTED,GRANT,(replace(initial.passages[0],raw=b"changed"),),ref,now=110)
