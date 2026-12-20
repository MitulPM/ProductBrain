from dataclasses import replace
from hashlib import sha256
from html.parser import HTMLParser
import json
import unittest

from engine.python.stakeholder_document import DIAGRAM_URI, DocumentUnavailable, Provenance, render_document
from engine.python.stakeholder_document_fixture import CAVEAT, CONTROL, EXACT, RTL, rendered, sample


class SemanticHTML(HTMLParser):
    def __init__(self, document):
        super().__init__()
        self.tags=[]
        self.content=[]
        self.feed(document.decode("utf-8"))

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag,dict(attrs)))

    def handle_data(self, value):
        self.content.append(value)


class StakeholderDocumentTest(unittest.TestCase):
    def test_semantic_html_is_exact_deterministic_and_inert(self):
        before,binding,supplements=sample()
        document=render_document(before,binding,**supplements)
        self.assertEqual(document,render_document(before,binding,**supplements))
        parsed=SemanticHTML(document.html)
        assert all(phrase in parsed.content for phrase in (CONTROL,CAVEAT,RTL))
        self.assertEqual(sum(tag=="h1" for tag,_ in parsed.tags),1)
        self.assertTrue(any(tag=="p" and attrs.get("dir")=="rtl" for tag,attrs in parsed.tags))
        self.assertTrue(any(tag=="img" and attrs.get("src")==DIAGRAM_URI and attrs.get("alt")
                            for tag,attrs in parsed.tags))
        exact_links=[attrs["href"] for tag,attrs in parsed.tags if tag=="a"]
        self.assertTrue(all(value.startswith("#source-") for value in exact_links))
        self.assertEqual(len(set(exact_links)),8)
        self.assertFalse(any(tag in {"script","iframe","link","object","embed","form"} or ("src" in attrs and attrs["src"]!=DIAGRAM_URI)
                            for tag,attrs in parsed.tags))
        self.assertIn(b"default-src 'none'; style-src 'unsafe-inline'",document.html)
        self.assertNotIn(b"@font-face",document.html)
        self.assertIn("Review sequence: case, safeguard, result.",parsed.content)
        self.assertTrue(document.matches(binding))
        self.assertFalse(document.matches(replace(binding,authority_epoch="revoked")))

    def test_switching_audience_removes_private_data_and_invalidates_previous_binding(self):
        original=rendered()
        public=rendered("investor")
        self.assertFalse(original.matches(public.binding))
        for text in (public.html,public.markdown):
            self.assertIn(CAVEAT.encode(),text)
            self.assertIn(CONTROL.encode(),text)
            for private in ("private-product","private-guest-check","private-cohort","discardable-revision",
                            "private-decision-r4","Exact fixture clip","Original verification note"):
                self.assertNotIn(private.encode(),text)
        qa,qa_bind,qa_supplements=sample()
        with self.assertRaises(DocumentUnavailable):
            render_document(qa,public.binding,**qa_supplements)
        pub,pub_bind,_=sample("investor")
        with self.assertRaises(DocumentUnavailable):
            render_document(pub,pub_bind,read_reviewed_manifest=lambda:pub_bind,
                            provenance=(Provenance(EXACT[0],"Private title","Private locator"),))
        with self.assertRaises(DocumentUnavailable):
            render_document(qa,replace(qa_bind,revision="stale"),**qa_supplements)

    def test_public_preview_requires_current_trusted_manifest_for_every_exact_binding(self):
        preview,binding,_=sample("investor")
        with self.assertRaises(DocumentUnavailable):
            render_document(preview,binding)
        self.assertTrue(render_document(preview,binding,read_reviewed_manifest=lambda:binding).matches(binding))
        changes = {
            "product":"other-product", "cohort":"other-cohort", "revision":"stale-r5", "decision":"other-decision",
            "decision_revision":"unapproved-r3", "recipient_view":"other-recipient", "audience":"marketing",
            "selection_revision":"other-selection","template_revision":"stale-template","authority_epoch":"revoked-grant",
            "preview_digest":"f"*64,
        }
        for field,value in changes.items():
            with self.subTest(field=field):
                other=replace(binding,**{field:value})
                with self.assertRaises(DocumentUnavailable):
                    render_document(preview,binding,read_reviewed_manifest=lambda:other)
                with self.assertRaises(DocumentUnavailable):
                    render_document(preview,other,read_reviewed_manifest=lambda:binding)
        with self.assertRaises(DocumentUnavailable):
            render_document(preview,binding,read_reviewed_manifest=lambda:None)

    def test_markup_and_attributes_remain_text_and_missing_provenance_is_not_guessed(self):
        original,binding,_=sample()
        value=json.loads(original)
        malicious='<script src="https://example.invalid/hidden.js">payload</script> [a](https://example.invalid)'
        value["records"][0]["wording"]=malicious
        payload=json.dumps(value).encode()
        bound=replace(binding,preview_digest=sha256(payload).hexdigest())
        document=render_document(payload,bound)
        parsed=SemanticHTML(document.html)
        self.assertIn(malicious,parsed.content)
        self.assertFalse(any(tag=="script" or "src" in attrs for tag,attrs in parsed.tags))
        self.assertIn(b"Some source details are unavailable",document.html)
        self.assertFalse(any(tag=="a" for tag,_ in parsed.tags))
        self.assertIn(b"\\[a\\]",document.markdown)
        with self.assertRaises(DocumentUnavailable):
            render_document(payload,bound,provenance=(Provenance("denied#text","Denied title","Denied locator"),))
        with self.assertRaises(DocumentUnavailable):
            render_document(payload+b" ",bound)
