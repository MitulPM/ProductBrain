"""Opt-in hosted preview only. QEMU guest S3, not runner/physical sleep."""
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import resource
import shutil
import socket
import signal
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time

# Script invocation and isolated source-test loader use different import roots.
try:
    from broker_dispatch_control import STAGES as BROKER_STAGES, SERVICE_STAGES as BROKER_SERVICE_STAGES
except ModuleNotFoundError:
    from scripts.b1_guest_suspend.broker_dispatch_control import STAGES as BROKER_STAGES, SERVICE_STAGES as BROKER_SERVICE_STAGES

# Outer guest wrapper diagnostics, separate from the broker's own stages.
BROKER_STAGES=frozenset(BROKER_STAGES)|{"wrapper_timeout","wrapper_empty","wrapper_malformed",
                                      "wrapper_oversized","wrapper_nonzero","wrapper_launch"}

try:
    from tracefs_calibration import STAGES as TRACEFS_STAGES
except ModuleNotFoundError:
    from scripts.b1_guest_suspend.tracefs_calibration import STAGES as TRACEFS_STAGES

try:
    from packaged_guest import CONTROL_STAGES as PACKAGED_STAGES, WRAPPER_STAGES as PACKAGED_WRAPPER_STAGES, FIXTURE_STAGES as PACKAGED_FIXTURE_STAGES
except ModuleNotFoundError:
    from scripts.b1_guest_suspend.packaged_guest import CONTROL_STAGES as PACKAGED_STAGES, WRAPPER_STAGES as PACKAGED_WRAPPER_STAGES, FIXTURE_STAGES as PACKAGED_FIXTURE_STAGES

try:
    from broker_fd_causality import STAGES as FD_CAUSALITY_STAGES
except ModuleNotFoundError:
    from scripts.b1_guest_suspend.broker_fd_causality import STAGES as FD_CAUSALITY_STAGES
FD_CAUSALITY_STAGES=FD_CAUSALITY_STAGES|{"prior_controls","timeout"}

ROOT=Path(__file__).resolve().parents[2]
IMAGE_RELEASE="https://cloud-images.ubuntu.com/releases/noble/release-20261213/"
IMAGE_NAME="ubuntu-24.04-server-cloudimg-amd64.img"
IMAGE_MANIFEST="ubuntu-24.04-server-cloudimg-amd64.manifest"
SIGNER="D2EB44626FDDC30B513D5BB71A5D6C4C7DB87C81"
HEAD_BRANCH="feat/ordinary-product-understanding"
SERIAL="ProductBrain-B1-Suspend-Guest ds=nocloud"
QMP_METHODS=frozenset({"qmp_capabilities","query-current-machine","query-status","system_wakeup"})
MAX_SERIAL=2*1024*1024
MAX_PAYLOAD=3*1024*1024
# Only this intentionally NIC-less disposable guest needs its networkd
# wait service masked at runtime. Never mask any host or other guest unit.
GUEST_UNITS=("systemd-networkd-wait-online.service","network-online.target","cloud-config.service",
             "multi-user.target","time-sync.target","rc-local.service","cloud-final.service","snapd.seeded.service","pb-suspend-fixture.service")
GUEST_STAGES=(30,120,180)
GUEST_UNIT_STATES=("active","inactive","activating","deactivating","failed","unknown")
OFFLINE_BOOTCMD=(
    'set -eu; [ "$(id -u)" = 0 ]; '
    '[ "$(cat /sys/class/dmi/id/product_serial)" = "ProductBrain-B1-Suspend-Guest ds=nocloud" ]; '
    '[ "$(ls -1 /sys/class/net)" = lo ]; '
    'if timeout 10 /usr/bin/systemctl --runtime mask systemd-networkd-wait-online.service >/dev/null 2>&1 '
    '&& timeout 5 /usr/bin/systemctl --no-block stop systemd-networkd-wait-online.service >/dev/null 2>&1; '
    'then printf "%s\\n" "PB_B1_BOOT OFFLINE_WAIT_MASKED" > /dev/ttyS0; '
    'else printf "%s\\n" "PB_B1_BOOT OFFLINE_WAIT_HELD" > /dev/ttyS0; fi; '
    '(previous=0; for stage in 30 120 180; do sleep "$((stage-previous))"; previous=$stage; '
    'i=0; for unit in '+' '.join(GUEST_UNITS)+'; do '
    'state=$(timeout 3 /usr/bin/systemctl show -p ActiveState --value "$unit" 2>/dev/null) || state=unknown; '
    'case "$state" in active|inactive|activating|deactivating|failed) ;; *) state=unknown;; esac; '
    'printf "PB_B1_BOOT UNIT_%s_%s_%s\\n" "$stage" "$i" "$state" > /dev/ttyS0; i=$((i+1)); done; done) '
    '</dev/null >/dev/null 2>&1 &'
)
SOURCE_STAGES=("imports_done","policy_wait","policy_half","policy_ready","selected_source_begin",
               "selected_source_ready","worker_spawn","worker_ready","sleep_cycle_enter")
SLEEP_PHASES=("calibration","fixture","combined")
SLEEP_STAGES=("preparing_true","preparing_false","preparing_unknown","can_yes","can_no","can_challenge","can_na","can_unknown",
              "inhibitor","subscribed","request_sent","reply","signal_sleep","before_ok","inhibitor_closed",
              "signal_wake","after_ok","callback_failed","request_failed","timeout",
              "error_no_reply","error_access_denied","error_in_progress","error_not_supported","error_other")
def gio_suffix(gio):
    if gio is None:return ""
    if __package__:
        from .native_logind_transport import canonical, manifest
    else:
        from native_logind_transport import canonical, manifest
    require(type(gio) is tuple and (len(gio)==2 or len(gio)==3 and gio[2] is True),"native GIO mode")
    row,expected=gio[:2]
    require(manifest(canonical(row),expected)==row,"native GIO manifest")
    return (" gio-delay " if len(gio)==3 else " gio ")+" ".join((expected,row["candidate"],row["tree"],row["source_sha256"],row["binary_sha256"]))


def startup_media_suffix(media):
    if media is None:return ""
    row,expected,_,lock_sha=media
    if __package__:
        from .protected_recipient_root import canonical,manifest
    else:
        from protected_recipient_root import canonical,manifest
    require(manifest(canonical(row),expected)==row and re.fullmatch(r"[0-9a-f]{64}",lock_sha),"startup media manifest")
    return " startup-media "+" ".join((expected,row["candidate"],row["tree"],row["run"],row["attempt"],lock_sha))


def fixture_bootcmd(source_hash,packaged_hash=None,ordinary=False,gio=None,media=None):
    require(re.fullmatch(r"[0-9a-f]{64}",source_hash) is not None,"invalid fixture manifest digest")
    require(packaged_hash is None or re.fullmatch(r"[0-9a-f]{64}",packaged_hash) is not None,"invalid packaged manifest digest")
    require(type(ordinary) is bool and (not ordinary or packaged_hash is not None),"ordinary proof requires exact package")
    extra=("" if packaged_hash is None else " "+packaged_hash+(" ordinary" if ordinary else ""))+gio_suffix(gio)+startup_media_suffix(media)
    # Bootcmd runs before write_files, so enqueue instead of waiting for an
    # ordered transient service. Cloud-config completes after init/write_files.
    # The guest identity and NIC checks precede all state change, and a private
    # runtime latch prevents a second admission even after the service exits.
    return (
        'set -eu; [ "$(id -u)" = 0 ]; '
        '[ "$(cat /sys/class/dmi/id/product_serial)" = "ProductBrain-B1-Suspend-Guest ds=nocloud" ]; '
        '[ "$(ls -1 /sys/class/net)" = lo ]; '
        'if mkdir -m 700 /run/pb-suspend-fixture-once && '
        'timeout 10 /usr/bin/systemd-run --no-block --unit=pb-suspend-fixture '
        '--property="After=cloud-config.service systemd-logind.service dbus.service" '
        '--property="Requires=cloud-config.service systemd-logind.service dbus.service" '
        '--property=Type=exec --property=Restart=no --property=StandardOutput=tty '
        '--property=TTYPath=/dev/ttyS0 --property=StandardError=null '
        '/usr/bin/python3 /run/pb-suspend-preview/guest.py '+source_hash+extra+' >/dev/null 2>&1; '
        'then printf "%s\\n" "PB_B1_BOOT FIXTURE_UNIT_QUEUED" > /dev/ttyS0; '
        'else printf "%s\\n" "PB_B1_BOOT FIXTURE_UNIT_HELD" > /dev/ttyS0; exit 1; fi'
    )


DEFERRED_STAGES=frozenset({'prior_controls','timeout','launch','output','cleanup','unknown'})

try:
    from protected_stock_actuator import STAGES as STOCK_STAGES,MOUNT_DIAG_CAP,MOUNT_DIAG_PREFIX,validate_mount_projection
    from protected_startup_media_guest import STAGES as MEDIA_STAGES
except ModuleNotFoundError:
    from scripts.b1_guest_suspend.protected_stock_actuator import STAGES as STOCK_STAGES,MOUNT_DIAG_CAP,MOUNT_DIAG_PREFIX,validate_mount_projection
    from scripts.b1_guest_suspend.protected_startup_media_guest import STAGES as MEDIA_STAGES

