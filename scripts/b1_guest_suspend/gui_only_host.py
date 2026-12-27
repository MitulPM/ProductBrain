"""Disabled optional second same-job GUI-only witness. No S3 or acceptance."""
import base64
import json
import os
from pathlib import Path
import re
import resource
import select
import signal
import stat
import subprocess
import tempfile
import time
if __package__:
    from . import host,gui_orchestration as o,gui_offline_bundle as bundle
else:
    import host
    import gui_orchestration as o
    import gui_offline_bundle as bundle

GUI_ONLY_REVIEWED=True
GUEST_PATH='scripts/b1_guest_suspend/gui_only_guest.py'
PATHS=tuple(sorted(set(o.HOST_PAYLOAD_PATHS)|{GUEST_PATH}))
MARKER=b'PB_GUI_ONLY_RESULT '
TERMINAL=b'PB_GUI_ONLY_TERMINAL'
MAX_SERIAL=8192


def now():return int(Path('/proc/uptime').read_text().split()[0].split('.')[0])


def admit():
    host.guard();o.require(GUI_ONLY_REVIEWED is True and os.environ.get(o.REVIEW_FLAG)=='1' and
                          os.environ.get('PB_OPTIONAL_MANDATORY_OUTCOME')=='success')
    start=os.environ.get('PB_NATIVE_JOB_START_SECONDS','');cap=os.environ.get('PB_GUI_ONLY_CAP_SECONDS','')
    o.require(start.isdigit() and cap.isdigit());start=int(start);cap=int(cap)
    began=now();return start,began,o.budget_seconds(start,began,cap,reviewed=True)


def source_files(reader):
    files=[];entries=[];total=0
    for path in PATHS:
        raw=reader(path);name=Path(path).name;total+=len(raw)
        o.require(type(raw)is bytes and 0<len(raw)<=3*1024**2 and total<=3*1024**2 and name not in {e[0] for e in entries})
        entries.append([name,o.digest(raw)])
        files.append({'path':str(o.ROOT/name),'owner':'root:root','permissions':'0644','encoding':'b64','content':base64.b64encode(raw).decode('ascii')})
    manifest=o.canonical(entries)
    files.append({'path':str(o.ROOT/'manifest.json'),'owner':'root:root','permissions':'0644','encoding':'b64','content':base64.b64encode(manifest).decode('ascii')})
    return files,manifest


def bootcmd(raw,sha,source):
    o.require(o.parse_admission(raw,sha)['source_manifest_sha256']==source)
    encoded=base64.b64encode(raw).decode('ascii');o.require(re.fullmatch(r'[A-Za-z0-9+/=]+',encoded))
    # No runtime path/string comes from guest records other than checked canonical base64+hex.
    return ('set -eu; [ "$(id -u)" = 0 ]; '
            '[ "$(cat /sys/class/dmi/id/product_serial)" = "ProductBrain-B1-Suspend-Guest ds=nocloud" ]; '
            '[ "$(ls -1 /sys/class/net)" = lo ]; mkdir -m 700 /run/pb-gui-only-once; '
            'timeout 10 /usr/bin/systemd-run --no-block --unit=pb-gui-only '
            '--property="After=cloud-config.service dbus.service" --property="Requires=cloud-config.service dbus.service" '
            '--property=Type=exec --property=Restart=no --property=StandardOutput=tty --property=TTYPath=/dev/ttyS1 --property=StandardError=null '
            '/usr/bin/python3 /run/pb-suspend-preview/gui_only_guest.py '+encoded+' '+sha+' '+source+' >/dev/null 2>&1')


def seed(root,files,manifest,raw,sha):
    command=bootcmd(raw,sha,o.digest(manifest))
    config={'users':[],'disable_root':True,'ssh_pwauth':False,'package_update':False,'package_upgrade':False,
            'bootcmd':[['/bin/sh','-c',host.OFFLINE_BOOTCMD],['/bin/sh','-c',command]],'write_files':files}
    (root/'user-data').write_text('#cloud-config\n'+json.dumps(config,separators=(',',':'))+'\n')
    (root/'meta-data').write_text('instance-id: pb-b1-gui-only\nlocal-hostname: pb-b1-gui-only\n')
    (root/'network-config').write_text('version: 2\nethernets: {}\n')
    host.checked(['cloud-localds','--network-config',str(root/'network-config'),str(root/'seed.img'),str(root/'user-data'),str(root/'meta-data')],timeout=30)
    o.require((root/'seed.img').stat().st_size<=10*1024**2)
    names=host.checked(['isoinfo','-R','-f','-i',str(root/'seed.img')],capture_output=True).stdout.splitlines()
    o.require(sorted(names)==[b'/meta-data',b'/network-config',b'/user-data'])
    for name in ('meta-data','network-config','user-data'):
        o.require(host.checked(['isoinfo','-R','-i',str(root/'seed.img'),'-x','/'+name],capture_output=True).stdout==(root/name).read_bytes())
    (root/'seed.img').chmod(0o400)


