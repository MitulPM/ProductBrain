"""Fail-closed continuation fence for explicitly independent native witnesses.

Not a general process or host observer. Only the ordinary qualification driver's
own child tree, exact private incumbent roots, and known disposable siblings.
"""
from contextlib import contextmanager
import ctypes
from hashlib import sha256
import os
from pathlib import Path
import stat
import subprocess
import time


class IsolationUnverified(RuntimeError):
    pass


# Only separately rooted independent witnesses. Shared baseline and project
# skill setup may not use this continuation fence.
PREFIXES={"stable-case-edit":("pbc-","pbd-"), "exact-reader-error-return":("pbe-",),
          "managed-workspace-profiles":("pbf-",), "historical-import":("pbi-",),
          "local-lifecycle":("pbl-",), "serializer-recovery":("pbs-",),
          "scoped-temporal-history":("pbt-",), "fixed-case-matrix":("pbx-",),
          "feature-approved-retrieval":("pbv-",)}
MAX_ENTRIES=1024
MAX_BYTES=128*1024*1024


def private_root(path):
    info=path.lstat()
    if (path.resolve(strict=True)!=path or not stat.S_ISDIR(info.st_mode)
            or info.st_uid!=os.geteuid()):
        raise IsolationUnverified("Incumbent root is not a canonical owned directory.")
    return info


def node_identity(info):
    # atime can change on a read; all other identity, ownership, mode and
    # modification metadata must remain exact.
    return (info.st_dev,info.st_ino,info.st_mode,info.st_uid,info.st_gid,
            info.st_nlink,info.st_size,info.st_mtime_ns,info.st_ctime_ns)


def incumbent_snapshot(cwd):
    cwd=Path(cwd)
    private_root(cwd)
    data=cwd/"data";config=cwd/"config";runtime=cwd/"run"
    for path,var in ((data,"XDG_DATA_HOME"),(config,"XDG_CONFIG_HOME"),(runtime,"XDG_RUNTIME_DIR")):
        private_root(path)
        if os.environ.get(var)!=str(path):
            raise IsolationUnverified("Incumbent profile no longer matches the ordinary lane.")
    app=data/"org.productbrain.desktop"
    workspace=app/"workspace-v1"
    startup=config/"autostart"
    owner_runtime=runtime/"productbrain"
    for path in (app,workspace,startup,owner_runtime):
        private_root(path)
    if ((workspace/".productbrain.owner.json").exists() or
            (workspace/".productbrain.owner.json").is_symlink() or any(owner_runtime.iterdir())):
        raise IsolationUnverified("Incumbent still exposes an active owner or endpoint.")
    if (data/".productbrain-draft-smoke").exists() or (data/".productbrain-draft-smoke").is_symlink():
        raise IsolationUnverified("Incumbent unexpectedly became a fixture.")
    records={}
    remaining=MAX_BYTES
    pending=[app,startup,owner_runtime]
    while pending:
        path=pending.pop()
        if len(records)>=MAX_ENTRIES:
            raise IsolationUnverified("Incumbent inventory exceeded the safe bound.")
        info=path.lstat();identity=node_identity(info)
        if info.st_uid!=os.geteuid() or path.is_symlink():
            raise IsolationUnverified("Incumbent inventory is not private and regular.")
        if stat.S_ISDIR(info.st_mode):
            records[path.relative_to(cwd).as_posix()]=(identity,None)
            pending.extend(sorted(path.iterdir(),reverse=True))
        elif stat.S_ISREG(info.st_mode) and info.st_nlink==1 and info.st_size<=remaining:
            fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC)
            try:
                if node_identity(os.fstat(fd))!=identity:
                    raise IsolationUnverified("Incumbent file changed during inspection.")
                digest=sha256();size=0
                with os.fdopen(fd,"rb",closefd=False) as stream:
                    while chunk:=stream.read(65536):
                        size+=len(chunk)
                        if size>info.st_size:
                            raise IsolationUnverified("Incumbent file grew during inspection.")
                        digest.update(chunk)
                if size!=info.st_size or node_identity(os.fstat(fd))!=identity:
                    raise IsolationUnverified("Incumbent file changed during inspection.")
            finally:
                os.close(fd)
            if node_identity(path.lstat())!=identity:
                raise IsolationUnverified("Incumbent path changed during inspection.")
            remaining-=size
            records[path.relative_to(cwd).as_posix()]=(identity,digest.digest())
        else:
            raise IsolationUnverified("Incumbent inventory is unsupported or exceeds safe byte bound.")
    # All directory identities must also be stable across the traversal.
    for key,(identity,digest) in records.items():
        if node_identity((cwd/key).lstat())!=identity:
            raise IsolationUnverified("Incumbent inventory changed during inspection.")
    return records