BOOT_MARKERS={
    **{f"stock_stage_{stage}":f"PB_B1_BOOT STOCK_ACTUATOR_HELD_STAGE_{stage.upper()}".encode("ascii") for stage in STOCK_STAGES},
    "stock_actuator_pass":b"PB_B1_BOOT STOCK_ACTUATOR_PASS","stock_actuator_held":b"PB_B1_BOOT STOCK_ACTUATOR_HELD",
    **{f'deferred_stage_{stage}':f'PB_B1_BOOT DEFERRED_CONTROL_HELD_STAGE_{stage.upper()}'.encode('ascii') for stage in DEFERRED_STAGES},
    'deferred_pass':b'PB_B1_BOOT DEFERRED_CONTROL_PASS','deferred_held':b'PB_B1_BOOT DEFERRED_CONTROL_HELD',
    **{f"fd_causality_stage_{stage}":f"PB_B1_BOOT FD_CAUSALITY_HELD_STAGE_{stage.upper()}".encode("ascii")
       for stage in FD_CAUSALITY_STAGES},
    "fd_causality_pass":b"PB_B1_BOOT FD_CAUSALITY_PASS","fd_causality_held":b"PB_B1_BOOT FD_CAUSALITY_HELD",
    **{f"source_fixture_{stage}":f"PB_B1_BOOT SOURCE_FIXTURE_STAGE_{stage.upper()}".encode("ascii")
       for stage in SOURCE_STAGES},
    **{f"packaged_control_{stage}":f"PB_B1_BOOT PACKAGED_CONTROL_HELD_STAGE_{stage.upper()}".encode("ascii")
       for stage in PACKAGED_STAGES},
    **{f"packaged_wrapper_{stage}":f"PB_B1_BOOT PACKAGED_WRAPPER_STAGE_{stage.upper()}".encode("ascii")
       for stage in PACKAGED_WRAPPER_STAGES},
    **{f"packaged_fixture_{stage}":f"PB_B1_BOOT PACKAGED_FIXTURE_STAGE_{stage.upper()}".encode("ascii")
       for stage in PACKAGED_FIXTURE_STAGES|{"policy_interval_started","policy_half"}},
    **{f"tracefs_stage_{stage}":f"PB_B1_BOOT TRACEFS_CONTROL_HELD_STAGE_{stage.upper()}".encode("ascii")
       for stage in TRACEFS_STAGES},
    **{f"broker_stage_{stage}":f"PB_B1_BOOT BROKER_CONTROL_HELD_STAGE_{stage.upper()}".encode("ascii")
       for stage in BROKER_STAGES},
    **{f"broker_service_{stage}":f"PB_B1_BOOT BROKER_CONTROL_HELD_SERVICE_{stage.upper()}".encode("ascii")
       for stage in BROKER_SERVICE_STAGES},
    **{f"cycle_{phase}_{stage}":f"PB_B1_BOOT CYCLE_{phase.upper()}_{stage.upper()}".encode("ascii")
       for phase in SLEEP_PHASES for stage in SLEEP_STAGES},
    "kernel":b"Linux version ", "cloud_init":b"Cloud-init v.",
    "nocloud":b"DataSourceNoCloud", "cloud_final":b"modules:final",
    "init_local":b"init-local", "init_stage":b"running 'init'",
    "cloud_config":b"modules:config","datasource_none":b"DataSourceNone",
    "networkd_wait":b"networkd-wait-online","cloud_error":b"Traceback",
    **{stage.lower():b"PB_B1_BOOT "+stage.encode("ascii") for stage in (
        "SEED_APPLIED","OFFLINE_WAIT_MASKED","OFFLINE_WAIT_HELD","RUNCMD","FIXTURE_UNIT_QUEUED","FIXTURE_UNIT_HELD","PAYLOAD_VERIFIED","SCRIPT","DMI_OK","ROOT_OK","NO_NIC_OK","QEMU_OK",
        "S3_SUPPORTED","PM_TEST_OK","STATS_OK","DEEP_SELECTED",
        "DBUS_IMPORT_OK","LOGIND_OK","INHIBITOR_OK","SUBSCRIBED",
        "COM2_WRITE_OK","COM2_WRITE_FAILED","BROKER_CONTROL_PASS","BROKER_CONTROL_HELD",
        "TRACEFS_CONTROL_PASS","TRACEFS_CONTROL_HELD")},
    **{f"unit_{stage}_{i}_{state}":f"PB_B1_BOOT UNIT_{stage}_{i}_{state}".encode("ascii")
       for stage in GUEST_STAGES for i in range(len(GUEST_UNITS)) for state in GUEST_UNIT_STATES},
}
# Firmware debug port is distinct from Linux COM1 and the strict COM2.
# See https://seabios.org/Debugging.html and QEMU's documented boot index:
# https://www.qemu.org/docs/master/system/bootindex.html
FIRMWARE_MARKERS={
    "firmware":b"SeaBIOS", "hard_disk":b"Booting from Hard Disk",
    "boot_handoff":b"Booting from 0000:7c00",
    "disk_read_failed":b"Boot failed: could not read the boot disk",
    "disk_not_bootable":b"Boot failed: not a bootable disk",
    "no_bootable_device":b"No bootable device",
}
PACKAGED_PASS_FIELDS={"same_owner","before_ack","expired_worker_denied","fresh_fence","one_effect_per_job","cold_replay","ordinary_denied","cleanup_complete"}
ORDINARY_READY_FIELDS={"a_commit_before_ack","a_ack_lost","b_leased_fence_one"}
ORDINARY_PASS_FIELDS={"same_owners","a_commit_before_ack","a_ack_lost","a_same_receipt","b_expired_worker_denied","b_fence_advanced","one_effect_per_job","cold_replay","foreign_scope_denied","protected_journals_unchanged","cleanup_complete"}
ORDINARY_ID={"cycle_id","manifest_sha256","engine_sha256"}
PHASES={
    "ordinary_ready":ORDINARY_ID|ORDINARY_READY_FIELDS,
    "ordinary_ready_held":ORDINARY_ID,
    "ordinary_pass":ORDINARY_ID|ORDINARY_PASS_FIELDS,
    "ordinary_held":ORDINARY_ID,
    "packaged_ready":{"cycle_id","manifest_sha256","engine_sha256"},
    "packaged_pass":{"cycle_id","manifest_sha256","engine_sha256"}|PACKAGED_PASS_FIELDS,
    "calibration_ready":{"cycle_id","sleep_signal_subscribed","delay_inhibitor"},
    "calibration_pass":{"cycle_id","suspend_ms","kernel_success_delta","same_boot_process","logind_signal_pair","kernel_pm_pair","delay_released_before_sleep"},
    "fixture_ready":{"cycle_id","sleep_signal_subscribed","delay_inhibitor"},
    "fixture_pass":{"cycle_id","suspend_ms","kernel_success_delta","same_boot_process","logind_signal_pair","kernel_pm_pair","delay_released_before_sleep",
                     "commit_before_ack","old_worker_same","expired_worker_denied","fresh_fence","one_effect_per_job","exact_cold_replay",
                     "sleep_policy_paused","overdue_policy_rechecked","one_fresh_local_check","expired_selected_grant_no_fetch","journals_unchanged"},    "fixture_complete":{"cycle_id","cleanup_complete"},
}


def require(ok,why):
    if not ok:raise RuntimeError(why)


def checked(args,timeout=15,**kwargs):
    return subprocess.run(args,check=True,timeout=timeout,**kwargs)


def git(*args):
    return checked(["git",*args],cwd=ROOT,capture_output=True).stdout


def guard():
    require(os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("RUNNER_ENVIRONMENT")=="github-hosted","not hosted runner")
    require(os.environ.get("GITHUB_EVENT_NAME")=="pull_request","not draft preview")
    event=json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    pr=event["pull_request"];repo=os.environ["GITHUB_REPOSITORY"]
    require(pr["draft"] is True and pr["head"]["repo"]["full_name"]==repo=="MitulPM/ProductBrain" and
            pr["base"]["ref"]=="develop" and pr["head"]["ref"]==HEAD_BRANCH and event["repository"]["private"] is False,
            "wrong same-repo public draft preview")
    require(git("rev-parse","HEAD").decode().strip()==os.environ["GITHUB_SHA"],"unexpected checkout")
    require(git("rev-parse","HEAD^1").decode().strip()==pr["base"]["sha"],"wrong exact base")
    require(git("rev-parse","HEAD^2").decode().strip()==pr["head"]["sha"],"wrong exact draft head")
    require(os.geteuid()!=0,"QEMU must be unprivileged")
    require(shutil.disk_usage(os.environ["RUNNER_TEMP"]).free>=9*1024**3,"insufficient free guest disk")
    require(os.cpu_count()>=4,"ordinary runner capacity unavailable")


def digest(path):
    with path.open("rb") as source:return hashlib.file_digest(source,"sha256").hexdigest()


def image_hash(manifest,name=IMAGE_NAME):
    require(name in {IMAGE_NAME,IMAGE_MANIFEST},"unexpected signed filename")
    lines=[line for line in manifest.splitlines() if re.fullmatch(r"[0-9a-f]{64} [ *]"+re.escape(name),line)]
    require(len(lines)==1,"unique signed image entry unavailable")
    return lines[0][:64]


def stock_guest_packages(manifest):
    packages={line.split()[0] for line in manifest.splitlines() if line.split()}
    return {"python3","python3-dbus","python3-gi","systemd","dbus","cloud-init"}<=packages


def authenticate_image(root):
    def acquire(name,limit):
        clean={"PATH":os.defpath,"HOME":str(root),"TMPDIR":str(root),"LANG":"C"}
        checked(["curl","--fail","--silent","--show-error","--proto","=https","--connect-timeout","15",
                 "--max-time","180","--max-filesize",str(limit),"--output",str(root/name),IMAGE_RELEASE+name],timeout=185,env=clean)
        require(0<(root/name).stat().st_size<=limit,"image acquisition size out of bounds")
    for name in ("SHA256SUMS","SHA256SUMS.gpg",IMAGE_MANIFEST):acquire(name,65536)
    # Authenticate the small signed inventory before acquiring the image.
    expected=verify_image_manifest(root)
    acquire(IMAGE_NAME,800*1024**2)
    return verify_image(root,expected=expected)


def verify_image_manifest(root):
    if __package__:
        from .pinned_ubuntu_keyring import snapshot
    else:
        from pinned_ubuntu_keyring import snapshot
    with snapshot(root,"cloud") as keyring:
        verified=checked(["gpgv","--status-fd","1","--keyring",str(keyring),str(root/"SHA256SUMS.gpg"),str(root/"SHA256SUMS")],capture_output=True)
    valid=[line.split() for line in verified.stdout.decode("ascii").splitlines() if line.startswith("[GNUPG:] VALIDSIG ")]
    require(len(valid)==1 and valid[0][2]==SIGNER,"unexpected cloud image signer")
    signed=(root/"SHA256SUMS").read_text()
    require(digest(root/IMAGE_MANIFEST)==image_hash(signed,IMAGE_MANIFEST),"guest manifest checksum mismatch")
    manifest_text=(root/IMAGE_MANIFEST).read_text()
    require(stock_guest_packages(manifest_text),"stock guest dependency unavailable")
    if os.environ.get("PB_B1_FD_CAUSALITY_CONTROL")=="1":
        require(any(line.split()==["strace","6.8-0ubuntu2"] for line in manifest_text.splitlines()),"stock finite FD observer unavailable")
    return image_hash(signed)


