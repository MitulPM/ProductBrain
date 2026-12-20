"""Render a caller-authorized exact local handoff preview. Never send or write."""
from base64 import b64encode
from dataclasses import dataclass
from hashlib import sha256
from hmac import compare_digest
from html import escape
import json
import re
from unicodedata import bidirectional

AUDIENCE_TITLES = {"coding-agent":"Agent handoff", "engineering":"Engineering handoff", "design":"Design briefing",
                   "qa":"Quality assurance brief", "investor":"Investor briefing", "support":"Support briefing",
                   "leadership":"Leadership briefing", "marketing":"Marketing briefing"}
EXTERNAL = frozenset({"investor", "support", "marketing"})
KIND = {"case":"Behavior", "qualifier":"Qualifier", "open-question":"Open question",
        "rejected-alternative":"Rejected alternative"}
MAX_PREVIEW = 128 * 1024
MAX_OUTPUT = 256 * 1024
IDENT = re.compile(r"[A-Za-z0-9_.:-]{1,128}\Z")
DIGEST = re.compile(r"[a-f0-9]{64}\Z")
SOURCE = re.compile(r"[A-Za-z0-9:_-]{1,128}#text\Z")
HIDDEN = frozenset(chr(i) for i in range(32) if i not in (9, 10, 13)) | frozenset(
    chr(i) for i in (0x7F, 0x202A, 0x202B, 0x202C, 0x202D, 0x202E, 0x2066, 0x2067, 0x2068, 0x2069))
DIAGRAM = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 240 40" width="240" height="40">'
    b'<path d="M24 20H216" fill="none" stroke="#54368f" stroke-width="2"/>'
    b'<circle cx="24" cy="20" r="8" fill="#54368f"/><circle cx="120" cy="20" r="8" fill="#54368f"/>'
    b'<circle cx="216" cy="20" r="8" fill="#54368f"/></svg>'
)
DIAGRAM_URI = "data:image/svg+xml;base64,"+b64encode(DIAGRAM).decode("ascii")
CSS = """
:root{color:#242030;background:#f7f4ed;font-family:"DejaVu Sans",sans-serif;line-height:1.55}
*{box-sizing:border-box}body{margin:0;padding:clamp(.85rem,4vw,2.5rem)}
main{max-width:49rem;margin:auto;background:#fffefa;padding:clamp(1rem,4vw,2.4rem);border-top:3px solid #54368f}
header{padding-bottom:1rem;border-bottom:1px solid #d7cedd}
h1,h2,h3{line-height:1.19;break-after:avoid;page-break-after:avoid;margin-top:1.2em}
h1{font:2.25rem/1.13 "DejaVu Serif",serif;margin:.2em 0}
h2{font:1.5rem/1.25 "DejaVu Serif",serif}h3{font-size:1rem;margin-bottom:.3rem}
p{orphans:3;widows:3;white-space:pre-wrap;overflow-wrap:anywhere;word-wrap:break-word}
.kicker,.meta,figcaption{color:#5b5067}
.record{margin-block:1rem;padding-inline-start:.75rem;border-inline-start:2px solid #d7cedd}
.record p,.evidence p{margin:.25rem 0 .65rem}
.protected{font-weight:700;color:#4e337e}
.refs{margin:.25rem 0 0;padding-inline-start:1.5rem;overflow-wrap:anywhere}
a{color:#4e337e;text-decoration:underline;text-underline-offset:.12em}
a:focus-visible{outline:2px solid #4e337e;outline-offset:.12rem}
figure{margin:1.25rem 0;padding:.75rem;border:1px solid #d7cedd;break-inside:avoid}
figure img{display:block;inline-size:min(100%,24rem);height:auto;max-width:100%}
figcaption{margin-top:.5rem;overflow-wrap:anywhere}
.appendix li{margin-block:1rem}
@page{size:A4;margin:17mm 17mm 20mm;@bottom-center{content:"Page " counter(page);font-size:9pt;color:#5b5067}}
@media print{
  :root{background:white;font-size:10.5pt}body{padding:0}
  main{padding:0;border-top:0;background:white;max-width:none}
  .appendix{break-before:page;page-break-before:always}
  .record{break-inside:auto}
  figure{break-inside:avoid}
}
"""


class DocumentUnavailable(ValueError):
    pass


@dataclass(frozen=True)
class DocumentBinding:
    product: str
    cohort: str
    revision: str
    decision: str
    decision_revision: str
    recipient_view: str
    audience: str
    selection_revision: str
    template_revision: str
    authority_epoch: str
    preview_digest: str

    def __post_init__(self):
        if (self.audience not in AUDIENCE_TITLES or not isinstance(self.preview_digest,str)
                or not DIGEST.fullmatch(self.preview_digest) or not all(isinstance(value,str) and IDENT.fullmatch(value)
                    for value in (self.product,self.cohort,self.revision,self.decision,self.decision_revision,self.recipient_view,self.selection_revision,
                                  self.template_revision,self.authority_epoch))):
            raise DocumentUnavailable("Invalid document binding.")


