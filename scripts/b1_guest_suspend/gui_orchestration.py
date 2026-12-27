"""Disabled exact same-job GUI admission/receipt contract, not a launcher.

Future reviewed host/guest wiring must supply the existing authenticated
source manifest and outer hard timeout. Nothing executes on import; no workflow
or public artifact. Even an exact observed GUI receipt leaves privacy held.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess

ROOT=Path('/run/pb-suspend-preview')
REVIEW_FLAG='PB_B1_GUI_OFFLINE_PROVISION_REVIEWED'
HARD_JOB_SECONDS=64*60
RESERVE_SECONDS=255
MAX_OPTIONAL_SECONDS=840
MIN_GUI_SECONDS=720
MAX_ADMISSION=4096
SHA=re.compile(r'[0-9a-f]{64}\Z')
COMMIT=re.compile(r'[0-9a-f]{40}\Z')
HOST_PAYLOAD_PATHS=(
    'scripts/b1_guest_suspend/gui_orchestration.py',
    'scripts/b1_guest_suspend/gui_offline_bundle.py',
    'scripts/b1_guest_suspend/pinned_ubuntu_keyring.py',
    'scripts/b1_guest_suspend/gui_offline_guest.py',
    'scripts/b1_guest_suspend/gui_first_launch_driver.py',
    'scripts/b1_guest_suspend/gui_first_launch_storage.py',
    'scripts/b1_guest_suspend/gui_first_launch_observer.py',
    'scripts/b1_guest_suspend/negative_connect_control.py',
    'scripts/b1_guest_suspend/tracefs_calibration.py',
    'scripts/smoke_linux_ordinary_gui.py',
)
GUEST_PAYLOAD_NAMES=frozenset(Path(path).name for path in HOST_PAYLOAD_PATHS)
ADMISSION_FIELDS=frozenset({'candidate','tree','image_sha256','base_sha256','package_sha256','engine_sha256',
                            'bundle_sha256','source_manifest_sha256','driver_sha256','driver_size','budget_seconds','guest_budget_seconds'})


class Held(ValueError):pass


HOST_STAGES=frozenset({'admission','artifact','private_root','image_selection','image_cache_contract','image_cache_reverify',
    'image_fresh_authenticated','image_source_binding','artifact_recheck','bundle','bundle_admission','bundle_signed_image_recheck',
    'bundle_import','bundle_signed_files','bundle_signer','bundle_image_rehash','bundle_source_binding','bundle_iso_binding',
    'bundle_sums_file','bundle_signature_file','bundle_manifest_file','bundle_keyring_pinned','bundle_archive_keyring_pinned',
    'bundle_transfer','bundle_package_inventory','bundle_package_archive','bundle_apt_config','bundle_apt_update','bundle_indexes',
    'bundle_image_status','bundle_solver','bundle_download','bundle_iso','source_inventory','budget_seal','seed','guest_launch','guest_reported_held','unknown'})
class StageHeld(Held):
    def __init__(self,stage):
        self.stage=stage if stage in HOST_STAGES else 'unknown'
        super().__init__('GUI qualification held')


def at(stage,operation):
    require(stage in HOST_STAGES)
    try:return operation()
    except StageHeld:raise
    except Exception:raise StageHeld(stage) from None


def held_projection(stage):
    return {'state':'held','stage':stage if stage in HOST_STAGES else 'unknown','qualifies_product':False}


def require(ok):
    if not ok:raise Held('GUI orchestration held')


def digest(raw):return hashlib.sha256(raw).hexdigest()


def canonical(value):return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=True).encode('ascii')


def unique_json(raw,maximum):
    require(type(raw) is bytes and 0<len(raw)<=maximum)
    def unique(pairs):
        row={}
        for key,value in pairs:require(key not in row);row[key]=value
        return row
    try:return json.loads(raw,object_pairs_hook=unique)
    except (ValueError,UnicodeError,RecursionError):raise Held('GUI orchestration held') from None


def budget_seconds(job_start,now,outer_remaining,*,reviewed):
    # Host monotonic uptime seconds only; guest clocks are not interchangeable.
    require(reviewed is True and all(type(x) is int for x in (job_start,now,outer_remaining)) and
            0<=job_start<=now and 0<outer_remaining<=MAX_OPTIONAL_SECONDS)
    remaining=min(MAX_OPTIONAL_SECONDS,outer_remaining,HARD_JOB_SECONDS-(now-job_start)-RESERVE_SECONDS)
    require(remaining>=MIN_GUI_SECONDS)
    return remaining


def admission_bytes(record):
    require(type(record) is dict and set(record)==ADMISSION_FIELDS)
    require(all(type(record[k]) is str and COMMIT.fullmatch(record[k]) for k in ('candidate','tree')))
    require(all(type(record[k]) is str and SHA.fullmatch(record[k]) for k in ADMISSION_FIELDS-{'candidate','tree','driver_size','budget_seconds','guest_budget_seconds'}))
    require(type(record['driver_size']) is int and 0<record['driver_size']<=128*1024**2 and
            type(record['budget_seconds']) is int and MIN_GUI_SECONDS<=record['budget_seconds']<=MAX_OPTIONAL_SECONDS and
            type(record['guest_budget_seconds']) is int and 360<=record['guest_budget_seconds']<=record['budget_seconds'])
    raw=canonical(record);require(len(raw)<=MAX_ADMISSION);return raw


def parse_admission(raw,expected_sha):
    require(type(expected_sha) is str and SHA.fullmatch(expected_sha) and type(raw) is bytes and digest(raw)==expected_sha)
    record=unique_json(raw,MAX_ADMISSION);require(admission_bytes(record)==raw);return record


def payload_binding(raw,record):
    require(digest(raw)==record['source_manifest_sha256'])
    rows=unique_json(raw,65536);require(type(rows) is list and 0<len(rows)<250)
    found={}
    for row in rows:
        require(type(row) is list and len(row)==2 and all(type(x) is str for x in row))
        name,sha=row;require(name not in found and SHA.fullmatch(sha));found[name]=sha
    require(GUEST_PAYLOAD_NAMES<=set(found) and found['smoke_linux_ordinary_gui.py']==record['driver_sha256'])
    return found


def prepare_host(root,checkout,*,image_sha,base_sha,package_sha,engine_sha,job_start,now,outer_remaining):
    """Future explicit bounded host caller only; not invoked by source tests.

    Host must arm its existing hard timeout around acquisition+guest lifetime.
    Signed cloud image and manifest must already exist in exact private root.
    """
    def helpers():
        if __package__:
            from . import host,gui_offline_bundle as bundle,gui_offline_transport as transport
        else:
            import host
            import gui_offline_bundle as bundle
            import gui_offline_transport as transport
        return host,bundle,transport
    host,bundle,transport=at('bundle_import',helpers)
    root=Path(root);checkout=Path(checkout)
    def admit_bundle():
        host.guard()
        cap=budget_seconds(job_start,now,outer_remaining,reviewed=os.environ.get(REVIEW_FLAG)=='1')
        runner=Path(os.environ['RUNNER_TEMP']).resolve(strict=True)
        require(root.resolve()==root and root.parent==runner and root.stat().st_uid==os.geteuid() and stat.S_IMODE(root.stat().st_mode)==0o700)
        for key in (image_sha,base_sha,package_sha,engine_sha):require(type(key)is str and SHA.fullmatch(key))
        return cap
    cap=at('bundle_admission',admit_bundle)
    sums=root/'SHA256SUMS';signature=root/'SHA256SUMS.gpg';manifest=root/host.IMAGE_MANIFEST
    # Preserve the exact independent file checks; reveal only the fixed
    # boundary, never the actual path, mode, bytes or filesystem error.
    at('bundle_sums_file',lambda:bundle.digest(sums,65536))
    at('bundle_signature_file',lambda:bundle.digest(signature,65536))
    at('bundle_manifest_file',lambda:bundle.digest(manifest,65536))
    def signed_image():
        if __package__:
            from .pinned_ubuntu_keyring import snapshot
        else:
            from pinned_ubuntu_keyring import snapshot
        with snapshot(root,'cloud') as keyring:
            env={'PATH':'/usr/bin:/bin','HOME':str(root),'LANG':'C'}
            return at('bundle_signed_image_recheck',lambda:subprocess.run(['/usr/bin/gpgv','--status-fd','1','--keyring',str(keyring),str(signature),str(sums)],capture_output=True,check=True,timeout=10,env=env))
    checked=at('bundle_keyring_pinned',signed_image)
    def signer():
        valid=[line.split() for line in checked.stdout.decode('ascii').splitlines() if line.startswith('[GNUPG:] VALIDSIG ')]
        require(len(valid)==1 and valid[0][2]==host.SIGNER)
    at('bundle_signer',signer)
    def image_rehash():
        signed=sums.read_text();require(host.image_hash(signed)==image_sha and host.image_hash(signed,host.IMAGE_MANIFEST)==base_sha and
                                      bundle.digest(manifest,65536)[0]==base_sha and bundle.digest(root/host.IMAGE_NAME,800*1024**2)[0]==image_sha)
    at('bundle_image_rehash',image_rehash)
    def source_binding():
        candidate=os.environ['GITHUB_SHA'];tree=host.git('rev-parse','HEAD^{tree}').decode().strip()
        driver=host.git('show','HEAD:scripts/smoke_linux_ordinary_gui.py');require(0<len(driver)<=128*1024**2)
        return candidate,tree,driver
    candidate,tree,driver=at('bundle_source_binding',source_binding)
    iso,bundle_sha=at('bundle_transfer',lambda:transport.create_gui_bundle(root,checkout,manifest,base_sha,package_sha,engine_sha,image_sha))
    at('bundle_iso_binding',lambda:require(iso==root/'gui.iso' and iso.resolve()==iso and stat.S_IMODE(iso.stat().st_mode)==0o400))
    return iso,{'candidate':candidate,'tree':tree,'image_sha256':image_sha,'base_sha256':base_sha,'package_sha256':package_sha,
                'engine_sha256':engine_sha,'bundle_sha256':bundle_sha,'driver_sha256':digest(driver),'driver_size':len(driver),'budget_seconds':cap}


def seal_host(prepared,source_manifest_raw,*,remaining,already_booted=False):
    # Caller constructs exact tracked source manifest before boot command;
    # admission travels separately with its digest, avoiding a circular hash.
    require(type(remaining) is int and MIN_GUI_SECONDS<=prepared.get('budget_seconds',0)<=MAX_OPTIONAL_SECONDS)
    # Budget can shrink after acquisition; refuse if too little guest headroom.
    require(type(already_booted)is bool and remaining>=(360 if already_booted else 540) and remaining<=prepared['budget_seconds'])
    record={**prepared,'source_manifest_sha256':digest(source_manifest_raw),'guest_budget_seconds':remaining}
    raw=admission_bytes(record);payload_binding(source_manifest_raw,record)
    return raw,digest(raw)


def validate_taxonomy(value):
    fields={'state','stage','product_execs','owned_task_generations','attempts','failed_attempts','provider_trace_observed','qualifies_product'}
    require(type(value)is dict and set(value)==fields and value['provider_trace_observed'] is False and value['qualifies_product'] is False)
    if value['state']=='held':
        require(type(value['stage'])is str and value['stage'] in {'clock_unavailable','positive_domain_unavailable','lineage_or_grammar_held'})
        require(all(value[k] is None for k in ('product_execs','owned_task_generations','attempts','failed_attempts')))
    else:
        require(value['state']=='finite_direct_socket_domains_observed' and value['stage']=='none' and type(value['product_execs'])is int and value['product_execs']==2 and
                type(value['owned_task_generations'])is int and 2<=value['owned_task_generations']<=1000000)
        keys={'af_unix','af_inet','af_inet6','other'}
        for name in ('attempts','failed_attempts'):
            require(type(value[name])is dict and set(value[name])==keys and all(type(n)is int and 0<=n<=1000000 for n in value[name].values()))
        require(0<sum(value['attempts'].values())<=1000000 and all(value['failed_attempts'][k]<=value['attempts'][k] for k in keys))
    return value


def validate_negative_connect(value):
    if __package__:
        from . import negative_connect_control as negative
    else:
        import negative_connect_control as negative
    try:return negative.validate_result(value)
    except negative.trace.Held:raise Held("GUI negative control receipt held") from None


def validate_connect_inventory(value,negative):
    if __package__:from . import gui_first_launch_observer as observer
    else:import gui_first_launch_observer as observer
    expected=observer.connect_held()
    require(type(value)is dict and set(value)==set(expected))
    require(all(value[key] is False for key in ('endpoint_qualified','delegated_qualified','provider_trace_observed','qualifies_product')))
    if value['state']=='held':
        require(type(value['stage'])is str and value['stage'] in observer.CONNECT_HELD_STAGES
                and value==observer.connect_held(value['stage']))
    else:
        require(negative['state']=='denied_loopback_connect_observed'
                and value['state']=='finite_direct_connect_syscalls_observed' and value['stage']=='none'
                and type(value['product_execs'])is int and value['product_execs']==2
                and type(value['owned_task_generations'])is int and 2<=value['owned_task_generations']<=1000000)
        require(all(type(value[key])is int and 0<=value[key]<=1000000 for key in
                    ('attempts','returned_zero','returned_negative','async_or_interrupted')))
        require(value['attempts']==value['returned_zero']+value['returned_negative']
                and value['async_or_interrupted']<=value['returned_negative'])
    return value


def validate_receipt(witness,record):
    if __package__:
        from .gui_first_launch_observer import NAMES
    else:
        from gui_first_launch_observer import NAMES
    fields={'state','ordinary','positive_socket_control','trace_loss_zero','event_counts','post_quit_observation_seconds',
            'fd_object_causality_qualified','delegated_queue_drain_qualified','provider_trace_observed','qualifies_product','direct_socket_taxonomy','negative_connect_control','direct_connect_inventory'}
    require(type(witness) is dict and set(witness)==fields and witness['state']=='ordinary_storage_and_syscall_window_observed_routes_held')
    require(witness['positive_socket_control'] is True and witness['trace_loss_zero'] is True and
            type(witness['post_quit_observation_seconds']) is int and witness['post_quit_observation_seconds']==2 and
            all(witness[k] is False for k in ('fd_object_causality_qualified','delegated_queue_drain_qualified','provider_trace_observed','qualifies_product')))
    counts=witness['event_counts'];require(type(counts)is dict and set(counts)==NAMES and
            all(type(n)is int and 0<=n<=1000000 for n in counts.values()) and 0<sum(counts.values())<=1000000)
    require(all(counts[key]>0 for key in ('sched_process_exec','sched_process_exit','sys_enter_socket')))
    ordinary={'state':'ordinary_empty_storage_observed','candidate':record['candidate'],'tree':record['tree'],
              'zero_imported_sample_records':True,'quit_writer_released':True,'ordinary_reopen_empty':True,
              'provider_trace_observed':False,'owned_worker_trace_observed':False,'qualifies_product':False}
    require(type(witness['ordinary']) is dict and witness['ordinary']==ordinary and
            all(type(witness['ordinary'][key]) is type(value) for key,value in ordinary.items()))
    taxonomy=validate_taxonomy(witness['direct_socket_taxonomy'])
    negative=validate_negative_connect(witness['negative_connect_control'])
    connect=validate_connect_inventory(witness['direct_connect_inventory'],negative)
    # Fixed shape only, no raw events, never a privacy/product pass.
    return {'state':'ordinary_storage_observed_privacy_held','candidate':record['candidate'],'tree':record['tree'],
            'source_manifest_sha256':record['source_manifest_sha256'],'package_sha256':record['package_sha256'],
            'engine_sha256':record['engine_sha256'],'bundle_sha256':record['bundle_sha256'],
            'positive_socket_control':True,'trace_loss_zero':True,'zero_imported_sample_records':True,
            'quit_writer_released':True,'ordinary_reopen_empty':True,'provider_trace_observed':False,'qualifies_product':False,
            'direct_socket_taxonomy':taxonomy,'negative_connect_control':negative,'direct_connect_inventory':connect}


def run_guest(raw,expected_sha,verified_source_sha,*,reviewed=False):
    """Future root-only reviewed guest caller, never CLI or ordinary API."""
    require(reviewed is True and Path(__file__).resolve()==ROOT/'gui_orchestration.py')
    import gui_offline_guest as gui
    from guest import verify_payload
    gui.guest_guard();record=parse_admission(raw,expected_sha)
    require(record['source_manifest_sha256']==verified_source_sha)
    verify_payload(ROOT,verified_source_sha)
    manifest=(ROOT/'manifest.json').read_bytes();payload_binding(manifest,record)
    witness=gui.run(record['bundle_sha256'],record['base_sha256'],record['package_sha256'],record['engine_sha256'],record['image_sha256'],observed={
        'preview':record['candidate'],'tree':record['tree'],'driver_sha':record['driver_sha256'],'driver_size':record['driver_size']})
    return validate_receipt(witness,record)