def verify_image(root,*,expected=None,check_reserve=True):
    if expected is None:expected=verify_image_manifest(root)
    require(digest(root/IMAGE_NAME)==expected,"cloud image checksum mismatch")
    info=json.loads(checked(["qemu-img","info","--output=json",str(root/IMAGE_NAME)],capture_output=True).stdout)
    require(info.get("format")=="qcow2" and not info.get("backing-filename") and 0<info["virtual-size"]<=8*1024**3,"unexpected signed image layout")
    (root/IMAGE_NAME).chmod(0o400)
    limit=info["virtual-size"]+128*1024**2
    if check_reserve:require(shutil.disk_usage(root).free>=limit+2*1024**3,"guest overlay reserve unavailable")
    return expected,limit


def source_paths(packaged_hash=None,ordinary=False,gio=None,media=None):
    # Only exact tracked source from the candidate commit, never working
    # directory, environment, git credentials or arbitrary host material.
    paths=git("ls-tree","-r","--name-only","HEAD","engine/python").decode().splitlines()
    paths=[path for path in paths if re.fullmatch(r"engine/python/[A-Za-z0-9_/.-]+\.py",path)]
    paths.append("scripts/b1_guest_suspend/guest.py")
    if packaged_hash is not None:paths.append("scripts/b1_guest_suspend/packaged_guest.py")
    require(type(ordinary) is bool and (not ordinary or packaged_hash is not None),"ordinary proof requires exact package")
    if ordinary:paths.extend(("scripts/b1_guest_suspend/ordinary_packaged_guest.py","tests/test_observed_guest_billing.py"))
    if gio is not None:
        gio_suffix(gio)
        paths.extend(("scripts/b1_guest_suspend/native_logind_guest.py","scripts/b1_guest_suspend/native_logind_transport.py"))
    if os.environ.get("PB_B1_BROKER_CONTROL")=="1":
        paths.append("scripts/b1_guest_suspend/broker_dispatch_control.py")
    if packaged_hash is None and os.environ.get("PB_B1_TRACEFS_CONTROL")=="1":
        paths.append("scripts/b1_guest_suspend/tracefs_calibration.py")
    if packaged_hash is None and os.environ.get("PB_B1_FD_CAUSALITY_CONTROL")=="1":
        require(os.environ.get("PB_B1_BROKER_CONTROL")=="1" and os.environ.get("PB_B1_TRACEFS_CONTROL")=="1",
                "finite FD proof requires both prior controls")
        paths.append("scripts/b1_guest_suspend/broker_fd_causality.py")
    if packaged_hash is None and os.environ.get('PB_B1_DEFERRED_CONTROL')=='1':
        require(os.environ.get('PB_B1_BROKER_CONTROL')=='1' and os.environ.get('PB_B1_TRACEFS_CONTROL')=='1','deferred control requires both prior controls')
        paths.append('scripts/b1_guest_suspend/broker_deferred_control.py')
    if packaged_hash is None and os.environ.get("PB_B1_STOCK_ACTUATOR")=="1":
        paths.extend("scripts/b1_guest_suspend/"+name for name in (
            "protected_stock_actuator.py","protected_recipient_service.py","protected_recipient_root.py",
            "protected_recipient_isolation.py","protected_recipient_terminal.py"))
    if media is not None:
        require(packaged_hash is None and gio is None,"startup media source-only")
        paths.extend("scripts/b1_guest_suspend/"+name for name in (
            "protected_recipient_service.py","protected_recipient_root.py","protected_startup_media_guest.py"))
        paths=list(dict.fromkeys(paths))
    require(len(paths)<250 and len(paths)==len(set(paths)),"guest source inventory over budget or duplicate")
    return paths


def seed(root,packaged_hash=None,ordinary=False,gio=None,media=None):
    paths=source_paths(packaged_hash,ordinary,gio,media)
    files=[];size=0;manifest=[]
    for path in paths:
        raw=git("show","HEAD:"+path);size+=len(raw)
        require(size<=MAX_PAYLOAD,"guest source too large")
        guest_path=path if path.startswith(("engine/","tests/")) else Path(path).name
        manifest.append((guest_path,hashlib.sha256(raw).hexdigest()))
        files.append({"path":"/run/pb-suspend-preview/"+guest_path,"owner":"root:root","permissions":"0644",
                      "encoding":"b64","content":base64.b64encode(raw).decode("ascii")})
    # Explicit offline NoCloud DMI identity selects the local datasource
    # before CIDATA scanning; no seed URL, networking or package action.
    # https://docs.cloud-init.io/en/24.2/reference/datasources/nocloud.html
    manifest_raw=json.dumps(manifest,separators=(",",":")).encode("ascii")
    source_hash=hashlib.sha256(manifest_raw).hexdigest()
    files.append({"path":"/run/pb-suspend-preview/manifest.json","owner":"root:root","permissions":"0644",
                  "encoding":"b64","content":base64.b64encode(manifest_raw).decode("ascii")})
    config={"users":[],"disable_root":True,"ssh_pwauth":False,"package_update":False,"package_upgrade":False,
            "bootcmd":[["/bin/sh","-c",'printf "%s\\n" "PB_B1_BOOT SEED_APPLIED" > /dev/ttyS0'],
                       ["/bin/sh","-c",OFFLINE_BOOTCMD],["/bin/sh","-c",fixture_bootcmd(source_hash,packaged_hash,ordinary,gio,media)]],
            "write_files":files}
    (root/"user-data").write_text("#cloud-config\n"+json.dumps(config,separators=(",",":"))+"\n")
    (root/"meta-data").write_text("instance-id: pb-b1-suspend-20261213\nlocal-hostname: pb-b1-suspend\n")
    (root/"network-config").write_text("version: 2\nethernets: {}\n")
    checked(["cloud-localds","--network-config",str(root/"network-config"),str(root/"seed.img"),
             str(root/"user-data"),str(root/"meta-data")],timeout=30)
    require((root/"seed.img").stat().st_size<=10*1024**2,"seed too large")
    info=checked(["isoinfo","-d","-i",str(root/"seed.img")],capture_output=True).stdout
    require(re.search(rb"(?im)^Volume id: cidata\s*$",info) is not None,"wrong NoCloud seed volume")
    names=checked(["isoinfo","-R","-f","-i",str(root/"seed.img")],capture_output=True).stdout.splitlines()
    require(sorted(names)==[b"/meta-data",b"/network-config",b"/user-data"],"wrong NoCloud seed inventory")
    for name in ("meta-data","network-config","user-data"):
        raw=checked(["isoinfo","-R","-i",str(root/"seed.img"),"-x","/"+name],capture_output=True).stdout
        require(raw==(root/name).read_bytes(),"NoCloud seed content mismatch")
    (root/"seed.img").chmod(0o400)
    return source_hash


def parse_record(line):
    prefix=b"PB_GUEST_SUSPEND "
    require(line.startswith(prefix) and len(line)<=1024,"invalid guest record")
    def unique(pairs):
        value={}
        for key,item in pairs:
            require(key not in value,"duplicate guest field");value[key]=item
        return value
    body=json.loads(line[len(prefix):],object_pairs_hook=unique)
    if type(body) is dict and body.get("phase")=="failed":
        require(set(body)=={"phase","stage"} and body["stage"] in {"preflight","calibration","fixture"},"invalid guest failure")
        return "failed",{"stage":body["stage"]}
    require(type(body) is dict and body.get("phase") in PHASES,"unqualified or unexpected guest phase")
    phase=body.pop("phase");require(set(body)==PHASES[phase],"guest record shape")
    for key,value in body.items():
        if key in {"cycle_id","manifest_sha256","engine_sha256"}:require(type(value) is str and re.fullmatch(r"[0-9a-f]{64}",value) is not None,"guest cycle or artifact identity")
        elif key=="suspend_ms":
            require(type(value) is int and 60000<=value<=120000,"guest sleep duration")
        elif key=="kernel_success_delta":require(type(value) is int and value==1,"guest kernel success")
        else:require(value is True,"guest evidence failed")
    return phase,body


class Serial:
    def __init__(self,pipe):
        self.items=queue.Queue(maxsize=12)
        def read():
            total=0
            try:
                while True:
                    line=pipe.readline(4096)
                    if not line:break
                    total+=len(line);require(total<=MAX_SERIAL,"serial byte cap")
                    # COM2 is reserved solely for fixed guest records.
                    if not line.startswith(b"PB_GUEST_SUSPEND "):
                        require(not line.strip(),"unexpected COM2 data")
                        continue
                    self.items.put(parse_record(line),timeout=2)
                self.items.put(("eof",{}),timeout=2)
            except BaseException:self.items.put(("invalid",{}),timeout=2)
        self.reader=threading.Thread(target=read,daemon=True);self.reader.start()
    def expect_one(self,phases,timeout):
        row=self.items.get(timeout=timeout)
        if row is not None and row[0]=="failed":raise RuntimeError("guest held at "+row[1]["stage"])
        require(row[0] in phases,"guest missing expected phase")
        return row
    def expect(self,phase,timeout):
        return self.expect_one((phase,),timeout)[1]
    def finish(self,timeout):
        # The host closes its own QEMU only after the fixed guest completion
        # record. Confirm actual EOF; a malformed, extra or delayed record is
        # a failure, never confused with quiet termination.
        self.reader.join(timeout)
        require(not self.reader.is_alive(),"guest serial did not close")
        require(self.items.get_nowait()==("eof",{}) and self.items.empty(),"unexpected final guest serial record")


# Fixed observation labels only; these are host monotonic console arrival
# times, NOT guest uptime, progress authorization or a new readiness gate.
BOOT_TIMING_LABELS=("kernel","init_local","init_stage","seed_applied",
                    "offline_wait_masked","fixture_unit_queued","cloud_config","cloud_final","script",
                    "payload_verified","deep_selected")
BOOT_UNIT_TIMING_LABELS=tuple(f"unit_{stage}_{phase}" for stage in GUEST_STAGES for phase in ("started","complete"))


