"""Prepare one owner-reviewed private document from an exact current decision.

No path or document bytes are accepted from the renderer. A future native save
operation must consume the reviewed document in the same authenticated owner
session, after an explicit destination selection. No transfer or release.
"""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import stat
from uuid import uuid4

if __package__:
    from .approval_owner import ApprovalOwner
    from .approved_build_target import active_identity
    from .check_review_owner import CheckReviewOwner
    from .draft_store import _readonly
    from .evidence_api import _private_file
    from .evidence_store import EvidenceReader, MissingRevision
    from .local_approval_store import _exact, _hex, _metadata, _require
    from .investigation import pending as pending_investigation
    from .local_reviewed_contract import ReviewedSerializerUnavailable, reviewed_contract
    from .stakeholder_document import AUDIENCE_TITLES, KIND, DocumentBinding, Provenance, render_document
else:
    from approval_owner import ApprovalOwner
    from approved_build_target import active_identity
    from check_review_owner import CheckReviewOwner
    from draft_store import _readonly
    from evidence_api import _private_file
    from evidence_store import EvidenceReader, MissingRevision
    from local_approval_store import _exact, _hex, _metadata, _require
    from investigation import pending as pending_investigation
    from local_reviewed_contract import ReviewedSerializerUnavailable, reviewed_contract
    from stakeholder_document import AUDIENCE_TITLES, KIND, DocumentBinding, Provenance, render_document

_UNAVAILABLE={"state":"unavailable"}
_LIMIT=64*1024
_FIELDS={"product","case_id","draft","revision","receipt","baseline_receipt","baseline_version",
         "citation","audience","format","include_quote"}
_LOCATOR={"reference","start_line","end_line"}
_FILENAMES={"html":"ProductBrain-brief.html","markdown":"ProductBrain-brief.md",
            "engineering-markdown":"ProductBrain-checks.md","coding-agent-json":"ProductBrain-checks.json","qa-csv":"ProductBrain-checks.csv", "investigation-markdown":"ProductBrain-investigation.md"}
_FAILURES=(ValueError,TypeError,KeyError,OverflowError,RecursionError,OSError,sqlite3.Error,MissingRevision)


