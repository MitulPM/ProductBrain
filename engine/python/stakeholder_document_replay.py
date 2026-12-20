"""Fixed, synthetic PRB-059 packaged replay. No files, printer, workspace or network."""
from dataclasses import replace
from hashlib import sha256
from html.parser import HTMLParser
import json

if __package__:
    from .stakeholder_document import DIAGRAM_URI, DocumentUnavailable, render_document
    from .stakeholder_document_fixture import CAVEAT, CONTROL, EXACT, RTL, fixture_reviewed_manifest, sample
else:
    # PyInstaller statically follows this import from its absolute entrypoint.
    from stakeholder_document import DIAGRAM_URI, DocumentUnavailable, render_document
    from stakeholder_document_fixture import CAVEAT, CONTROL, EXACT, RTL, fixture_reviewed_manifest, sample


class DocumentDOM(HTMLParser):
    def __init__(self, document):
        super().__init__()
        self.tags = []
        self.words = []
        self.feed(document.decode("utf-8"))

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))

    def handle_data(self, text):
        self.words.append(text)


def _dom_safe(dom):
    permissible = {"html","head","meta","title","style","body","main","header","div","h1","section","h2","h3",
                   "p","ul","li","a","figure","img","figcaption","ol","blockquote"}
    targets = {attrs["id"] for _,attrs in dom.tags if "id" in attrs}
    for tag,attrs in dom.tags:
        if tag not in permissible or any(field.startswith("on") or field in {"action","srcset","data"} for field in attrs):
            return False
        if "href" in attrs and (tag != "a" or not attrs["href"].startswith("#source-") or attrs["href"][1:] not in targets):
            return False
        if "src" in attrs and (tag != "img" or attrs["src"] != DIAGRAM_URI):
            return False
    return True


def replay():
    qa_input,qa_binding,extra = sample("qa")
    payload = json.loads(qa_input)
    embargo = "Embargoed QA note: unreleased private experiment quote."
    payload["records"].append({"id":"private-embargo-id","kind":"open-question","wording":embargo,
                               "required":False,"protected":False,"sources":[]})
    qa_input = json.dumps(payload,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode("utf-8")
    qa_binding = replace(qa_binding,preview_digest=sha256(qa_input).hexdigest())
    qa = render_document(qa_input,qa_binding,**extra)
    investor_input,investor_binding,_ = sample("investor")
    investor = render_document(investor_input,investor_binding,read_reviewed_manifest=fixture_reviewed_manifest)
    qa_dom,investor_dom = DocumentDOM(qa.html),DocumentDOM(investor.html)
    expected = {f"#source-{i}" for i in range(1,len(EXACT)+1)}
    href = {attrs["href"] for tag,attrs in qa_dom.tags if tag == "a"}
    try:
        render_document(investor_input,investor_binding,read_reviewed_manifest=fixture_reviewed_manifest,**extra)
    except DocumentUnavailable:
        rejected_qa_supplements = True
    else:
        rejected_qa_supplements = False
    rejected_cross_context = 0
    for reviewed in (None,replace(investor_binding,product="other-product"),replace(investor_binding,cohort="other-cohort"),
                     replace(investor_binding,recipient_view="different-recipient"),replace(investor_binding,decision_revision="old-decision"),
                     replace(investor_binding,selection_revision="other-selection"),replace(investor_binding,authority_epoch="revoked-authority")):
        try:
            render_document(investor_input,investor_binding,read_reviewed_manifest=lambda:reviewed)
        except DocumentUnavailable:
            rejected_cross_context += 1
    combined = qa.html + investor.html
    return {
        "state":"stakeholder_document_replay", "fixture_only":True,
        "deterministic":qa == render_document(qa_input,qa_binding,**extra)
            and investor == render_document(investor_input,investor_binding,read_reviewed_manifest=fixture_reviewed_manifest),
        "accessible_headings":all(sum(tag=="h1" for tag,_ in dom.tags)==1
                                  and {"h2","h3"} <= {tag for tag,_ in dom.tags} for dom in (qa_dom,investor_dom)),
        "eight_citations":href == expected
            and all(f"Original verification note {i}" in qa_dom.words for i in range(1,len(EXACT)+1)),
        "rtl_preserved":RTL in qa_dom.words
            and any(tag == "p" and attrs.get("dir") == "rtl" for tag,attrs in qa_dom.tags),
        "figure_alt_caption":any(tag=="img" and attrs.get("src")==DIAGRAM_URI and attrs.get("alt")==extra["figures"][0].alt
                                 for tag,attrs in qa_dom.tags) and extra["figures"][0].caption in qa_dom.words,
        "no_remote_or_active":_dom_safe(qa_dom) and _dom_safe(investor_dom)
            and b"default-src 'none'" in combined and not any(value in combined for value in (
                b"http://",b"https://",b"file://",b"@import",b"@font-face",b"url(")),
        "protected_exact":all(CONTROL in dom.words and CAVEAT in dom.words for dom in (qa_dom,investor_dom)),
        "reviewed_public_redaction":embargo in qa_dom.words and all(value not in investor.html+investor.markdown
            for value in (embargo.encode(), b"Embargoed QA",b"private-embargo-id",b"private-product",b"private-cohort",
                          b"private-decision-r4",b"Original verification note",b"discardable-revision",b"Exact fixture clip")),
        "audience_binding_removed":not qa.matches(investor.binding) and not investor.matches(qa.binding)
            and rejected_qa_supplements and rejected_cross_context==7,
        "manifest_required":rejected_cross_context==7,
        "markdown_fallback":qa.markdown.startswith(b"# Quality assurance brief")
            and b"## Evidence and provenance" in qa.markdown and investor.markdown.startswith(b"# Investor briefing"),
    }