class BootTrace:
    """Receive-only COM1 diagnostic; never retain or print raw console."""
    def __init__(self,sock,markers=BOOT_MARKERS):
        self.sock=sock
        self.lock=threading.Lock()
        self.seen={name:False for name in markers}
        self.gio_counts={name:0 for name in markers if name.startswith("native_gio_")}
        self.gio_delay_before_preflight=False
        self.deferred_counts={name:0 for name in markers if name.startswith("deferred_")}
        self.stock_counts={name:0 for name in markers if name.startswith("stock_actuator_")}
        self.media_counts={name:0 for name in markers if name.startswith("startup_media_")}
        self.stock_mount_count=0;self.stock_mount_rows=None
        self.total=0;self.capped=False;self.eof=False;self.read_error=False
        self.started=time.monotonic();self.source_first={};self.packaged_first={};self.boot_first={}
        def read():
            tail=b""
            # Broker diagnostics are exact complete lines. A terminal HELD
            # must never match its STAGE/SERVICE prefixes. Bound transient
            # line retention even on arbitrary console output.
            exact={needle:name for name,needle in markers.items() if name.startswith(("broker_","tracefs_","packaged_","source_fixture_","fd_causality_","native_gio_","deferred_","stock_actuator_","startup_media_","stock_stage_","media_stage_"))}
            max_line=max((len(needle)+1 for needle in exact),default=0)
            stock_diagnostic="stock_actuator_held" in markers
            if stock_diagnostic:max_line=max(max_line,MOUNT_DIAG_CAP+len(MOUNT_DIAG_PREFIX)+1)
            partial=b"";overlong=False
            try:
                while chunk:=sock.recv(4096):
                    with self.lock:
                        remaining=MAX_SERIAL-self.total
                        sample=chunk[:remaining]
                        self.total+=len(sample)
                        self.capped=self.capped or len(sample)<len(chunk)
                        if sample:
                            data=tail+sample
                            for name,needle in markers.items():
                                if not name.startswith(("broker_","tracefs_","packaged_","source_fixture_","fd_causality_","native_gio_","deferred_","stock_actuator_","startup_media_","stock_stage_","media_stage_")):
                                    self.seen[name]=self.seen[name] or needle in data
                            # Diagnostic only: reuse existing observed booleans
                            # and never retain timestamped raw console bytes.
                            self._observe_boot_timing()
                            tail=data[-128:]
                            if exact:
                                parts=sample.split(b"\n")
                                for i,piece in enumerate(parts):
                                    complete=i<len(parts)-1
                                    if not overlong:
                                        if len(partial)+len(piece)>max_line:
                                            partial=b"";overlong=True
                                        else:
                                            partial+=piece
                                    if complete:
                                        if not overlong:
                                            line=partial[:-1] if partial.endswith(b"\r") else partial
                                            name=exact.get(line)
                                            if stock_diagnostic and line.startswith(MOUNT_DIAG_PREFIX):
                                                self.stock_mount_count+=1
                                                self.stock_mount_rows=None
                                                try:
                                                    raw=line[len(MOUNT_DIAG_PREFIX):]
                                                    if self.stock_mount_count==1 and 0<len(raw)<=MOUNT_DIAG_CAP:
                                                        value=validate_mount_projection(json.loads(raw))
                                                        if json.dumps(value,separators=(',',':'),ensure_ascii=True).encode('ascii')==raw:
                                                            self.stock_mount_rows=value
                                                except (ValueError,TypeError,UnicodeError,RecursionError):pass
                                            if name is not None:
                                                self.seen[name]=True
                                                if name in self.gio_counts:
                                                    if name.startswith("native_gio_delay_") and self.gio_counts.get("native_gio_pass")!=1:
                                                        self.gio_delay_before_preflight=True
                                                    self.gio_counts[name]+=1
                                                if name in self.deferred_counts:self.deferred_counts[name]+=1
                                                if name in self.stock_counts:self.stock_counts[name]+=1
                                                if name in self.media_counts:self.media_counts[name]+=1
                                                if name.startswith("source_fixture_") and name not in self.source_first:
                                                    self.source_first[name]=time.monotonic()
                                                if name.startswith("packaged_fixture_") and name not in self.packaged_first:
                                                    self.packaged_first[name]=time.monotonic()
                                        partial=b"";overlong=False
                with self.lock:self.eof=True
            except OSError:
                with self.lock:self.read_error=True
        self.reader=threading.Thread(target=read,daemon=True)
        self.reader.start()
    def _observe_boot_timing(self):
        # Caller holds self.lock. Fixed labels and monotonic first-seen only.
        now=time.monotonic()
        for name in BOOT_TIMING_LABELS:
            if self.seen.get(name):self.boot_first.setdefault(name,now)
        for stage in GUEST_STAGES:
            groups=[any(self.seen.get(f"unit_{stage}_{i}_{state}") for state in GUEST_UNIT_STATES)
                    for i in range(len(GUEST_UNITS))]
            if any(groups):self.boot_first.setdefault(f"unit_{stage}_started",now)
            if all(groups):self.boot_first.setdefault(f"unit_{stage}_complete",now)
    def boot_timing(self):
        with self.lock:
            return {name:round(min(600,max(0,self.boot_first[name]-self.started)),3)
                    for name in BOOT_TIMING_LABELS+BOOT_UNIT_TIMING_LABELS if name in self.boot_first}
    def flags(self):
        with self.lock:
            return {**self.seen,"bytes_seen":self.total>0,"capped":self.capped,
                    "eof":self.eof,"read_error":self.read_error}
    def media_snapshot(self):
        with self.lock:return dict(self.media_counts),self.capped or self.read_error,self.eof

    def stock_mount_snapshot(self):
        with self.lock:
            return self.stock_mount_rows if self.stock_mount_count==1 and self.eof and not self.capped and not self.read_error else None
    def stock_snapshot(self):
        with self.lock:return dict(self.stock_counts),self.capped or self.read_error,self.eof

    def native_gio_snapshot(self):
        with self.lock:
            return dict(self.gio_counts),self.capped or self.read_error,self.eof
    def native_delay_ordered(self):
        with self.lock:return not self.gio_delay_before_preflight
    def deferred_snapshot(self):
        with self.lock:return dict(self.deferred_counts),self.capped or self.read_error,self.eof
    def source_timing(self):
        with self.lock:
            return {stage:round(min(600,max(0,value-self.started)),3) for stage,value in self.source_first.items()}
    def packaged_timing(self):
        with self.lock:
            return {stage:round(min(600,max(0,value-self.started)),3) for stage,value in self.packaged_first.items()}
    def recent_packaged_progress(self):
        """Exact recent policy interval progression; never a proof receipt."""
        with self.lock:
            if self.capped or self.eof or self.read_error:return False
            if not all(self.seen.get(name) for name in ("payload_verified","deep_selected","root_ok","no_nic_ok")):return False
            if self.seen.get("fixture_unit_held") or self.seen.get("cloud_error") or any(
                    value for name,value in self.seen.items() if name.startswith("packaged_control_")):return False
            stages=("packaged_fixture_policy_interval_started","packaged_fixture_start",
                    "packaged_fixture_initialized","packaged_fixture_policy_wait","packaged_fixture_policy_half")
            if not all(name in self.packaged_first for name in stages):return False
            stamps=[self.packaged_first[name] for name in stages]
            if stamps!=sorted(stamps) or not 0<stamps[-1]-stamps[0]<=75:return False
            # The exact half marker is the measured decisive recent
            # evidence. A later arbitrary marker cannot renew the window.
            return 0<=time.monotonic()-stamps[-1]<=30
    def recent_source_boot_progress(self):
        """Exact observed boot milestone sequence, timing admission only."""
        with self.lock:
            if self.capped or self.eof or self.read_error:return False
            if any(self.seen.get(name) for name in ("fixture_unit_held","cloud_error","offline_wait_held","datasource_none")):
                return False
            # Actual rev7 recorded every one of these in this order; the
            # init stage arrived ~62s before the readiness deadline. No
            # repeated marker or arbitrary console traffic renews this.
            names=("kernel","init_local","seed_applied","offline_wait_masked",
                   "fixture_unit_queued","unit_30_started","unit_30_complete","init_stage")
            if not all(name in self.boot_first for name in names):return False
            stamps=[self.boot_first[name] for name in names]
            if stamps!=sorted(stamps) or stamps[-1]<=stamps[0]:return False
            return 0<=time.monotonic()-stamps[-1]<=75
    def recent_source_progress(self):
        """Diagnostic-only bounded extension; never establishes proof."""
        with self.lock:
            if self.capped or self.eof or self.read_error:return False
            if not self.seen.get("payload_verified") or not self.seen.get("deep_selected"):return False
            if "source_fixture_policy_wait" not in self.source_first:return False
            latest=max(self.source_first.values())
            return 0<=time.monotonic()-latest<=75
    def close(self):
        try:self.sock.shutdown(socket.SHUT_RD)
        except OSError:pass
        self.sock.close()
        self.reader.join(2)