def qemu_args(root):
    # Dedicated GUI only guest: no S3, firmware debug, or arbitrary host disk.
    return ['qemu-system-x86_64','-machine','pc-q35-8.2,accel=tcg','-cpu','max','-smp','2','-m','3072','-nic','none',
            '-nodefaults','-no-user-config','-display','none','-monitor','none','-serial','null','-serial','stdio',
            '-smbios','type=1,serial='+host.SERIAL,'-qmp',f'unix:{root/"qmp.sock"},server=on,wait=off',
            '-drive',f'file={root/"work.qcow2"},format=qcow2,if=none,id=osdisk','-device','virtio-blk-pci,drive=osdisk,bootindex=1',
            '-drive',f'file={root/"seed.img"},format=raw,if=none,id=seed,readonly=on','-device','virtio-blk-pci,drive=seed',
            '-drive',f'file={root/"gui.iso"},format=raw,if=none,id=gui,readonly=on','-device','virtio-blk-pci,drive=gui','-no-reboot']


def receipt(raw,record,admission_sha):
    rows=raw.splitlines();o.require(len(rows)==2 and rows[0].startswith(MARKER) and rows[1]==TERMINAL)
    value=o.unique_json(rows[0][len(MARKER):],4096)
    if value=={'state':'held','qualifies_product':False}:
        o.require(value['qualifies_product'] is False);return value
    expected={'state':'ordinary_storage_observed_privacy_held','candidate':record['candidate'],'tree':record['tree'],
              'source_manifest_sha256':record['source_manifest_sha256'],'package_sha256':record['package_sha256'],
              'engine_sha256':record['engine_sha256'],'bundle_sha256':record['bundle_sha256'],'admission_sha256':admission_sha,
              'positive_socket_control':True,'trace_loss_zero':True,'zero_imported_sample_records':True,
              'quit_writer_released':True,'ordinary_reopen_empty':True,'provider_trace_observed':False,'qualifies_product':False,
              'direct_socket_taxonomy':o.validate_taxonomy(value.get('direct_socket_taxonomy') if type(value)is dict else None),
              'negative_connect_control':o.validate_negative_connect(value.get('negative_connect_control') if type(value)is dict else None)}
    expected['direct_connect_inventory']=o.validate_connect_inventory(value.get('direct_connect_inventory') if type(value)is dict else None,expected['negative_connect_control'])
    o.require(type(value)is dict and value==expected and all(type(value[k])is type(v) for k,v in expected.items()))
    return expected


def launch(root,record,sha,file_limit,deadline):
    o.require(time.monotonic()<deadline)
    host.checked(['qemu-img','create','-f','qcow2','-F','qcow2','-b',str(root/host.IMAGE_NAME),str(root/'work.qcow2')],timeout=20)
    qmp_path=root/'qmp.sock';o.require(len(os.fsencode(qmp_path))<104)
    env={'PATH':os.defpath,'HOME':str(root),'TMPDIR':str(root),'LANG':'C'}
    def cap():resource.setrlimit(resource.RLIMIT_FSIZE,(file_limit,file_limit))
    proc=subprocess.Popen(qemu_args(root),cwd=root,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                          close_fds=True,start_new_session=False,preexec_fn=cap)
    qmp=None;result=None;raw=b''
    try:
        boot_deadline=min(deadline,time.monotonic()+30)
        while not qmp_path.exists():o.require(proc.poll() is None and time.monotonic()<boot_deadline);time.sleep(.1)
        o.require(stat.S_ISSOCK(qmp_path.lstat().st_mode));qmp=host.QMP(qmp_path,proc.pid)
        o.require(qmp.execute('query-status').get('status')=='running')
        while time.monotonic()<deadline:
            o.require(proc.poll() is None)
            if not select.select([proc.stdout],[],[],min(.25,max(0,deadline-time.monotonic())))[0]:continue
            chunk=os.read(proc.stdout.fileno(),MAX_SERIAL+1-len(raw));o.require(chunk);raw+=chunk;o.require(len(raw)<=MAX_SERIAL)
            if TERMINAL+b'\n' in raw or TERMINAL+b'\r\n' in raw:
                result=receipt(raw,record,sha);break
        o.require(result is not None and qmp.execute('query-status').get('status')=='running')
    except BaseException:
        if proc.stdout:proc.stdout.close()
        raise
    finally:
        try:
            if qmp is not None:qmp.close()
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill();proc.wait(timeout=5)
                    if proc.stdout:proc.stdout.close()
                    raise o.Held('GUI guest cleanup held') from None
    try:
        # Terminal line is provisional until the owned QEMU process is gone
        # and the private serial stream reaches EOF. Extra/duplicate/trailing
        # data can never be hidden by stopping at the first marker.
        end=time.monotonic()+2
        while True:
            o.require(time.monotonic()<end and len(raw)<=MAX_SERIAL)
            o.require(bool(select.select([proc.stdout],[],[],max(0,end-time.monotonic()))[0]))
            chunk=os.read(proc.stdout.fileno(),MAX_SERIAL+1-len(raw))
            if not chunk:break
            raw+=chunk
        o.require(receipt(raw,record,sha)==result)
        return result
    finally:
        if proc.stdout:proc.stdout.close()