@dataclass(frozen=True)
class Provenance:
    reference: str
    label: str
    locator: str
    excerpt: str = ""


@dataclass(frozen=True)
class Figure:
    alt: str
    caption: str
    kind: str = "review-sequence"


@dataclass(frozen=True)
class RenderedDocument:
    binding: DocumentBinding
    html: bytes
    markdown: bytes

    def matches(self, current):
        # A document is a historical snapshot, not a reusable approval.
        return self.binding == current


def _text(value, cap=16000):
    if not isinstance(value,str) or not value.strip() or len(value)>cap or HIDDEN.intersection(value):
        raise DocumentUnavailable("A document text field is missing or unsafe.")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise DocumentUnavailable("A document text field is missing or unsafe.") from None
    return value


def _unique_keys(pairs):
    result = {}
    for key,value in pairs:
        if key in result:
            raise DocumentUnavailable("Duplicate preview field.")
        result[key] = value
    return result


def _rtl(value):
    return next((bidirectional(char) for char in value if bidirectional(char) in {"L","AL","R"}),"L") in {"AL","R"}


def _paragraph(value):
    return '<p dir="'+('rtl' if _rtl(value) else 'ltr')+'">'+escape(value)+'</p>'


def _md(value):
    return re.sub(r"([\\\x60*_{\[\]<>#!|~])",r"\\\1",value)


def _preview(preview, binding):
    if not isinstance(preview,bytes) or not 0<len(preview)<=MAX_PREVIEW:
        raise DocumentUnavailable("An exact bounded handoff preview is required.")
    if not compare_digest(sha256(preview).hexdigest(),binding.preview_digest):
        raise DocumentUnavailable("The preview changed. Open the current audience and revision.")
    try:
        value = json.loads(preview, object_pairs_hook=_unique_keys)
    except (UnicodeError,ValueError):
        raise DocumentUnavailable("An exact bounded handoff preview is required.") from None
    public = binding.audience in EXTERNAL
    expected = {"audience","records"} if public else {"audience","scope","records","omittedOptional"}
    if not isinstance(value,dict) or set(value)!=expected or value["audience"]!=binding.audience:
        raise DocumentUnavailable("The selected preview is for a different audience or format.")
    if not public:
        scope = value["scope"]
        if (not isinstance(scope,dict) or set(scope)!={"product","cohort","revision","excluded"}
                or scope["product"]!=binding.product or scope["cohort"]!=binding.cohort or scope["revision"]!=binding.revision
                or type(value["omittedOptional"]) is not int or not 0<=value["omittedOptional"]<=100):
            raise DocumentUnavailable("The selected preview is for a different product or revision.")
    records=value["records"]
    if not isinstance(records,list) or not 1<=len(records)<=100:
        raise DocumentUnavailable("A bounded set of selected records is required.")
    rows=[]
    for record in records:
        if not isinstance(record,dict) or set(record)!=({"kind","text","protected"} if public
                else {"id","kind","wording","sources","required","protected"}):
            raise DocumentUnavailable("A selected record has an unsupported format.")
        kind=record["kind"]
        if not isinstance(kind,str) or kind not in (KIND.values() if public else KIND) or type(record["protected"]) is not bool:
            raise DocumentUnavailable("A selected record has an unsupported kind.")
        reference=() if public else record["sources"]
        if not public and (not isinstance(reference,list) or len(reference)>100
                or any(not isinstance(ref,str) or not SOURCE.fullmatch(ref) for ref in reference)):
            raise DocumentUnavailable("A selected citation is invalid.")
        rows.append((kind if public else KIND[kind],_text(record["text"] if public else record["wording"]),
                     record["protected"],tuple(reference)))
    return rows