class QMP:
    def __init__(self,path,pid):
        self.socket=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
        self.socket.settimeout(10);self.socket.connect(str(path))
        peer=struct.unpack("3i",self.socket.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
        require(peer[:2]==(pid,os.geteuid()),"wrong QEMU peer")
        self.stream=self.socket.makefile("rb")
        require("QMP" in self.read(),"wrong QMP greeting")
        self.events=[];self.counter=0
        self.execute("qmp_capabilities")
    def read(self):
        line=self.stream.readline(8192)
        require(line.endswith(b"\n") and len(line)<8192,"QMP frame invalid")
        return json.loads(line)
    def execute(self,method):
        require(method in QMP_METHODS,"QMP method denied")
        self.counter+=1
        self.socket.sendall(json.dumps({"execute":method,"id":self.counter}).encode()+b"\r\n")
        while True:
            row=self.read()
            if "event" in row:
                require(len(self.events)<32,"QMP event cap");self.events.append(row["event"])
            else:
                require(row.get("id")==self.counter and "return" in row,"QMP reply failed")
                return row["return"]
    def expect(self,event,deadline):
        try:
            while event not in self.events:
                remaining=deadline-time.monotonic();require(remaining>0,"QMP event timeout")
                self.socket.settimeout(remaining)
                # No stop/cont fallback; timeout is an unqualified result.
                row=self.read();require("event" in row,"unexpected QMP reply")
                require(len(self.events)<32,"QMP event cap");self.events.append(row["event"])
            self.events.remove(event)
        finally:self.socket.settimeout(10)
    def cycle(self,seconds):
        self.expect("SUSPEND",time.monotonic()+30)
        require(self.execute("query-status").get("status")=="suspended","guest not in S3")
        time.sleep(seconds)
        require(self.execute("query-status").get("status")=="suspended","guest woke early")
        self.execute("system_wakeup")
        self.expect("WAKEUP",time.monotonic()+30)
        require(self.execute("query-status").get("status")=="running","guest not resumed")
    def close(self):
        self.stream.close();self.socket.close()


def qemu_args(root,packaged=False,gio=False,media=False):
    # Explicit os disk boot order; the read-only NoCloud seed is never a boot
    # candidate. Do not mix bootindex and the ambiguous -boot order=c.
    args=["qemu-system-x86_64","-machine","pc-q35-8.2,accel=tcg","-cpu","max","-smp","2","-m","3072",
          "-nic","none","-nodefaults","-no-user-config","-display","none","-monitor","none",
          "-chardev",f"socket,id=boot,path={root/'boot.sock'},server=on,wait=on",
          "-chardev",f"socket,id=firmware,path={root/'firmware.sock'},server=on,wait=on",
          "-device","isa-debugcon,iobase=0x402,chardev=firmware",
          "-serial","chardev:boot","-serial","stdio",
          "-smbios","type=1,serial="+SERIAL,"-qmp",f"unix:{root/'qmp.sock'},server=on,wait=off",
          "-drive",f"file={root/'work.qcow2'},format=qcow2,if=none,id=osdisk",
          "-device","virtio-blk-pci,drive=osdisk,bootindex=1",
          "-drive",f"file={root/'seed.img'},format=raw,if=none,id=seed,readonly=on",
          "-device","virtio-blk-pci,drive=seed","-no-reboot"]
    if packaged:
        args+=["-drive",f"file={root/'engine.iso'},format=raw,if=none,id=packaged,readonly=on",
               "-device","virtio-blk-pci,drive=packaged"]
    if gio:
        args+=["-drive",f"file={root/'native-logind.iso'},format=raw,if=none,id=nativegio,readonly=on",
               "-device","virtio-blk-pci,drive=nativegio"]
    if media:
        args+=["-drive",f"file={root/'recipient.iso'},format=raw,if=none,id=startupmedia,readonly=on",
               "-device","virtio-blk-pci,drive=startupmedia"]
    return args


def connect_trace(path,proc,markers):
    deadline=time.monotonic()+30
    while not path.exists():
        require(proc.poll() is None and time.monotonic()<deadline,"QEMU diagnostic console unavailable")
        time.sleep(.1)
    require(stat.S_ISSOCK(path.lstat().st_mode),"not diagnostic console socket")
    sock=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
    try:
        sock.settimeout(10);sock.connect(str(path))
        peer=struct.unpack("3i",sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
        require(peer[:2]==(proc.pid,os.geteuid()),"wrong diagnostic console peer")
        sock.settimeout(None)
        return BootTrace(sock,markers)
    except BaseException:sock.close();raise


def serial_failure_flags(serial):
    # On an already failed QMP cycle only: classify a pending strict record
    # without printing its payload or treating a guest record as QMP proof.
    try:kind,body=serial.items.get_nowait()
    except queue.Empty:return {"record_pending":False}
    return {"record_pending":True,"calibration_failed":kind=="failed" and body=={"stage":"calibration"},
            "fixture_failed":kind=="failed" and body=={"stage":"fixture"},
            "preflight_failed":kind=="failed" and body=={"stage":"preflight"},
            "invalid":kind=="invalid","eof":kind=="eof"}


def require_cycle(qmp,serial,seconds):
    try:qmp.cycle(seconds)
    except BaseException:
        print(json.dumps({"qmp_cycle_failure_diagnostic_only":serial_failure_flags(serial)},sort_keys=True),flush=True)
        raise


# Source strict remaining waits: fixture_ready 150, cycle 70, calibration 35,
# fixture 60, complete 15 =330s, plus QMP overhead and teardown margin.
# Source deadline already excludes its original final cleanup reserve.
SOURCE_BOOT_READINESS_RESERVE=400
SOURCE_BOOT_READINESS_MAX_EXTENSION=120
SOURCE_BOOT_READINESS_MIN_EXTENSION=15
PACKAGED_READINESS_RESERVE=170
PACKAGED_READINESS_MAX_EXTENSION=60
PACKAGED_READINESS_MIN_EXTENSION=15


def calibration_ready(qmp,serial,packaged,boot_trace,packaged_deadline=None,source_deadline=None):
    try:return serial.expect("calibration_ready",300)
    except queue.Empty:
        # Prior actual source success used nearly the full 300s. Allow one
        # bounded extra 60s ONLY for recent observed source setup progress.
        # No packaged budget, S3, lease, strict COM2 or cleanup change.
        if (packaged is None and boot_trace is not None and boot_trace.recent_source_progress()
                and qmp.execute("query-status").get("status")=="running"):
            print(json.dumps({"source_readiness_extension_diagnostic_only":60},sort_keys=True),flush=True)
            try:return serial.expect("calibration_ready",60)
            except queue.Empty:pass
        # Separate mutually exclusive source-only allowance for the actual
        # ordered rev7 boot progress. No extension for opaque/no-progress,
        # no second allowance after policy-progress wait, no packaged change.
        elif (packaged is None and boot_trace is not None and type(source_deadline) in (int,float)
                and source_deadline-time.monotonic()>=SOURCE_BOOT_READINESS_RESERVE+SOURCE_BOOT_READINESS_MIN_EXTENSION
                and boot_trace.recent_source_boot_progress()
                and qmp.execute("query-status").get("status")=="running"):
            now=time.monotonic()
            extra=int(max(0,min(SOURCE_BOOT_READINESS_MAX_EXTENSION,source_deadline-now-SOURCE_BOOT_READINESS_RESERVE)))
            if extra>=SOURCE_BOOT_READINESS_MIN_EXTENSION and boot_trace.recent_source_boot_progress():
                print(json.dumps({"source_boot_readiness_extension_diagnostic_only":extra,
                                  "post_ready_reserve_seconds":SOURCE_BOOT_READINESS_RESERVE},sort_keys=True),flush=True)
                try:return serial.expect("calibration_ready",extra)
                except queue.Empty:pass
        # Actual PR106 rev2 reached real policy half at 295.474s; an
        # unchanged 60s interval cannot have finished before ~324.854s.
        # Allow one bounded wait ONLY on that exact live progression, with
        # the original overall host deadline and a separate post-ready
        # reserve. All strict readiness/lease/S3/COM2 checks still follow.
        if (packaged is not None and boot_trace is not None
                and type(packaged_deadline) in (int,float)
                and packaged_deadline-time.monotonic()>=PACKAGED_READINESS_RESERVE+PACKAGED_READINESS_MIN_EXTENSION
                and boot_trace.recent_packaged_progress()
                and qmp.execute("query-status").get("status")=="running"):
            now=time.monotonic()
            cutoff=min(now+PACKAGED_READINESS_MAX_EXTENSION,packaged_deadline-PACKAGED_READINESS_RESERVE)
            extra=int(max(0,cutoff-now))
            if extra>=PACKAGED_READINESS_MIN_EXTENSION and boot_trace.recent_packaged_progress():
                print(json.dumps({"packaged_readiness_extension_diagnostic_only":extra,
                                  "post_ready_reserve_seconds":PACKAGED_READINESS_RESERVE},sort_keys=True),flush=True)
                try:return serial.expect("calibration_ready",extra)
                except queue.Empty:pass
        raise RuntimeError("guest calibration record absent") from None


def combined_cycle(qmp,serial,hash_value,source_hash,packaged=None,boot_trace=None,ordinary=False,packaged_deadline=None,source_deadline=None):
    ready=calibration_ready(qmp,serial,packaged,boot_trace,packaged_deadline,source_deadline)
    fixture_ready=serial.expect("fixture_ready",150)
    require(fixture_ready==ready,"guest pre-cycle identity mismatch")
    if packaged is not None:
        manifest,manifest_hash=packaged
        packaged_ready=serial.expect("packaged_ready",15)
        require(packaged_ready=={"cycle_id":ready["cycle_id"],"manifest_sha256":manifest_hash,"engine_sha256":manifest["engine_sha256"]},"packaged pre-cycle identity mismatch")
    require(not ordinary or packaged is not None,"ordinary proof requires exact package")
    ordinary_ready=None
    if ordinary:
        kind,row=serial.expect_one(("ordinary_ready","ordinary_ready_held"),5)
        require({key:row[key] for key in ORDINARY_ID}==packaged_ready,"ordinary pre-cycle identity mismatch")
        ordinary_ready=kind=="ordinary_ready"
    # Exactly one real guest S3; both preconditions already received.
    require_cycle(qmp,serial,70)
    calibration=serial.expect("calibration_pass",35)
    require(calibration["cycle_id"]==ready["cycle_id"],"guest calibration identity mismatch")
    print(json.dumps({"qualification":"real_guest_S3_combined_cycle_calibration_only","candidate":os.environ["GITHUB_SHA"],
                      "image_sha256":hash_value,"source_manifest_sha256":source_hash,"calibration":calibration},sort_keys=True),flush=True)
    fixture=serial.expect("fixture_pass",60)
    require({key:fixture[key] for key in PHASES["calibration_pass"]}==calibration,"guest common S3 proof mismatch")
    packaged_pass=None
    if packaged is not None:
        packaged_pass=serial.expect("packaged_pass",60)
        require({key:packaged_pass[key] for key in PHASES["packaged_ready"]}==packaged_ready,"packaged post-cycle identity mismatch")
    ordinary_result=None
    if ordinary:
        kind,row=serial.expect_one(("ordinary_pass","ordinary_held"),60)
        require({key:row[key] for key in ORDINARY_ID}==packaged_ready,"ordinary post-cycle identity mismatch")
        require(kind!="ordinary_pass" or ordinary_ready,"ordinary held readiness cannot pass")
        ordinary_result={"state":"passed" if kind=="ordinary_pass" else "held","proof":row}
    complete=serial.expect("fixture_complete",15)
    require(complete["cycle_id"]==ready["cycle_id"],"guest completion identity mismatch")
    if ordinary:return calibration,fixture,packaged_pass,ordinary_result
    return (calibration,fixture) if packaged is None else (calibration,fixture,packaged_pass)


def optional_broker_result(trace,timeout):
    # Optional and post-complete only. No live QMP operation or serial gate.
    # A missing, conflicting, or truncated observation is held.
    try:
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            flags=trace.flags()
            if flags["broker_control_held"] or flags["capped"] or flags["read_error"]:
                return "held"
            if flags["broker_control_pass"]:
                return "synthetic_controls_observed"
            if flags["eof"]:
                return "held"
            time.sleep(.05)
    except Exception:
        pass
    return "held"


def broker_failure_detail(trace):
    # No inferred result from partial/conflicting marker streams.
    try:
        flags=trace.flags()
        if flags["capped"] or flags["read_error"] or flags["broker_control_pass"] or not flags["broker_control_held"]:
            return {"stage":"unknown","service_stage":"none"}
        stages=[stage for stage in BROKER_STAGES if flags.get("broker_stage_"+stage)]
        services=[stage for stage in BROKER_SERVICE_STAGES if flags.get("broker_service_"+stage)]
        if len(stages)==len(services)==1:
            return {"stage":stages[0],"service_stage":services[0]}
    except Exception:
        pass
    return {"stage":"unknown","service_stage":"none"}


def optional_tracefs_result(trace,timeout=21):
    # Independent diagnostic only, after strict COM2 and any broker result.
    # Missing/conflicting/truncated observations stay held.
    try:
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            flags=trace.flags()
            if flags["tracefs_control_held"] or flags["capped"] or flags["read_error"]:
                return "held"
            if flags["tracefs_control_pass"]:
                return "synthetic_loss_calibration_observed"
            if flags["eof"]:
                return "held"
            time.sleep(.05)
    except Exception:
        pass
    return "held"


def tracefs_failure_detail(trace):
    try:
        flags=trace.flags()
        if flags["capped"] or flags["read_error"] or flags["tracefs_control_pass"] or not flags["tracefs_control_held"]:
            return {"stage":"unknown"}
        stages=[stage for stage in TRACEFS_STAGES if flags.get("tracefs_stage_"+stage)]
        if len(stages)==1:return {"stage":stages[0]}
    except Exception:
        pass
    return {"stage":"unknown"}


def gio_markers(gio):
    if gio is None:return BOOT_MARKERS
    gio_suffix(gio)
    expected=gio[1].encode("ascii")
    rows={**BOOT_MARKERS,"native_gio_pass":b"PB_B1_BOOT NATIVE_GIO_PREFLIGHT_PASS "+expected,
            "native_gio_held":b"PB_B1_BOOT NATIVE_GIO_PREFLIGHT_HELD "+expected}
    if len(gio)==3:rows.update(native_gio_delay_pass=b"PB_B1_BOOT NATIVE_GIO_DELAY_PASS "+expected,
                             native_gio_delay_held=b"PB_B1_BOOT NATIVE_GIO_DELAY_HELD "+expected)
    return rows


def startup_media_markers(markers,media):
    if media is None:return markers
    expected=media[1].encode("ascii")
    return {**markers,**{f"media_stage_{stage}":b"PB_B1_BOOT STARTUP_MEDIA_HELD_STAGE_"+stage.upper().encode("ascii")+b" "+expected for stage in MEDIA_STAGES},"startup_media_pass":b"PB_B1_BOOT STARTUP_MEDIA_PASS "+expected,
            "startup_media_held":b"PB_B1_BOOT STARTUP_MEDIA_HELD "+expected}


def optional_gio_wait(trace,timeout=45,delay=False):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        counts,bad,eof=trace.native_gio_snapshot()
        if bad or eof or counts.get("native_gio_held") or (counts.get("native_gio_pass") and
                (not delay or counts.get("native_gio_delay_pass") or counts.get("native_gio_delay_held"))):return
        time.sleep(.05)


def optional_gio_result(trace):
    # Only one exact full terminal line, after owned QEMU shutdown and EOF.
    # A missing/duplicate/conflicting/capped receipt cannot qualify.
    counts,bad,eof=trace.native_gio_snapshot()
    return ("read_only_native_preflight_closed" if eof and not bad
            and counts.get("native_gio_pass")==1 and counts.get("native_gio_held")==0 else "held")


def optional_delay_result(trace):
    counts,bad,eof=trace.native_gio_snapshot()
    return ("no_work_native_delay_lease_closed" if eof and not bad and trace.native_delay_ordered()
            and counts=={"native_gio_pass":1,"native_gio_held":0,"native_gio_delay_pass":1,"native_gio_delay_held":0}
            else "held")


def deferred_result(trace,prior):
    counts,bad,eof=trace.deferred_snapshot()
    expected={'deferred_pass','deferred_held'}|{'deferred_stage_'+s for s in DEFERRED_STAGES}
    if (prior and eof and not bad and set(counts)==expected and counts['deferred_pass']==1 and
            all(n==0 for key,n in counts.items() if key!='deferred_pass')):
        return 'private_deferred_stock_control_observed','none'
    stages=[s for s in DEFERRED_STAGES if counts.get('deferred_stage_'+s)==1]
    stage=stages[0] if eof and not bad and len(stages)==1 and counts.get('deferred_held')==1 and counts.get('deferred_pass')==0 and sum(n for k,n in counts.items() if k.startswith('deferred_stage_'))==1 else 'unknown'
    return 'held',stage


def launch(root,hash_value,source_hash,file_limit,packaged=None,ordinary=False,gio=None,gio_deadline=None,source_deadline=None,media=None,packaged_deadline=None):
    checked(["qemu-img","create","-f","qcow2","-F","qcow2","-b",str(root/IMAGE_NAME),str(root/"work.qcow2")])
    qmp_path=root/"qmp.sock"
    args=qemu_args(root,packaged=packaged is not None,gio=gio is not None,media=media is not None)
    # No guest access to the QMP socket, no inherited credentials or host files.
    environment={"PATH":os.defpath,"HOME":str(root),"TMPDIR":str(root),"LANG":"C"}
    def file_cap():resource.setrlimit(resource.RLIMIT_FSIZE,(file_limit,file_limit))
    proc=subprocess.Popen(args,cwd=root,env=environment,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                          close_fds=True,start_new_session=True,preexec_fn=file_cap)
    qmp=None;traces={}
    try:
        # Both wait-on channels can be created in either order; connect both
        # concurrently, record successful handles even when one fails.
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures={name:pool.submit(connect_trace,root/(name+".sock"),proc,markers)
                     for name,markers in (("boot",startup_media_markers(gio_markers(gio),media)),("firmware",FIRMWARE_MARKERS))}
            errors=[]
            for name,future in futures.items():
                try:traces[name]=future.result()
                except Exception as error:errors.append(error)
            if errors:raise errors[0]
        deadline=time.monotonic()+30
        while not qmp_path.exists():
            require(proc.poll() is None and time.monotonic()<deadline,"QEMU startup unavailable")
            time.sleep(.1)
        require(stat.S_ISSOCK(qmp_path.lstat().st_mode),"not QMP socket")
        qmp=QMP(qmp_path,proc.pid)
        require(qmp.execute("query-current-machine").get("wakeup-suspend-support") is True,"guest wake unsupported")
        serial=Serial(proc.stdout)
        result=combined_cycle(qmp,serial,hash_value,source_hash,packaged,traces["boot"],ordinary,packaged_deadline,source_deadline)
        calibration,fixture=result[:2]
        if packaged is None:print(json.dumps({"source_stage_timing_diagnostic_only":traces["boot"].source_timing()},sort_keys=True),flush=True)
        else:print(json.dumps({"packaged_stage_timing_diagnostic_only":traces["boot"].packaged_timing()},sort_keys=True),flush=True)
        require(qmp.execute("query-status").get("status")=="running","guest not running at cleanup completion")
        # COM2 strict proof is already complete. Optional control uses only
        # COM1 fixed diagnostics, never changes the strict schema or result.
        broker_control = None
        broker_detail = {}
        if os.environ.get("PB_B1_BROKER_CONTROL")=="1":
            broker_control=optional_broker_result(traces["boot"],15)
            if broker_control=="held":broker_detail=broker_failure_detail(traces["boot"])
        tracefs_control=None
        tracefs_detail={}
        if packaged is None and os.environ.get("PB_B1_TRACEFS_CONTROL")=="1":
            tracefs_control=optional_tracefs_result(traces["boot"])
            if tracefs_control=="held":tracefs_detail=tracefs_failure_detail(traces["boot"])
        fd_causality=None;fd_stage="unknown"
        if packaged is None and os.environ.get("PB_B1_FD_CAUSALITY_CONTROL")=="1":
            deadline=time.monotonic()+28
            fd_causality="held"
            while time.monotonic()<deadline:
                flags=traces["boot"].flags()
                if flags["capped"] or flags["read_error"] or flags["eof"]:break
                if flags["fd_causality_held"]:
                    stages=[name for name in FD_CAUSALITY_STAGES if flags.get("fd_causality_stage_"+name)]
                    if len(stages)==1:fd_stage=stages[0]
                    break
                if flags["fd_causality_pass"]:
                    if broker_control=="synthetic_controls_observed" and tracefs_control=="synthetic_loss_calibration_observed":
                        fd_causality="finite_fd_causality_observed"
                    break
                time.sleep(.05)
        deferred_requested=packaged is None and os.environ.get('PB_B1_DEFERRED_CONTROL')=='1'
        if deferred_requested and source_deadline is not None:
            # Source step retains its original 19-minute outer cap; optional
            # control waits at most 30s and never consumes cleanup reserve.
            until=min(time.monotonic()+30,source_deadline)
            while time.monotonic()<until:
                rows,bad,eof=traces['boot'].deferred_snapshot()
                if bad or eof or rows['deferred_pass'] or rows['deferred_held']:break
                time.sleep(.05)
        if gio is not None and gio_deadline is not None:
            # Strict source/package/ordinary result already complete. Never
            # wait for GIO at the expense of the original 9-minute host cap
            # or clean owned process/serial completion.
            delay=len(gio)==3
            remaining=max(0,min(75 if delay else 45,gio_deadline-time.monotonic()))
            if remaining>0:optional_gio_wait(traces["boot"],remaining,delay)
        stock_requested=packaged is None and os.environ.get("PB_B1_STOCK_ACTUATOR")=="1"
        stock_state="held"
        if stock_requested and source_deadline is not None:
            until=min(time.monotonic()+28,source_deadline)
            while time.monotonic()<until:
                flags=traces["boot"].flags()
                if flags["capped"] or flags["read_error"] or flags["eof"] or flags["stock_actuator_held"]:break
                if flags["stock_actuator_pass"]:stock_state="stock_unit_preflight_observed";break
                time.sleep(.05)
        if media is not None and source_deadline is not None:
            until=min(time.monotonic()+25,source_deadline)
            while time.monotonic()<until:
                counts,bad,eof=traces["boot"].media_snapshot()
                if bad or eof or any(counts.values()):break
                time.sleep(.05)
        qmp.close();qmp=None
        proc.terminate()
        try:proc.wait(timeout=5)
        except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=5);raise RuntimeError("guest did not terminate cleanly")
        serial.finish(5)
        if gio is not None or deferred_requested or stock_requested or media is not None:traces["boot"].reader.join(2)
        if stock_requested:
            counts,bad,eof=traces["boot"].stock_snapshot()
            if bad or not eof or counts!={"stock_actuator_pass":1,"stock_actuator_held":0}:stock_state="held"
            stock_stage=None
            if stock_state=="held" and not bad and eof and counts=={"stock_actuator_pass":0,"stock_actuator_held":1}:
                flags=traces["boot"].flags()
                exact=[stage for stage in STOCK_STAGES if flags["stock_stage_"+stage]]
                if len(exact)==1:stock_stage=exact[0]
        print(json.dumps({"qualification":"real_guest_S3_combined_cycle_source_fixture_only","candidate":os.environ["GITHUB_SHA"],
                          "image_sha256":hash_value,"source_manifest_sha256":source_hash,
                          "calibration":calibration,"fixture":fixture},sort_keys=True),flush=True)
        if media is not None:
            counts,bad,eof=traces["boot"].media_snapshot()
            observed=not bad and eof and counts=={"startup_media_pass":1,"startup_media_held":0}
            media_stage=None
            if not observed and not bad and eof and counts=={"startup_media_pass":0,"startup_media_held":1}:
                flags=traces["boot"].flags()
                exact=[stage for stage in MEDIA_STAGES if flags["media_stage_"+stage]]
                if len(exact)==1:media_stage=exact[0]
            print(json.dumps({"qualification":"guest_same_job_pinned_startup_media_readback_only","held_stage":media_stage,
                "state":"observed" if observed else "held","candidate":media[0]["candidate"],
                "tree":media[0]["tree"],"manifest_sha256":media[1],"startup_sha256":media[0]["startup_sha256"],
                "binary_sha256":media[0]["files"]["codex"]["sha256"],"lock_sha256":media[3],"qualifies_recipient":False,
                "qualifies_product":False},sort_keys=True),flush=True)
        if stock_requested:
            print(json.dumps({"qualification":"guest_stock_unit_preflight_diagnostic_only","state":stock_state,"held_stage":stock_stage,
                "candidate":os.environ["GITHUB_SHA"],"source_manifest_sha256":source_hash,
                "mount_diagnostic":traces["boot"].stock_mount_snapshot() if stock_stage is not None and stock_stage.startswith("mount_") else None,
                "codex_startup_bound":False,"qualifies_recipient":False,"qualifies_product":False},sort_keys=True),flush=True)
        if packaged is not None:
            print(json.dumps({"qualification":"real_guest_S3_packaged_owner_fixture_only","candidate":os.environ["GITHUB_SHA"],
                              "package":packaged[0],"manifest_sha256":packaged[1],"proof":result[2]},sort_keys=True),flush=True)
        if ordinary:
            print(json.dumps({"qualification":"real_guest_S3_ordinary_packaged_build_finding_challenge","candidate":os.environ["GITHUB_SHA"],
                              "package":packaged[0],"manifest_sha256":packaged[1],**result[3]},sort_keys=True),flush=True)
        if gio is not None:
            state=optional_gio_result(traces["boot"])
            print(json.dumps({"qualification":"guest_native_logind_read_only_diagnostic_only","state":state,
                              "manifest_sha256":gio[1],"candidate":gio[0]["candidate"],"tree":gio[0]["tree"],
                              "source_sha256":gio[0]["source_sha256"],"binary_sha256":gio[0]["binary_sha256"],
                              "actual_read_only":state=="read_only_native_preflight_closed",
                              "inhibitor_acquired":False,"monitoring_enabled":False,"qualifies_product":False},
                             sort_keys=True),flush=True)
            if len(gio)==3:
                delay_state=optional_delay_result(traces["boot"])
                observed=delay_state=="no_work_native_delay_lease_closed"
                print(json.dumps({"qualification":"guest_native_logind_no_work_delay_diagnostic_only","state":delay_state,
                    "manifest_sha256":gio[1],"candidate":gio[0]["candidate"],"tree":gio[0]["tree"],
                    "source_sha256":gio[0]["source_sha256"],"binary_sha256":gio[0]["binary_sha256"],
                    "actual_read_only":state=="read_only_native_preflight_closed","inhibitor_acquired":observed,
                    "inhibitor_released":observed,"monitoring_enabled":False,"owner_worker_exercised":False,
                    "sleep_exercised":False,"qualifies_product":False},sort_keys=True),flush=True)
        if broker_control is not None:
            print(json.dumps({"qualification":"guest_private_broker_control_diagnostic_only",
                              "state":broker_control,"qualifies_product":False,
                              "whole_broker_loss_accounted":False,"delegated_kernel_observed":False,**broker_detail},
                             sort_keys=True),flush=True)
        if tracefs_control is not None:
            observed=tracefs_control=="synthetic_loss_calibration_observed"
            # Report category cardinalities and zero-loss/overflow class only.
            print(json.dumps({"qualification":"guest_private_tracefs_diagnostic_only",
                              "state":tracefs_control,"qualifies_product":False,
                              "positive_syscall_event_categories":6 if observed else None,
                              "positive_process_event_categories":2 if observed else None,
                              "positive_loss_count":0 if observed else None,
                              "forced_overrun_observation":"held_due_to_loss" if observed else "unknown",
                              "fd_object_causality_qualified":False,"stock_broker_causality_qualified":False,**tracefs_detail},
                             sort_keys=True),flush=True)
        if deferred_requested:
            state,stage=deferred_result(traces['boot'],broker_control=='synthetic_controls_observed' and tracefs_control=='synthetic_loss_calibration_observed')
            observed=state=='private_deferred_stock_control_observed'
            print(json.dumps({'qualification':'guest_private_deferred_stock_control_diagnostic_only','state':state,'stage':stage,
                              'one_request':observed,'caller_terminal_before_effect':observed,'fd_identity_and_canary':observed,
                              'service_terminal':observed,'finite_queue_effect_once':observed,'system_bus_qualified':False,
                              'whole_broker_loss_accounted':False,'qualifies_product':False},sort_keys=True),flush=True)
        if fd_causality is not None:
            print(json.dumps({"qualification":"guest_private_finite_fd_causality_diagnostic_only",
                              "state":fd_causality,"stage":fd_stage,
                              "objects":2 if fd_causality=="finite_fd_causality_observed" else None,
                              "legs_per_object":6 if fd_causality=="finite_fd_causality_observed" else None,
                              "monitor_copies":2 if fd_causality=="finite_fd_causality_observed" else None,
                              "monitor_closed":True if fd_causality=="finite_fd_causality_observed" else None,
                              "whole_broker_loss_accounted":False,"deferred_after_caller_exit":False,
                              "qualifies_product":False},sort_keys=True),flush=True)
    except BaseException:
        for name,trace in traces.items():
            print(json.dumps({name+"_diagnostic_only":trace.flags()},sort_keys=True),flush=True)
            if name=="boot":
                print(json.dumps({"boot_phase_timing_diagnostic_only":trace.boot_timing()},sort_keys=True),flush=True)
                if packaged is None:print(json.dumps({"source_stage_timing_diagnostic_only":trace.source_timing()},sort_keys=True),flush=True)
                else:print(json.dumps({"packaged_stage_timing_diagnostic_only":trace.packaged_timing()},sort_keys=True),flush=True)
        raise
    finally:
        if qmp:qmp.close()
        if proc.poll() is None:
            proc.terminate()
            try:proc.wait(timeout=5)
            except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=5)
        for trace in traces.values():trace.close()
        if proc.stdout:proc.stdout.close()