def _canonical(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode("utf-8")


def _document(owner,request,*,with_preview=False):
    _require(isinstance(owner,ApprovalOwner),"An authenticated owner is required.")
    _exact(request,_FIELDS)
    product,case,draft,receipt,baseline=(_hex(request[key]) for key in
        ("product","case_id","draft","receipt","baseline_receipt"))
    revision,version=request["revision"],request["baseline_version"]
    _require(type(revision) is int and type(version) is int and revision>0 and version>0,
             "Select an exact decision revision.")
    audience,fmt=request["audience"],request["format"]
    _require(audience in ("qa","engineering") and fmt in ("html","markdown")
             and type(request["include_quote"]) is bool,"Select a supported internal document.")
    citation=request["citation"]
    _exact(citation,_LOCATOR)
    checks=CheckReviewOwner(owner)
    accepted=checks._resolve(product,case)
    identity=active_identity(accepted)
    _require(identity[:5]==(owner.workspace_binding,product,case,baseline,version),"Decision is not current.")
    selection=accepted["selection"]
    basis=selection["basis"]
    meta=selection["metadata"]
    _metadata(meta)
    _require((basis["draft"],basis["draft_revision"],basis["draft_receipt"])==(draft,revision,receipt),
             "Select the exact approved saved case.")
    pins=basis["pins"]
    _require(len(pins)==1 and {key:pins[0][key] for key in _LOCATOR}==citation,
             "This document requires one exact reviewed source; multiple pins are not supported.")
    locators=[citation]
    _require(owner._basis(product,case,locators)==basis,"The ordinary saved revision changed.")
    pin=pins[0]
    with closing(_readonly(_private_file(owner.root,"evidence-v1.sqlite3"))) as db:
        passage=EvidenceReader(db).passage(product,citation["reference"],citation["start_line"],citation["end_line"])
    _require(passage["source_id"]==pin["source_id"] and sha256(passage["raw"]).hexdigest()==pin["digest"],
             "The exact original source could not be verified.")
    rows=[]
    def row(kind,wording,protected=False,source=False):
        rows.append({"id":f"row-{len(rows)+1}","kind":kind,"wording":wording,"required":True,
                     "protected":protected,"sources":[citation["reference"]] if source else []})
    row("case","Recorded owner intent: "+basis["draft_case"]["name"])
    for index,group in enumerate(meta["conditions"],1):
        for field,value in sorted(group.items()):
            row("case",f"Applicable condition (alternative {index}, {field}): {value}")
    row("case","Intended outcome: "+meta["outcome"])
    for key,label,kind in (("protections","Protected existing behavior","qualifier"),
                          ("exclusions","Explicit exclusion","qualifier"),
                          ("questions","Unresolved question","open-question")):
        disclosure=meta[key]
        if disclosure["state"]=="recorded":
            for item in disclosure["items"]:
                row(kind,label+": "+item,protected=key=="protections")
        else:
            state="Not established" if disclosure["state"]=="unknown" else "Explicitly none recorded by owner"
            row(kind,label+": "+state)
    end=meta["effective_end"]
    end_label=end["at"] if end["state"]=="at" else ("Open ended" if end["state"]=="open" else "Unknown")
    row("qualifier",f"Effective from {meta['effective_from']}; effective end: {end_label}.")
    row("qualifier",f"Owner-approved decision version {version}; receipt {baseline}.")
    row("qualifier","Linked source is the reviewed context, not necessarily verbatim support for each owner-recorded outcome.",source=True)
    row("qualifier","Implementation, build observations, fulfillment of protected behavior, other customer outcomes and release are unverified.")
    preview=_canonical({"audience":audience,"scope":{"product":product,"cohort":case,"revision":str(revision),
                        "excluded":[]},"records":rows,"omittedOptional":0})
    binding=DocumentBinding(product,case,str(revision),baseline,str(version),"private-owner",audience,
                            identity[5],"local-artifact-v1",owner.session,sha256(preview).hexdigest())
    start,end=citation["start_line"],citation["end_line"]
    range_label="Entire source" if start is None else f"Lines {start}–{end}"
    quote=passage["raw"].decode("utf-8") if request["include_quote"] else ""
    provenance=Provenance(citation["reference"],passage["caption"],
                          f"{range_label}; exact revision {citation['reference']}; passage SHA-256 {pin['digest']}",quote)
    rendered=render_document(preview,binding,provenance=(provenance,))
    content=rendered.html if fmt=="html" else rendered.markdown
    _require(len(content)<=_LIMIT,"The exact document exceeds the local export budget.")
    _require(active_identity(checks._resolve(product,case))==identity and owner._basis(product,case,locators)==basis,
             "The selected approval or evidence changed during rendering.")
    display={"title":AUDIENCE_TITLES[audience],"rows":[{"kind":KIND[item["kind"]],"wording":item["wording"],
                "protected":item["protected"],"source":bool(item["sources"])} for item in rows],
             "provenance":{"label":provenance.label,"locator":provenance.locator,"excerpt":provenance.excerpt}}
    return (content,rendered.markdown,display) if with_preview else content


def _investigation_document(owner,request,*,with_preview=False):
    # Exact current saved draft + retained never-claimed packet; no renderer
    # document bytes, recipient, agent credentials, approval or send operation.
    _exact(request,{"kind","format","audience","product","draft","case","revision","receipt","id","packet_receipt"})
    _require(request["format"]=="investigation-markdown" and request["audience"]=="private-owner",
             "Only an unsent private local investigation may be exported.")
    scope={k:request[k] for k in ("product","draft","case","revision","receipt")}
    result=pending_investigation(owner.root,{**scope,"scope":"pending-investigation","request":uuid4().hex,"id":request["id"]})
    packet=result.get("packet",{})
    _require(result.get("state")=="pending_investigation" and packet.get("state")=="current"
             and packet.get("receipt")==request["packet_receipt"],"The current retained packet changed.")
    content=packet["packet"].encode("utf-8")
    _require(sha256(content).hexdigest()==packet["packet_sha256"],"The retained packet digest changed.")
    return (content,content,{"title":"Private local investigation"}) if with_preview else content


def _render(owner,request,*,with_preview=False):
    if type(request) is dict and request.get("kind")=="pending_investigation":
        return _investigation_document(owner,request,with_preview=with_preview)
    if type(request) is dict and request.get("kind")=="reviewed_check_contract":
        return reviewed_contract(owner,request,with_preview=with_preview)
    return _document(owner,request,with_preview=with_preview) if with_preview else _document(owner,request)


class LocalArtifactDocument:
    """Session-bound, one-use document review. Only owner dispatcher may call."""
    def __init__(self,owner):
        _require(isinstance(owner,ApprovalOwner),"An authenticated owner is required.")
        self.owner=owner
        self._pending=None

    def prepare(self,request):
        self._pending=None
        try:
            request=json.loads(_canonical(request))
            content,review,display=_render(self.owner,request,with_preview=True)
            ticket=uuid4().hex
            digest=sha256(content).hexdigest()
            result={"state":"document_preview","ticket":ticket,"digest":digest,"format":request["format"],
                    "audience":request["audience"],"document":content.decode("utf-8"),
                    "preview_text":review.decode("utf-8"),"display":display}
            _require(len(_canonical(result))<=220*1024,"The exact preview exceeds the local reply budget.")
            self._pending=(ticket,request,digest)
            return result
        except ReviewedSerializerUnavailable as error:
            return {"state":"serializer_unavailable","format":error.format,"reason":error.reason}
        except _FAILURES:
            return dict(_UNAVAILABLE)

    def cancel(self,request):
        try:
            _exact(request,{"ticket"})
            ticket=_hex(request["ticket"])
            if self._pending and self._pending[0]==ticket:
                self._pending=None
            return {"state":"cancelled"}
        except _FAILURES:
            return dict(_UNAVAILABLE)

    def _consume_review(self,request):
        """Return exact reviewed bytes once to trusted native save adapter only."""
        pending,self._pending=self._pending,None
        try:
            _exact(request,{"ticket","digest","choice","format"})
            _require(pending is not None and request["choice"]=="save_reviewed_copy"
                     and (_hex(request["ticket"]),_hex(request["digest"],64),request["format"])==(pending[0],pending[2],pending[1]["format"]),
                     "Review this exact private document before saving.")
            content=_render(self.owner,pending[1])
            _require(sha256(content).hexdigest()==pending[2],"The reviewed document changed.")
            return pending[1],content
        except _FAILURES:
            return None


    def save_reviewed(self,confirmation,destination):
        """Only the native folder chooser may supply destination identity.

        Do not expose this operation to generic renderer dispatch. The native
        selection is a single private, existing directory. No overwrite,
        arbitrary basename, workspace write, or automatic recipient transfer.
        """
        consumed=self._consume_review(confirmation)
        if consumed is None:
            return dict(_UNAVAILABLE)
        request,content=consumed
        fd=None
        temporary=None
        identity=None
        published=False
        digest=sha256(content).hexdigest()
        filename=_FILENAMES[request["format"]]
        try:
            _exact(destination,{"path","device","inode"})
            _require(type(destination["path"]) is str and type(destination["device"]) is int
                     and type(destination["inode"]) is int,"A native folder selection is required.")
            parent=Path(destination["path"])
            workspace=self.owner.root.resolve(strict=True)
            _require(parent.is_absolute() and parent.resolve(strict=True)==parent
                     and parent!=workspace and workspace not in parent.parents,"Choose a private folder outside the workspace.")
            fd=os.open(parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
            def exact_parent():
                opened=os.fstat(fd)
                named=parent.lstat()
                expected=(destination["device"],destination["inode"])
                return (parent.resolve(strict=True)==parent
                        and (opened.st_dev,opened.st_ino)==(named.st_dev,named.st_ino)==expected
                        and all(stat.S_ISDIR(info.st_mode) and info.st_uid==os.geteuid()
                                and stat.S_IMODE(info.st_mode)==0o700 for info in (opened,named)))
            _require(exact_parent(),"The selected private folder changed or is not owner-only.")
            temporary=".productbrain-document-"+uuid4().hex
            out=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,
                        0o600,dir_fd=fd)
            with os.fdopen(out,"wb") as stream:
                info=os.fstat(stream.fileno())
                identity=(info.st_dev,info.st_ino)
                _require(stat.S_ISREG(info.st_mode) and stat.S_IMODE(info.st_mode)==0o600
                         and info.st_uid==os.geteuid() and info.st_nlink==1,"The private temporary file changed.")
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            _require(_render(self.owner,request)==content and exact_parent(),"Review or selected folder changed before save.")
            info=os.stat(temporary,dir_fd=fd,follow_symlinks=False)
            _require((info.st_dev,info.st_ino)==identity and info.st_size==len(content) and info.st_nlink==1
                     and info.st_uid==os.geteuid() and stat.S_IMODE(info.st_mode)==0o600,"The private temporary file changed.")
            check_fd=os.open(temporary,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=fd)
            with os.fdopen(check_fd,"rb") as stream:
                opened=os.fstat(stream.fileno())
                _require((opened.st_dev,opened.st_ino)==identity and opened.st_nlink==1
                         and stream.read(_LIMIT+1)==content,"The exact reviewed bytes changed before saving.")
            _require(exact_parent(),"The selected directory changed before publication.")
            os.link(temporary,filename,src_dir_fd=fd,dst_dir_fd=fd,follow_symlinks=False)
            published=True
            linked=os.stat(filename,dir_fd=fd,follow_symlinks=False)
            _require((linked.st_dev,linked.st_ino)==identity and linked.st_nlink==2,
                     "The local copy could not be confirmed.")
            os.unlink(temporary,dir_fd=fd)
            temporary=None
            os.fsync(fd)
            final=os.stat(filename,dir_fd=fd,follow_symlinks=False)
            _require(exact_parent() and (final.st_dev,final.st_ino)==identity and final.st_nlink==1
                     and final.st_size==len(content) and stat.S_IMODE(final.st_mode)==0o600,
                     "The local copy could not be confirmed.")
            return {"state":"saved_private_copy","filename":filename,"digest":digest}
        except _FAILURES:
            return {"state":"write_unconfirmed","filename":filename,"digest":digest} if published else dict(_UNAVAILABLE)
        finally:
            if fd is not None:
                try:
                    if temporary is not None and identity is not None:
                        info=os.stat(temporary,dir_fd=fd,follow_symlinks=False)
                        if (info.st_dev,info.st_ino)==identity:
                            os.unlink(temporary,dir_fd=fd)
                            os.fsync(fd)
                except OSError:
                    # A published copy remains private; never remove a foreign
                    # file or claim the save failed after a successful link.
                    pass
                finally:
                    os.close(fd)
