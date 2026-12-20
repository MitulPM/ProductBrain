"""Passive review view for explicitly qualified local hosts; no runtime registration."""
from dataclasses import dataclass
from html import escape
import re

MIME = "text/html;profile=mcp-app"
EXTENSION = "io.modelcontextprotocol/ui"
RESOURCE = "ui://productbrain/review-v1/"
TOKEN = re.compile(r"[A-Za-z0-9_-]{1,96}\Z")
CITATION = re.compile(r"[A-Za-z0-9:_-]{1,128}#text\Z")
CSP = ("default-src 'none'; script-src 'none'; style-src 'none'; img-src 'none'; connect-src 'none'; "
       "font-src 'none'; media-src 'none'; object-src 'none'; frame-src 'none'; form-action 'none'; base-uri 'none'")
UNAVAILABLE = "This review is unavailable in this session. Reopen ProductBrain for the current review."


def _matches(pattern, value):
    return isinstance(value,str) and pattern.fullmatch(value) is not None


def _time(value):
    return type(value) is int and 0 <= value < 2**53


def _text(value):
    if not isinstance(value,str) or not value.strip() or len(value)>600:
        return False
    try:
        value.encode("utf-8")
    except UnicodeError:
        return False
    return not any((ord(ch)<32 and ch not in "\n\t") or ch in "\x7f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069" for ch in value)


@dataclass(frozen=True)
class CaseKey:
    workspace: str
    product: str
    revision: str
    case: str
    authority_epoch: str

    def __post_init__(self):
        if not all(_matches(TOKEN,v) for v in (self.workspace,self.product,self.revision,self.case,self.authority_epoch)):
            raise ValueError("An exact review identity is required.")


@dataclass(frozen=True)
class Request:
    key: CaseKey
    request_id: str  # identifier, not a grant
    expires: int

    def __post_init__(self):
        if not isinstance(self.key,CaseKey) or not _matches(TOKEN,self.request_id) or not _time(self.expires):
            raise ValueError("A bounded review request is required.")


@dataclass(frozen=True)
class Review:
    key: CaseKey
    product_label: str
    question: str
    affected_case: str
    protections: tuple[str,...]
    qualifiers: tuple[str,...]
    citations: tuple[str,...] = ()

    def __post_init__(self):
        if (not isinstance(self.key,CaseKey) or not all(map(_text,(self.product_label,self.question,self.affected_case)))
                or type(self.protections) is not tuple or not 1<=len(self.protections)<=8 or not all(map(_text,self.protections))
                or type(self.qualifiers) is not tuple or len(self.qualifiers)>8 or not all(map(_text,self.qualifiers))
                or type(self.citations) is not tuple or len(self.citations)>8
                or not all(_matches(CITATION,ref) for ref in self.citations)):
            raise ValueError("A bounded exact view is required.")


@dataclass(frozen=True)
class Host:
    app_support_verified: bool
    native_handler_verified: bool
    capabilities: dict


def _apps(host):
    if not isinstance(host,Host) or host.app_support_verified is not True or type(host.capabilities) is not dict:
        return False
    extensions=host.capabilities.get("extensions")
    ui=extensions.get(EXTENSION) if type(extensions) is dict else None
    types=ui.get("mimeTypes") if type(ui) is dict else None
    return type(types) is list and len(types)<=8 and all(type(x) is str for x in types) and MIME in types


def _sections(review):
    return (("Product",(review.product_label,)),("Revision",(review.key.revision,)),("Question",(review.question,)),
            ("Affected case",(review.affected_case,)),("Protected outcomes",review.protections),
            ("Conditions and exceptions",review.qualifiers or ("None recorded in this view.",)),
            ("Exact evidence",review.citations or ("No accessible exact citation in this view.",)))


def _html(sections):
    body="".join(f"<section><h2>{escape(title)}</h2><ul>"+
                 "".join(f"<li>{escape(value)}</li>" for value in values)+"</ul></section>" for title,values in sections)
    return ("<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            f"<meta http-equiv=\"Content-Security-Policy\" content=\"{escape(CSP,quote=True)}\">"
            "<meta name=\"referrer\" content=\"no-referrer\"><title>ProductBrain review</title></head>"
            f"<body><main><h1>ProductBrain review</h1>{body}</main></body></html>")


def view(request, host, *, now, resolve, registered_open):
    """Resolve an authorized projection. These callbacks belong to the trusted native adapter."""
    if (not isinstance(request,Request) or not _time(now) or now>=request.expires
            or not callable(resolve) or not callable(registered_open)):
        return {"content":[{"type":"text","text":UNAVAILABLE}]}
    review=resolve(request)
    if not isinstance(review,Review) or review.key!=request.key:
        return {"content":[{"type":"text","text":UNAVAILABLE}]}
    sections=_sections(review)
    summary="\n\n".join(title+"\n"+"\n".join("• "+value for value in values) for title,values in sections)
    output={"content":[{"type":"text","text":summary}]}
    if isinstance(host,Host) and host.native_handler_verified is True:
        exact="productbrain://review/"+"/".join((review.key.product,review.key.case,review.key.revision))
        candidate=registered_open(review.key)
        if type(candidate) is str and candidate==exact:
            # Host chrome only. The handler must reauthorize on every open.
            output["trusted_action"]={"label":"Open exact revision in ProductBrain","url":exact,"purpose":"inspect-only"}
    if _apps(host):
        output["resource"]={"uri":RESOURCE+request.request_id,"mimeType":MIME,"text":_html(sections),
            "_meta":{"ui":{"csp":{"connectDomains":[],"resourceDomains":[],"frameDomains":[],"baseUriDomains":[]},
                           "permissions":{}}}}
    return output


def read_resource(resource, request, host, *, now, resolve):
    """No shared cache; every resource request rechecks the exact grant and authority epoch."""
    if not isinstance(request,Request) or type(resource) is not str or resource!=RESOURCE+request.request_id:
        return None
    return view(request,host,now=now,resolve=resolve,registered_open=lambda key:None).get("resource")