# Actual independently reviewed packaged + ordinary S3 proof, job161056094434.
# Prior feasibility only; every new candidate must independently re-prove
# strict source/packaged/ordinary same-cycle predicates. Explicit opt-in.
REVIEWED_ORDINARY_BASE_PROOF={'base': '5b842a3a53b8541562081cad1d4f3c07126787f3',
 'job_id': 161056094434,
 'mandatory_outcome': 'success',
 'optional_terminal': 'qualified_fixture_only',
 'packaged': {'candidate': '5298320e7d6254625255c7f2ee594ef321de41c4',
              'manifest_sha256': '06454260fed2a7061e6dfdc85c4095a464ad1b1b6ed6079c6253096c6c8a82d9',
              'package': {'architecture': 'amd64',
                          'candidate': '5298320e7d6254625255c7f2ee594ef321de41c4',
                          'engine_sha256': '9027c064640d4047fa9ce57cae8a642f5b25936e35cbc8fece80091b6008ac6d',
                          'engine_size': 24415648,
                          'package': 'product-brain',
                          'package_sha256': '5f1928ce716cc0409d6d46cbdf09f8c287c603ad4a82e65a594ce5f157931ddd',
                          'tree': '6458e99f01622fb1bc7166ab09f051088183d8df',
                          'version': '0.0.3'},
              'proof': {'before_ack': True,
                        'cleanup_complete': True,
                        'cold_replay': True,
                        'cycle_id': '0e069e61f64203d2b8920841c976f0995d96760bbeaf24a7c780885e9d2fa586',
                        'engine_sha256': '9027c064640d4047fa9ce57cae8a642f5b25936e35cbc8fece80091b6008ac6d',
                        'expired_worker_denied': True,
                        'fresh_fence': True,
                        'manifest_sha256': '06454260fed2a7061e6dfdc85c4095a464ad1b1b6ed6079c6253096c6c8a82d9',
                        'one_effect_per_job': True,
                        'ordinary_denied': True,
                        'same_owner': True},
              'qualification': 'real_guest_S3_packaged_owner_fixture_only'},
 'preview': '5298320e7d6254625255c7f2ee594ef321de41c4',
 'run_id': 52086824791,
 'source': {'calibration': {'cycle_id': '0e069e61f64203d2b8920841c976f0995d96760bbeaf24a7c780885e9d2fa586',
                            'delay_released_before_sleep': True,
                            'kernel_pm_pair': True,
                            'kernel_success_delta': 1,
                            'logind_signal_pair': True,
                            'same_boot_process': True,
                            'suspend_ms': 69984},
            'candidate': '5298320e7d6254625255c7f2ee594ef321de41c4',
            'fixture': {'commit_before_ack': True,
                        'cycle_id': '0e069e61f64203d2b8920841c976f0995d96760bbeaf24a7c780885e9d2fa586',
                        'delay_released_before_sleep': True,
                        'exact_cold_replay': True,
                        'expired_selected_grant_no_fetch': True,
                        'expired_worker_denied': True,
                        'fresh_fence': True,
                        'journals_unchanged': True,
                        'kernel_pm_pair': True,
                        'kernel_success_delta': 1,
                        'logind_signal_pair': True,
                        'old_worker_same': True,
                        'one_effect_per_job': True,
                        'one_fresh_local_check': True,
                        'overdue_policy_rechecked': True,
                        'same_boot_process': True,
                        'sleep_policy_paused': True,
                        'suspend_ms': 69984},
            'image_sha256': 'ce8aacfc51dca2628edf87901336f21d0443bb9961d8523e727f33d76c2c77e2',
            'qualification': 'real_guest_S3_combined_cycle_source_fixture_only',
            'source_manifest_sha256': '7f9df04d7a4575741a66908181b4584be7b959d82956148f3c77b44d1860e175'},
 'source_head': '820915660c371baa8ef04244a579c8326a377579',
 'tree': '6458e99f01622fb1bc7166ab09f051088183d8df'}