def sibling_inventory(cwd, phase):
    prefix=PREFIXES[phase]
    result={}
    for path in Path(cwd).parent.iterdir():
        if path.name.startswith(prefix):
            info=path.lstat()
            if info.st_uid!=os.geteuid() or not stat.S_ISDIR(info.st_mode):
                raise IsolationUnverified("Disposable phase sibling cannot be identified.")
            result[path.name]=node_identity(info)
    return result


def no_product_window():
    result=subprocess.run(("/usr/bin/xdotool","search","--name","^ProductBrain$"),
                          text=True,capture_output=True,timeout=3)
    # xdotool search exit 1 with no output is no match; connection/other
    # errors, a matching owned window, or an unexpected return are unsafe.
    if result.returncode!=1 or result.stdout.strip() or result.stderr.strip():
        raise IsolationUnverified("ProductBrain window cleanup could not be established.")


def reap_children(seconds):
    until=time.monotonic()+seconds
    while True:
        try:
            pid,_=os.waitpid(-1,os.WNOHANG)
        except ChildProcessError:
            return
        if pid:
            continue
        if time.monotonic()>=until:
            raise IsolationUnverified("An owned phase child did not exit.")
        time.sleep(.05)


@contextmanager
def own_child_tree():
    """Adopt orphaned phase descendants, never enumerate or kill runner peers."""
    libc=ctypes.CDLL(None,use_errno=True)
    before=ctypes.c_int()
    # Linux PR_GET_CHILD_SUBREAPER / PR_SET_CHILD_SUBREAPER
    if libc.prctl(37,ctypes.byref(before),0,0,0)!=0:
        raise IsolationUnverified("Phase child-reaping capability is unavailable.")
    reap_children(0)
    if libc.prctl(36,1,0,0,0)!=0:
        raise IsolationUnverified("Phase child-reaping capability is unavailable.")
    try:
        yield
    finally:
        # Give actual owned cleanup time to complete. Never kill a survivor to
        # manufacture success; a remaining child prevents continuation.
        try:
            reap_children(3)
        finally:
            if libc.prctl(36,before.value,0,0,0)!=0:
                raise IsolationUnverified("Phase child-reaping mode was not restored.")


@contextmanager
def independent_fence(cwd, phase):
    if phase not in PREFIXES:
        raise IsolationUnverified("Phase is not eligible for independent continuation.")
    if os.environ.get("GITHUB_ACTIONS")!="true" or os.geteuid()==0:
        raise IsolationUnverified("Independent continuation requires disposable hosted lane.")
    before=incumbent_snapshot(cwd)
    siblings=sibling_inventory(cwd,phase)
    no_product_window()
    try:
        with own_child_tree():
            yield
    finally:
        # These checks execute even when a native witness raises. Failure
        # supersedes the original test error and prevents any continuation.
        no_product_window()
        if sibling_inventory(cwd,phase)!=siblings:
            raise IsolationUnverified("Independent disposable phase was not cleaned.")
        if incumbent_snapshot(cwd)!=before:
            raise IsolationUnverified("Independent phase mutated the incumbent profile.")


class IndependentFailures:
    def __init__(self, handled, unsupported):
        self.handled=handled
        self.unsupported=unsupported
        self.failures=[]

    def run(self, phase, fence, action):
        # Catch known native witness failures *inside* the fence. Exceptions
        # from the fence itself and unknown test errors are never aggregated.
        with fence():
            try:
                action()
            except self.handled as error:
                self.failures.append((phase,77 if isinstance(error,self.unsupported) else 1))
                print(f"Native independent phase failed: {phase}: {error}",flush=True)
        return not any(name==phase for name,_ in self.failures)

    def status(self):
        if self.failures:
            print("Native independent phase failures: "+",".join(name for name,_ in self.failures),flush=True)
            return 1 if any(status==1 for _,status in self.failures) else 77
        return 0