def mandatory_artifact_identity():
    runner=Path(os.environ['RUNNER_TEMP']).resolve(strict=True)
    paths=(runner/'prb013-install/candidate.deb',host.ROOT/'desktop/src-tauri/generated/productbrain-engine')
    expected=(os.environ.get('PB_OPTIONAL_PACKAGE_SHA'),os.environ.get('PB_OPTIONAL_ENGINE_SHA'))
    for path,sha in zip(paths,expected,strict=True):
        o.require(type(sha)is str and o.SHA.fullmatch(sha))
        info=path.lstat();o.require(info.st_uid==os.geteuid() and not info.st_mode&0o022)
        o.require(bundle.digest(path,bundle.MAX_PACKAGE)[0]==sha)
    return expected


def select_image(root):
    fresh=lambda:o.at('image_fresh_authenticated',lambda:host.authenticate_image(root))
    if os.environ.get('PB_B1_SIGNED_IMAGE_REUSE_REVIEWED')!='1':return fresh()
    if __package__:from . import signed_image_reuse as reuse
    else:import signed_image_reuse as reuse
    def contract():
        o.require(reuse.requested())
        runner=Path(os.environ['RUNNER_TEMP']).resolve(strict=True)
        cache=runner/reuse.CACHE;pending=runner/(reuse.CACHE+'.pending')
        o.require(not os.path.lexists(pending))
        return runner,cache
    runner,cache=o.at('image_cache_contract',contract)
    # Fresh signed acquisition only when no previous handoff exists. A
    # malformed, foreign or partial cache is never treated as a cache miss.
    if os.path.lexists(cache):return o.at('image_cache_reverify',lambda:reuse.consume(root,runner,os.environ,host.verify_image))
    return fresh()


def main():
    start,began,cap=o.at('admission',admit);deadline=time.monotonic()+cap-10
    package,engine=o.at('artifact',mandatory_artifact_identity)
    with o.at('private_root',lambda:tempfile.TemporaryDirectory(prefix='pbg-',dir=os.environ['RUNNER_TEMP'])) as tmp:
        root=Path(tmp).resolve();o.at('private_root',lambda:o.require(stat.S_IMODE(root.stat().st_mode)==0o700))
        image,limit=o.at('image_selection',lambda:select_image(root))
        base=o.at('image_source_binding',lambda:host.image_hash((root/'SHA256SUMS').read_text(),host.IMAGE_MANIFEST))
        o.at('artifact_recheck',lambda:o.require(mandatory_artifact_identity()==(package,engine)))
        _,prepared=o.at('bundle',lambda:o.prepare_host(root,host.ROOT,image_sha=image,base_sha=base,package_sha=package,engine_sha=engine,
                                   job_start=start,now=began,outer_remaining=cap))
        files,manifest=o.at('source_inventory',lambda:source_files(lambda path:host.git('show','HEAD:'+path)))
        remaining=min(cap-(now()-began),int(deadline-time.monotonic()))-30
        raw,sha=o.at('budget_seal',lambda:o.seal_host(prepared,manifest,remaining=remaining))
        o.at('seed',lambda:seed(root,files,manifest,raw,sha))
        record=o.at('guest_launch',lambda:o.parse_admission(raw,sha))
        result=o.at('guest_launch',lambda:launch(root,record,sha,limit,min(deadline,time.monotonic()+record['guest_budget_seconds'])))
        # Never publish the image, package, GUI data, raw serial or trace.
        if result=={'state':'held','qualifies_product':False}:return o.held_projection('guest_reported_held')
        return result


if __name__=='__main__':
    def interrupted(_signum,_frame):raise SystemExit('GUI witness interrupted')
    signal.signal(signal.SIGTERM,interrupted)
    try:
        o.require(len(os.sys.argv)==1)
        print(json.dumps(main(),sort_keys=True),flush=True)
    except o.StageHeld as error:
        print(json.dumps(o.held_projection(error.stage),sort_keys=True),flush=True)
        raise SystemExit(1) from None
    except Exception:
        print(json.dumps(o.held_projection('unknown'),sort_keys=True),flush=True)
        raise SystemExit(1) from None