def ordinary_base_admission(record):
    """Admission from an independently reviewed exact actual packaged result.

    The record is disabled until populated from authenticated hosted evidence.
    It establishes prior feasibility only; this run must re-prove every
    source, packaged and ordinary predicate on its own candidate and cycle.
    """
    require(type(record) is dict and set(record)=={"source_head","base","preview","tree","run_id","job_id",
            "source","packaged","optional_terminal","mandatory_outcome"},"ordinary base packaged proof not reviewed")
    for key in ("source_head","base","preview","tree"):
        require(type(record[key]) is str and re.fullmatch(r"[a-f0-9]{40}",record[key]),"ordinary base commit identity")
    require(all(type(record[key]) is int and record[key]>0 for key in ("run_id","job_id")) and
            record["optional_terminal"]=="qualified_fixture_only" and record["mandatory_outcome"] in ("success","failure"),
            "ordinary base terminal evidence")
    source,packaged=record["source"],record["packaged"]
    def hex64(value):return type(value) is str and re.fullmatch(r"[a-f0-9]{64}",value) is not None
    require(type(source) is dict and set(source)=={"qualification","candidate","image_sha256","source_manifest_sha256","calibration","fixture"}
            and source["qualification"]=="real_guest_S3_combined_cycle_source_fixture_only" and source["candidate"]==record["preview"]
            and hex64(source["image_sha256"]) and hex64(source["source_manifest_sha256"]),"ordinary base source identity")
    for phase in ("calibration","fixture"):
        row=source[phase];expected=PHASES[phase+"_pass"]
        require(type(row) is dict and set(row)==expected and hex64(row["cycle_id"]) and
                type(row["suspend_ms"]) is int and 60000<=row["suspend_ms"]<=120000 and
                type(row["kernel_success_delta"]) is int and row["kernel_success_delta"]==1 and
                all(row[key] is True for key in expected-{"cycle_id","suspend_ms","kernel_success_delta"}),
                "ordinary base source proof incomplete")
    require({k:source["fixture"][k] for k in PHASES["calibration_pass"]}==source["calibration"],"ordinary base source cycle mismatch")
    require(type(packaged) is dict and set(packaged)=={"qualification","candidate","package","manifest_sha256","proof"} and
            packaged["qualification"]=="real_guest_S3_packaged_owner_fixture_only" and packaged["candidate"]==record["preview"] and
            hex64(packaged["manifest_sha256"]),"ordinary base packaged identity")
    package=packaged["package"]
    require(type(package) is dict and set(package)=={"candidate","tree","package_sha256","engine_sha256","engine_size","package","version","architecture"} and
            package["candidate"]==record["preview"] and package["tree"]==record["tree"] and
            hex64(package["package_sha256"]) and hex64(package["engine_sha256"]) and
            type(package["engine_size"]) is int and 0<package["engine_size"]<=64*1024**2 and
            (package["package"],package["version"],package["architecture"])==("product-brain","0.0.3","amd64"),
            "ordinary base manifest identity")
    require(hashlib.sha256(json.dumps(package,sort_keys=True,separators=(",",":")).encode("ascii")).hexdigest()==packaged["manifest_sha256"],
            "ordinary base manifest digest")
    proof=packaged["proof"]
    require(type(proof) is dict and set(proof)==PHASES["packaged_pass"] and
            proof["cycle_id"]==source["calibration"]["cycle_id"] and proof["manifest_sha256"]==packaged["manifest_sha256"] and
            proof["engine_sha256"]==package["engine_sha256"] and all(proof[key] is True for key in PACKAGED_PASS_FIELDS),
            "ordinary base packaged proof incomplete")
    # Verify actual public objects in the current local checkout; missing
    # objects hold, not a reason to fabricate or accept unrelated ancestry.
    expected_tree_and_parents=" ".join((record["tree"],record["base"],record["source_head"]))
    require(git("show","-s","--format=%T %P",record["preview"]).decode("ascii").strip()==expected_tree_and_parents,
            "ordinary base preview tree or parents mismatch")
    require(git("rev-parse",record["source_head"]+"^{tree}").decode("ascii").strip()==record["tree"],
            "ordinary base source tree mismatch")
    git("merge-base","--is-ancestor",record["source_head"],"HEAD")


