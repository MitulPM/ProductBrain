"""Rehearse only fabricated Git/ref/package state in new temporary repositories."""
import argparse
from dataclasses import dataclass, replace
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

BASE_BYTES = b"ProductBrain synthetic prior package; not an installer\n"
NEXT_BYTES = b"ProductBrain synthetic candidate package; not an installer\n"
SYNTHETIC_TAG = "rehearsal-v0.0.0"
REQUIRED = {"fixture-content", "fixture-notes"}


class Withhold(Exception):
    pass


@dataclass(frozen=True)
class Receipt:
    commit: str
    tree: str
    # Receipts from this script are deliberately unsigned and synthetic.
    checks: frozenset[str]


def verify(candidate, receipt, tag, expected_hash, artifact, *, occupied=False, target=None, annotated=False):
    if occupied:
        raise Withhold("version-reused")
    if tag != SYNTHETIC_TAG:
        raise Withhold("wrong-tag")
    if (candidate.commit,candidate.tree)!=(receipt.commit,receipt.tree):
        raise Withhold("changed-candidate")
    if receipt.checks!=REQUIRED:
        raise Withhold("missing-check")
    if sha256(artifact).hexdigest()!=expected_hash:
        raise Withhold("hash-mismatch")
    if target is not None and (target!=candidate.commit or not annotated):
        raise Withhold("wrong-tag-object")


class LocalFixture:
    """The network and external Git config are excluded; no callers pass paths or refs."""
    def __init__(self, root):
        self.root = root
        self.env = {
            "PATH":"/usr/bin:/bin","HOME":str(root),"XDG_CONFIG_HOME":str(root),
            "GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":"/dev/null",
            "GIT_ALLOW_PROTOCOL":"file","GIT_TERMINAL_PROMPT":"0","LC_ALL":"C",
            "GIT_AUTHOR_NAME":"Synthetic runner","GIT_AUTHOR_EMAIL":"runner@example.invalid",
            "GIT_COMMITTER_NAME":"Synthetic runner","GIT_COMMITTER_EMAIL":"runner@example.invalid",
            "GIT_AUTHOR_DATE":"2000-01-01T00:00:00+00:00","GIT_COMMITTER_DATE":"2000-01-01T00:00:00+00:00",
        }
        self.remote = root/"disposable.git"
        self.source = root/"source"
        self.ci = root/"ci"
        self.download = root/"download"

    def git(self,path,*args,raw=False,check=True):
        resolved=path.resolve()
        if not resolved.is_relative_to(self.root):
            raise Withhold("outside-fixture")
        result=subprocess.run(["git","-c","core.hooksPath=/dev/null","-c","commit.gpgSign=false",
                               "-c","tag.gpgSign=false","-c","protocol.file.allow=always",*args],
                              cwd=path,env=self.env,check=check,timeout=10,capture_output=True)
        if not check:
            return result.returncode
        return result.stdout if raw else result.stdout.decode().strip()

    def clone(self,destination):
        self.git(self.root,"clone","--quiet","--no-local",str(self.remote),str(destination))

    def state(self,path,revision="HEAD"):
        return Receipt(self.git(path,"rev-parse",revision),self.git(path,"rev-parse",revision+"^{tree}"),frozenset())

    def stage(self,path,*names):
        self.git(path,"add","--",*names)
        self.git(path,"commit","--quiet","-m","Synthetic release rehearsal")