def render_document(preview, binding, *, provenance=(), figures=(), lang="en", read_reviewed_manifest=None):
    """Render exact local bytes. Public audience callers must resolve a trusted current manifest.

    The callback is injected by the private authority boundary, never parsed
    from handoff bytes. It must return the current authorized, exact binding,
    not build a manifest from the caller's requested fields.
    """
    if not isinstance(binding,DocumentBinding) or lang not in {"en","ar","he","fa","ur"}:
        raise DocumentUnavailable("Document settings are unavailable.")
    if not isinstance(provenance,tuple) or not isinstance(figures,tuple) or len(provenance)>64 or len(figures)>4:
        raise DocumentUnavailable("Only bounded local document supplements are supported.")
    public=binding.audience in EXTERNAL
    if public and (provenance or figures):
        raise DocumentUnavailable("A reviewed external preview cannot inherit internal supplements.")
    rows=_preview(preview,binding)
    if public:
        if not callable(read_reviewed_manifest):
            raise DocumentUnavailable("No current reviewed manifest is available for this audience.")
        try:
            reviewed=read_reviewed_manifest()
        except Exception:
            raise DocumentUnavailable("No current reviewed manifest is available for this audience.") from None
        if not isinstance(reviewed,DocumentBinding) or reviewed != binding:
            raise DocumentUnavailable("The reviewed manifest does not match this exact audience and scope.")
    expected={ref for *_,refs in rows for ref in refs}
    source_by_ref={}
    for entry in provenance:
        if (not isinstance(entry,Provenance) or not isinstance(entry.reference,str) or entry.reference not in expected
                or entry.reference in source_by_ref):
            raise DocumentUnavailable("A provenance item does not belong to this exact preview.")
        _text(entry.label,220); _text(entry.locator,320)
        if entry.excerpt: _text(entry.excerpt,6000)
        source_by_ref[entry.reference]=entry
    ordered=sorted(source_by_ref)
    ref_id={ref:index for index,ref in enumerate(ordered,1)}
    title=AUDIENCE_TITLES[binding.audience]
    html=[f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8">',
          '<meta name="viewport" content="width=device-width, initial-scale=1">',
          '<meta name="referrer" content="no-referrer">',
          '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; img-src data:; base-uri \'none\'; form-action \'none\'">',
          '<title>'+title+'</title><style>'+CSS+'</style></head>',
          '<body><main><header><div class="kicker">ProductBrain · Local preview</div><h1>'+title+'</h1></header>',
          '<section><h2>Decision and boundaries</h2>']
    md=['# '+title,'','ProductBrain · Local preview','','## Decision and boundaries','']
    for kind,wording,protected,references in rows:
        label=kind+(' · Protected' if protected else '')
        html+=['<div class="record"><h3>'+label+'</h3>',_paragraph(wording)]
        md+=['### '+label,'',_md(wording),'']
        linked=sorted(set(references)&ref_id.keys(),key=ref_id.__getitem__)
        if linked:
            html+=['<ul class="refs" aria-label="Exact citations">']+[
                f'<li><a href="#source-{ref_id[ref]}">Source {ref_id[ref]}: {escape(source_by_ref[ref].label)}</a></li>' for ref in linked]+['</ul>']
            md+=['Sources: '+', '.join(str(ref_id[ref])+': '+_md(source_by_ref[ref].label) for ref in linked),'']
        if references and len(linked)!=len(set(references)):
            html+=['<p class="meta">Some source details are unavailable in this copy.</p>']
            md+=['Some source details are unavailable in this copy.','']
        html+=['</div>']
    html+=['</section>']
    for figure in figures:
        if not isinstance(figure,Figure) or figure.kind!="review-sequence":
            raise DocumentUnavailable("Unsupported figure. Use a captioned local template.")
        alt=_text(figure.alt,360); caption=_text(figure.caption,720)
        html+=['<figure><img src="'+DIAGRAM_URI+'" alt="'+escape(alt)+'" width="240" height="40">',
              '<figcaption dir="'+('rtl' if _rtl(caption) else 'ltr')+'">'+escape(caption)+'</figcaption></figure>']
        md+=['Figure: '+_md(caption),'','Description: '+_md(alt),'']
    if ordered:
        html+=['<section class="appendix"><h2>Evidence and provenance</h2><ol class="evidence">']
        md+=['## Evidence and provenance','']
        for ref in ordered:
            item=source_by_ref[ref]
            index=ref_id[ref]
            html+=[f'<li id="source-{index}"><h3>'+escape(item.label)+'</h3>',_paragraph(item.locator)]
            md+=[f'### Source {index}: '+_md(item.label),'',_md(item.locator),'']
            if item.excerpt:
                html+=['<blockquote>'+_paragraph(item.excerpt)+'</blockquote>']
                md+=['Excerpt: '+_md(item.excerpt),'']
            html+=['</li>']
        html+=['</ol></section>']
    elif public:
        html+=['<section><h2>Provenance</h2><p>Reviewed audience wording. Private source identifiers and quotations are not included.</p></section>']
        md+=['## Provenance','','Reviewed audience wording. Private source identifiers and quotations are not included.','']
    html+=['</main></body></html>']
    rendered=('\n'.join(html)+'\n').encode("utf-8")
    fallback=('\n'.join(md)+'\n').encode("utf-8")
    if len(rendered)>MAX_OUTPUT or len(fallback)>MAX_OUTPUT:
        raise DocumentUnavailable("The local document exceeds its rendering budget.")
    return RenderedDocument(binding,rendered,fallback)