def ordinary_requested():
    requested=os.environ.get("PB_B1_ORDINARY_SUSPEND_REVIEWED")=="1"
    if requested:
        require(os.environ.get("PB_B1_PACKAGED_SUSPEND_REVIEWED")=="1","ordinary proof requires exact package")
        ordinary_base_admission(REVIEWED_ORDINARY_BASE_PROOF)
    return requested


# Explicit test-only option. No default activation or ordinary app route.
# Exact same-job compile receipt, signed source witness and budget are
# required by the existing private host guard and create_iso.
NATIVE_GIO_ORCHESTRATION_REVIEWED=True


def native_gio_requested():
    requested=os.environ.get("PB_B1_NATIVE_GIO_PREFLIGHT_REVIEWED")=="1"
    if requested:
        require(NATIVE_GIO_ORCHESTRATION_REVIEWED is True,"native GIO orchestration not reviewed")
    return requested


def native_delay_requested():
    requested=os.environ.get("PB_B1_NATIVE_GIO_DELAY_REVIEWED")=="1"
    if requested:
        require(native_gio_requested() and os.environ.get("PB_OPTIONAL_MANDATORY_OUTCOME")=="success"
                and os.environ.get("PB_B1_ORDINARY_SUSPEND_REVIEWED")=="1","native delay prerequisite")
    return requested


def main():
    guard()
    host_started=time.monotonic()
    ordinary=ordinary_requested()
    try:native_gio=native_gio_requested()
    except Exception:
        native_gio=False;print("B1_NATIVE_GIO_PREFLIGHT=held_admission",flush=True)
    try:native_delay=native_delay_requested()
    except Exception:
        native_delay=False;print("B1_NATIVE_GIO_DELAY=held_admission",flush=True)
    with tempfile.TemporaryDirectory(prefix="pb-s3-",dir=os.environ["RUNNER_TEMP"]) as tmp:
        root=Path(tmp).resolve()
        require(stat.S_IMODE(root.stat().st_mode)==0o700,"private guest temp required")
        packaged=None
        if os.environ.get("PB_B1_PACKAGED_SUSPEND_REVIEWED")=="1":
            from packaged_transport import create_transport
            packaged=create_transport(root,ROOT,os.environ["GITHUB_SHA"],git("rev-parse","HEAD^{tree}").decode().strip())
        require(not ordinary or packaged is not None,"ordinary proof requires exact package")
        gio=None
        if native_gio:
            try:
                require(packaged is not None and ordinary,"native GIO requires exact ordinary packaged candidate")
                if __package__:
                    from .native_logind_transport import create_iso
                else:
                    from native_logind_transport import create_iso
                gio=create_iso(root,ROOT,os.environ["GITHUB_SHA"],git("rev-parse","HEAD^{tree}").decode().strip())
                if native_delay:gio=(*gio,True)
            except Exception:
                gio=None;print("B1_NATIVE_GIO_PREFLIGHT=held_admission",flush=True)
        media=None
        if os.environ.get("PB_B1_STARTUP_MEDIA_PROBE")=="1" and packaged is None:
            try:
                from protected_recipient_root import create_read_only_probe_media,read_exact
                path=Path(os.environ["RUNNER_TEMP"])/"pb-protected-startup/receipt.json"
                media=create_read_only_probe_media(root,read_exact(path,2048,os.geteuid()),os.environ["PB_B1_STARTUP_SHA256"])
            except Exception:
                media=None;print("B1_STARTUP_MEDIA_PROBE=held_admission",flush=True)
        image,limit=authenticate_image(root);source=seed(root,packaged[1] if packaged else None,ordinary,gio,media)
        launch(root,image,source,limit,packaged,ordinary,gio,host_started+540-20 if gio else None,host_started+19*60-25 if packaged is None else None,media,host_started+540 if packaged is not None else None)
        # Optional producer after the exact guest completes and QEMU is gone.
        if packaged is not None and os.environ.get("PB_B1_SIGNED_IMAGE_REUSE_REVIEWED")=="1":
            try:
                if __package__:
                    from . import signed_image_reuse as reuse
                else:
                    import signed_image_reuse as reuse
                require(reuse.requested(),"image reuse not reviewed")
                # Rehash and signed-manifest verification are optional.
                # Bound in a separately owned local process group: optional
                # cache work must never consume the previously qualified
                # strict ordinary result or the original 9-minute host cap.
                require(host_started+540-time.monotonic()>=50,"image handoff budget held")
                child=subprocess.Popen([sys.executable,str(ROOT/"scripts/b1_guest_suspend/signed_image_reuse.py"),
                                        "--publish",str(root)],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL,start_new_session=True)
                try:status=child.wait(timeout=25)
                except subprocess.TimeoutExpired:
                    try:os.killpg(child.pid,signal.SIGTERM)
                    except ProcessLookupError:pass
                    try:child.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        try:os.killpg(child.pid,signal.SIGKILL)
                        except ProcessLookupError:pass
                        child.wait(timeout=2)
                    raise RuntimeError("image handoff held")
                require(status==0,"image handoff held")
                try:os.killpg(child.pid,0)
                except ProcessLookupError:pass
                else:raise RuntimeError("image handoff child group still present")
                print("B1_SIGNED_IMAGE_REUSE=prepared_same_job",flush=True)
            except Exception:
                print("B1_SIGNED_IMAGE_REUSE=held",flush=True)


if __name__=="__main__":
    def interrupted(_signum,_frame):raise SystemExit("Guest preview interrupted")
    signal.signal(signal.SIGTERM,interrupted)
    if sys.argv[1:]==["--ordinary-admission-only"]:
        guard()
        require(ordinary_requested(),"ordinary proof not requested")
        print("Ordinary reviewed base admission passed; no guest started.",flush=True)
    else:
        require(len(sys.argv)==1,"unexpected guest command")
        main()