def exercise():
    with TemporaryDirectory(prefix="pb-release-fixture-") as dirname:
        root=Path(dirname).resolve()
        fixture=LocalFixture(root)
        fixture.git(root,"init","--quiet","--bare","--initial-branch=rehearsal-line",str(fixture.remote))
        fixture.clone(fixture.source)
        git=fixture.git
        src, bare = fixture.source, fixture.remote
        (src/"fixture-package.txt").write_bytes(BASE_BYTES)
        (src/"fixture-notes.txt").write_text("Synthetic baseline.\n",encoding="utf-8")
        fixture.stage(src,"fixture-package.txt","fixture-notes.txt")
        previous=fixture.state(src)
        git(src,"tag","-a","prior-fixture","-m","Synthetic earlier release")
        # Push is confined to bare file repo created in this same temp directory.
        git(src,"push","--quiet",str(bare),"HEAD:refs/heads/rehearsal-line","refs/tags/prior-fixture")
        (src/"fixture-package.txt").write_bytes(NEXT_BYTES)
        (src/"fixture-notes.txt").write_text("Synthetic candidate. Rollback: restore the separate prior snapshot.\n",encoding="utf-8")
        fixture.stage(src,"fixture-package.txt","fixture-notes.txt")
        candidate=fixture.state(src)
        git(src,"push","--quiet",str(bare),"HEAD:refs/heads/candidate-fixture")
        fixture.clone(fixture.ci)
        ci=fixture.ci
        git(ci,"checkout","--quiet","--detach","origin/candidate-fixture")
        ci_state=fixture.state(ci)
        checks=set()
        artifact=(ci/"fixture-package.txt").read_bytes()
        if artifact==NEXT_BYTES:
            checks.add("fixture-content")
        if (ci/"fixture-notes.txt").read_text(encoding="utf-8").startswith("Synthetic candidate. Rollback:"):
            checks.add("fixture-notes")
        receipt=replace(ci_state,checks=frozenset(checks))
        digest=sha256(artifact).hexdigest()
        before=fixture.state(bare,"refs/heads/rehearsal-line")
        if before!=previous or git(ci,"rev-list","--parents","-n","1","HEAD").split()[1:]!=[previous.commit]:
            raise Withhold("not-one-linear-parent")

        failures={}
        for name, changes in [
            ("missing-check",{"receipt":replace(receipt,checks=frozenset({"fixture-content"}))}),
            ("changed-candidate",{"receipt":replace(receipt,tree=previous.tree)}),
            ("version-reused",{"occupied":True}),
            ("wrong-tag",{"tag":"wrong-fixture"}),
            ("hash-mismatch",{"artifact":artifact+b"changed"}),
            ("wrong-tag-object",{"target":previous.commit,"annotated":True}),
            ("lightweight-tag-object",{"target":candidate.commit,"annotated":False}),
        ]:
            args=dict(candidate=candidate,receipt=receipt,tag=SYNTHETIC_TAG,expected_hash=digest,artifact=artifact)
            args.update(changes)
            try:
                verify(**args)
            except Withhold as exc:
                expected="wrong-tag-object" if name=="lightweight-tag-object" else name
                failures[name]=str(exc)==expected and fixture.state(bare,"refs/heads/rehearsal-line")==previous
            else:
                failures[name]=False

        occupied=git(bare,"show-ref","--verify","--quiet","refs/tags/"+SYNTHETIC_TAG,check=False)==0
        verify(candidate,receipt,SYNTHETIC_TAG,digest,artifact,occupied=occupied)
        git(src,"checkout","--quiet","rehearsal-line")
        git(src,"reset","--hard",previous.commit)
        git(src,"merge","--quiet","--ff-only",candidate.commit)
        linear=fixture.state(src)==candidate
        git(src,"tag","-a",SYNTHETIC_TAG,"-m","Synthetic rehearsal candidate",candidate.commit)
        git(src,"push","--quiet",str(bare),"HEAD:refs/heads/rehearsal-line","refs/tags/"+SYNTHETIC_TAG)

        fixture.clone(fixture.download)
        fresh=fixture.download
        tagged=fixture.state(fresh,"refs/tags/"+SYNTHETIC_TAG+"^{commit}")
        tagged_kind=git(fresh,"cat-file","-t","refs/tags/"+SYNTHETIC_TAG)
        downloaded=git(fresh,"show",SYNTHETIC_TAG+":fixture-package.txt",raw=True)
        verify(candidate,receipt,SYNTHETIC_TAG,digest,downloaded,target=tagged.commit,annotated=tagged_kind=="tag")
        reuse_found=git(bare,"show-ref","--verify","--quiet","refs/tags/"+SYNTHETIC_TAG,check=False)==0
        try:
            verify(candidate,receipt,SYNTHETIC_TAG,digest,downloaded,occupied=reuse_found)
        except Withhold as exc:
            failures["version-reused"] &= str(exc)=="version-reused"
        else:
            failures["version-reused"]=False
        prior_bytes=git(fresh,"show","prior-fixture:fixture-package.txt",raw=True)
        git(fresh,"revert","--no-edit",candidate.commit)
        reverted=fixture.state(fresh)
        rollback=(reverted.tree==previous.tree and prior_bytes==BASE_BYTES
                  and (fresh/"fixture-package.txt").read_bytes()==prior_bytes)
        refs_untouched=(fixture.state(bare,"refs/heads/rehearsal-line")==candidate
                        and fixture.state(bare,"refs/tags/prior-fixture^{commit}")==previous)
        report={"rehearsal_only":True,"candidate_commit":candidate.commit,"candidate_tree":candidate.tree,
                "candidate_fixture_sha256":digest,"prior_fixture_commit":previous.commit,
                "prior_fixture_tree":previous.tree,"prior_fixture_sha256":sha256(prior_bytes).hexdigest(),
                "linear":linear,"fresh_exact_download":tagged==candidate and downloaded==NEXT_BYTES,
                "annotated":tagged_kind=="tag","fixture_rollback":rollback,"prior_ref_preserved":refs_untouched,
                "withheld":failures}
    report["discarded"]=not root.exists()
    return report


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    result=exercise()
    print(json.dumps(result, indent=2))
    gates=("linear","fresh_exact_download","annotated","fixture_rollback","prior_ref_preserved","discarded")
    return 0 if all(result[key] for key in gates) and all(result["withheld"].values()) else 1


if __name__=="__main__":
    raise SystemExit(main())
