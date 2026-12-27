"""Disposable exact ordinary build-finding S3 witness, never production intake.

The normal authenticated packaged owner receives all product operations. The
trusted canary observer is deliberately separate and holds the workspace lock.
No sleep is requested here. Only fixed state/boolean records leave the guest.
"""
from contextlib import contextmanager, closing, ExitStack
from base64 import b64encode
import hashlib
import importlib.util
import json
import os
import re
import select
import socket
import sqlite3
import stat
import struct
import sys
import time
from pathlib import Path
from uuid import uuid4
from packaged_guest import ROOT, UID, owner, identity, require, sendline, snapshot, line, manifest, sha, ENGINE, EXEC_TMP, executable_identity
from engine.python.workspace_ipc import MAX_DESKTOP_FRAME, _send_frame, _read_frame
from engine.python.workspace_lock import own_workspace
from engine.python.approval_owner import ApprovalOwner

CONTROL=Path('/run/pb-suspend-ordinary')
JOURNAL='local-build-investigations-v1.sqlite3'
OPS={'read_draft','save_draft','add_evidence','prepare_baseline','approve_baseline','read_baseline','prepare_build_checks','approve_build_checks','read_build_checks','read_build_verification_history','prepare_build_investigation','read_build_investigation','run_build_investigation'}
PASS_FIELDS={'same_owners','a_commit_before_ack','a_ack_lost','a_same_receipt','b_expired_worker_denied','b_fence_advanced','one_effect_per_job','cold_replay','foreign_scope_denied','protected_journals_unchanged','cleanup_complete'}

class Peer:
    def __init__(self,ws,runtime,original,token):
        self.ws,self.original,self.token=ws,original,token
        self.record=self.read_record()
        require(self.record['pid']==original[0] and self.record['incarnation']==token,'ordinary identity')
        self.endpoint=runtime/(token+'.sock')
    def read_record(self):
        path=self.ws/'.productbrain.owner.json';info=path.lstat();meta=self.ws.stat()
        require(stat.S_ISREG(info.st_mode) and info.st_uid==UID and stat.S_IMODE(info.st_mode)==0o600 and info.st_nlink==1 and info.st_size<=512,'ordinary owner record')
        record=json.loads(path.read_text())
        require(set(record)=={'workspace','incarnation','pid','desktop_key'} and record['workspace']==f'{meta.st_dev:x}:{meta.st_ino:x}' and type(record['desktop_key']) is str and re.fullmatch(r'[0-9a-f]{32}',record['desktop_key']) is not None,'ordinary owner binding')
        return record
    def request(self,operation,value):
        require(operation in OPS and identity(self.original[0])==self.original and self.read_record()==self.record,'ordinary owner changed')
        nonce=uuid4().hex;conn=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
        try:
            conn.settimeout(5);conn.connect(str(self.endpoint));peer=struct.unpack('3i',conn.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
            require(peer[:2]==(self.original[0],UID),'ordinary peer')
            body={'version':1,'workspace':self.record['workspace'],'incarnation':self.token,'operation':operation,'nonce':nonce,'key':self.record['desktop_key'],'value':value}
            _send_frame(conn,body,MAX_DESKTOP_FRAME)
            return conn,body
        except BaseException:conn.close();raise
    def receive(self,conn,request):
        reply=_read_frame(conn,MAX_DESKTOP_FRAME)
        require(reply=={'version':1,'workspace':request['workspace'],'incarnation':self.token,'operation':request['operation']+'_result','nonce':request['nonce'],'value':reply.get('value')},'ordinary reply binding')
        return reply['value']
    def send(self,operation,value=None):
        conn,request=self.request(operation,value)
        with conn:return self.receive(conn,request)

@contextmanager
def ordinary_owner(engine,ws,runtime,home):
    with owner(engine,ws,runtime,home,temp=EXEC_TMP) as (_,original,token):
        yield Peer(ws,runtime,original,token)

def checkpoint(peer,op,value,state):
    reply=peer.send(op,value);require(reply.get('state')==state,'ordinary precondition '+op);return reply

def initial(peer):
    draft=checkpoint(peer,'read_draft',None,'draft')['record'];cid=draft['body']['active_case']
    case={'id':cid,'name':'Guest comments','condition':'Next invite','outcome':'Guest can comment without adding a seat.'}
    checkpoint(peer,'save_draft',{'revision':draft['revision'],'body':{'title':'Guest access','active_case':cid,'cases':[case]}},'saved')
    saved=checkpoint(peer,'read_draft',None,'draft')['record']
    attached=checkpoint(peer,'add_evidence',{'caption':'Guest access.md','bytes':b64encode(b'Guest comments are allowed.\r\nDo not increase paid seats.\r\n').decode('ascii'),'replaces':None},'added')
    reference=attached['reference'];scope={'product':saved['product'],'case_id':cid}
    baseline={**scope,'draft':saved['draft'],'draft_revision':saved['revision'],'draft_receipt':saved['receipt'],'locators':[{'reference':reference,'start_line':2,'end_line':2}],'metadata':{'conditions':[{'condition':case['condition']}],'outcome':case['outcome'],'protections':{'state':'recorded','items':['The existing paid-seat count stays unchanged.']},'exclusions':{'state':'none','items':[]},'questions':{'state':'unknown','items':[]},'effective_from':'2020-01-01T00:00:00Z','effective_end':{'state':'open'}}}
    preview=checkpoint(peer,'prepare_baseline',baseline,'review_required');recorded=checkpoint(peer,'approve_baseline',{**baseline,'choice':'approve_selected','attempt':uuid4().hex,'review_digest':preview['review_digest']},'recorded')
    checks={**scope,'baseline_receipt':recorded['receipt'],'expected_comment':True,'expected_seats':10}
    preview=peer.send('prepare_build_checks',checks);checked=checkpoint(peer,'approve_build_checks',{**checks,'choice':'approve_checks','attempt':uuid4().hex,'review_digest':preview['review_digest']},'reviewed_checks')
    return {**scope,'baseline_receipt':recorded['receipt'],'check_receipt':checked['check_receipt']},reference

def canaries(ws,scope):
    # Exact signed source manifest includes this existing qualification module.
    path=Path('/run/pb-suspend-preview/tests/test_observed_guest_billing.py')
    spec=importlib.util.spec_from_file_location('pb_ordinary_canary',path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    with own_workspace(str(ws)):
        require(not (ws/'.productbrain.owner.json').exists(),'ordinary incumbent still present')
        meta=ws.stat();binding=f'{meta.st_dev:x}:{meta.st_ino:x}'
        api=ApprovalOwner(ws,workspace_identity=binding,session=uuid4().hex)
        return module.run_disposable_canaries(ws,api,{k:scope[k] for k in ('product','case_id')},scope['check_receipt'])

def protected(ws):
    items={}
    for p in ws.glob('*.sqlite*'):
        if p.name==JOURNAL:continue
        info=p.lstat()
        require(stat.S_ISREG(info.st_mode) and info.st_uid==UID and info.st_nlink==1 and stat.S_IMODE(info.st_mode)==0o600 and 0<=info.st_size<=64*1024**2 and p.name.endswith(('.sqlite','.sqlite3')),'ordinary protected journal shape')
        items[p.name]=sha(p)
        after=p.lstat();require((after.st_dev,after.st_ino,after.st_size)==(info.st_dev,info.st_ino,info.st_size),'ordinary protected journal replaced')
    require({'drafts-v1.sqlite3','evidence-v1.sqlite3','local-approvals-v1.sqlite3'}<=set(items),'ordinary protected inventory')
    return items

def prepare_tenant(engine,label):
    require(label in ('A','B'),'ordinary label')
    area=ROOT/('ordinary-'+label);area.mkdir(mode=0o700)
    ws=area/'org.productbrain.desktop'/'workspace-v1';ws.parent.mkdir(mode=0o700);ws.mkdir(mode=0o700)
    runtime=area/'r';runtime.mkdir(mode=0o700);home=area/'home';home.mkdir(mode=0o700)
    require(not (area/'.productbrain-draft-smoke').exists(),'ordinary marked')
    with ordinary_owner(engine,ws,runtime,home) as peer:scope,reference=initial(peer)
    reports=canaries(ws,scope)
    return ws,runtime,home,scope,reference,reports

def prepare_finding(peer,scope,reports):
    current=checkpoint(peer,'read_build_verification_history',scope,'build_reports')
    require(current==reports and len(current['runs'])==2,'ordinary exact retained reports')
    original=next(r for r in current['runs'] if not r['all_pass']);selected=next(r for r in current['runs'] if r['all_pass'])
    require(original['environment']==selected['environment'] and original['artifact_digest']!=selected['artifact_digest'],'ordinary distinct reports')
    raw={**scope,'original':{k:original[k] for k in ('run','receipt')},'selected':{k:selected[k] for k in ('run','receipt')},'assertion':'billing'}
    require(peer.send('prepare_build_investigation',{**raw,'product':'f'*32})=={'state':'unavailable'},'foreign scope admitted')
    require(peer.send('read_build_investigation',raw)['state']=='not_started' and not (peer.ws/JOURNAL).exists(),'ordinary unstarted journal')
    pending=checkpoint(peer,'prepare_build_investigation',raw,'pending');require(re.fullmatch(r'build-find-[0-9a-f]{64}',pending['id']) is not None,'ordinary job ID')
    require(peer.send('prepare_build_investigation',raw)==pending,'ordinary duplicate prep')
    return raw,pending['id'],original,selected

def binding(peer,job,phase):
    return {'workspace':peer.record['workspace'],'incarnation':peer.token,'pid':peer.original[0],'start':peer.original[1],'job':job,'phase':phase}

def completed(ws,job,fence):
    rows,results=snapshot(ws/JOURNAL)
    require(len(rows)==len(results)==1 and rows[0][:4]==(job,'done',fence,None),'ordinary completed exact fence')
    ident,digest,encoded,receipt=results[0]
    require(ident==job and rows[0][4]==digest and job=='build-find-'+digest,'ordinary result target')
    require(receipt==hashlib.sha256((job+':'+digest+':'+encoded).encode('ascii')).hexdigest(),'ordinary exact receipt')
    return receipt,json.loads(encoded),(rows,results)

def leased(ws,job):
    rows,results=snapshot(ws/JOURNAL)
    require(len(rows)==1 and not results and rows[0][:3]==(job,'leased',1) and type(rows[0][3]) is int and job=='build-find-'+rows[0][4],'ordinary expired attempt')
    return rows[0][3],(rows,results)

def exact_finding(reply,receipt,body,original,selected,reference,job=None):
    require(reply.get('state')=='finding' and (job is None or reply.get('id')==job) and reply.get('receipt')==receipt and reply.get('result')==body and body['original']==original and body['selected']==selected and body['cause']=='unknown' and body['replacement']=='not_established' and body['policy_changed'] is False and any(p['reference']==reference for p in body['baseline']['pins']),'ordinary preserved report/citation')

def fifo_open(label,which,flags):
    require(label in ('A','B') and which in ('ready','release'),'ordinary FIFO selector')
    path=CONTROL/(label+'.'+which);fd=os.open(path,flags|os.O_NONBLOCK|os.O_NOFOLLOW|os.O_CLOEXEC)
    try:
        st=os.fstat(fd);current=path.lstat();require(stat.S_ISFIFO(st.st_mode) and st.st_uid==0 and st.st_gid==UID and stat.S_IMODE(st.st_mode)==0o660 and st.st_nlink==1 and (st.st_dev,st.st_ino)==(current.st_dev,current.st_ino),'ordinary FIFO binding');return fd
    except BaseException:os.close(fd);raise

def ready_wait(fd,deadline):
    while time.monotonic()<deadline:
        try:raw=os.read(fd,2)
        except BlockingIOError:raw=b''
        if raw:
            require(raw==b'R','ordinary barrier bytes');return
        time.sleep(.01)
    raise RuntimeError('ordinary barrier not reached')

def release(label):
    fd=fifo_open(label,'release',os.O_WRONLY)
    try:require(os.write(fd,b'C')==1,'ordinary release')
    finally:os.close(fd)

def command(expected,awake_cap,boot_cap):
    # Fixed commands; both awake and real boot time are bounded, even after S3.
    awake=time.monotonic()+awake_cap;boot=time.clock_gettime(time.CLOCK_BOOTTIME)+boot_cap;data=bytearray()
    def remaining():return min(awake-time.monotonic(),boot-time.clock_gettime(time.CLOCK_BOOTTIME))
    while len(data)<len(expected):
        remain=remaining();require(remain>0 and bool(select.select([sys.stdin.buffer],[],[],remain)[0]),'ordinary command timeout');require(remaining()>0,'ordinary command expired')
        part=os.read(sys.stdin.fileno(),1);require(part,'ordinary command EOF');data.extend(part)
    require(bytes(data)==expected,'ordinary command mismatch')

def controller(engine):
    require(os.geteuid()==UID and os.getegid()==UID and ROOT.resolve()==ROOT and ROOT.stat().st_uid==UID and {p.name for p in Path('/sys/class/net').iterdir()}=={'lo'},'ordinary controller scope')
    a=prepare_tenant(engine,'A');b=prepare_tenant(engine,'B')
    all_data=[]
    with ExitStack() as stack:
        for label,tenant,phase in (('A',a,'postcomplete'),('B',b,'postclaim')):
            ws,runtime,home,scope,reference,reports=tenant
            peer=stack.enter_context(ordinary_owner(engine,ws,runtime,home));raw,job,original,selected=prepare_finding(peer,scope,reports)
            all_data.append((label,tenant,peer,raw,job,original,selected,protected(ws),phase))
        A,B=all_data
        require(A[4]!=B[4] and A[2].original!=B[2].original and A[2].record['workspace']!=B[2].record['workspace'],'ordinary isolated owners')
        sendline(sys.stdout.buffer,{'state':'initialized','bindings':{x[0]:binding(x[2],x[4],x[8]) for x in all_data}})
        command(b'prepare\n',150,150)
        fds=[];sockets=[]
        try:
            for label,tenant,peer,raw,job,original,selected,prior,phase in all_data:
                fd=fifo_open(label,'ready',os.O_RDONLY);fds.append(fd)
                conn,req=peer.request('run_build_investigation',raw);sockets.append((conn,req))
                ready_wait(fd,time.monotonic()+3)
            a_receipt,a_body,a_journal=completed(a[0],A[4],1)
            expires,b_journal=leased(b[0],B[4]);require(time.time_ns()//1_000_000<expires,'ordinary live lease before sleep')
            for conn,req in sockets:require(not select.select([conn],[],[],0)[0],'ordinary premature IPC reply')
            # Disconnect the actual client after commit and before reply.
            a_conn,_=sockets[0];a_conn.shutdown(socket.SHUT_RDWR);a_conn.close()
            sendline(sys.stdout.buffer,{'state':'prepared','expires':expires,'a_commit_before_ack':True,'a_ack_lost':True,'b_leased_fence_one':True})
            command(b'resume\n',15,100)
            require(time.time_ns()//1_000_000>=expires and all(identity(x[2].original[0])==x[2].original for x in all_data),'ordinary owner/expiry changed')
            require(snapshot(a[0]/JOURNAL)==a_journal and snapshot(b[0]/JOURNAL)==b_journal,'ordinary effects changed across S3')
            require(not select.select([sockets[1][0]],[],[],0)[0],'ordinary premature lease reply after S3')
            release('A');release('B')
            b_conn,b_req=sockets[1];require(B[2].receive(b_conn,b_req)=={'state':'unavailable'},'ordinary former attempt admitted');b_conn.close()
            require(leased(b[0],B[4])==(expires,b_journal),'ordinary expired attempt wrote')
            a_finding=checkpoint(A[2],'read_build_investigation',A[3],'finding');exact_finding(a_finding,a_receipt,a_body,A[5],A[6],a[4],A[4])
            require(A[2].send('run_build_investigation',A[3])==a_finding,'ordinary A duplicate effect')
            b_finding=checkpoint(B[2],'run_build_investigation',B[3],'finding');b_receipt,b_body,b_final=completed(b[0],B[4],2);exact_finding(b_finding,b_receipt,b_body,B[5],B[6],b[4],B[4])
            require(B[2].send('run_build_investigation',B[3])==b_finding,'ordinary B duplicate effect')
            for row in all_data:require(protected(row[1][0])==row[7],'ordinary authority journal changed')
            sendline(sys.stdout.buffer,{'state':'released'});command(b'cold\n',60,60)
        finally:
            for conn,req in sockets:conn.close()
            for fd in fds:os.close(fd)
    for row,finding,expected in ((A,a_finding,a_journal),(B,b_finding,b_final)):
        label,tenant,old,raw,job,original,selected,prior,phase=row;ws,runtime,home,scope,reference,reports=tenant
        with ordinary_owner(engine,ws,runtime,home) as cold:
            require(cold.token!=old.token and cold.send('read_build_investigation',raw)==finding and cold.send('run_build_investigation',raw)==finding and cold.send('run_build_investigation',raw)==finding,'ordinary cold repeat')
            require(snapshot(ws/JOURNAL)==expected and protected(ws)==prior,'ordinary cold journal changed')
    sendline(sys.stdout.buffer,{'state':'passed',**{field:True for field in PASS_FIELDS}})

import signal
import subprocess
from packaged_guest import SERIAL, belongs

CONTROL_NAMES={'admission.json','marker.json','A.ready','A.release','B.ready','B.release'}

def root_file(path,value):
    raw=json.dumps(value,sort_keys=True,separators=(',',':')).encode('ascii')
    require(0<len(raw)<=4096,'ordinary root record bound')
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,0o444)
    try:
        require(os.write(fd,raw)==len(raw),'ordinary root record write');os.fchmod(fd,0o444)
    finally:os.close(fd)

def root_dir():
    for path in (Path('/'),Path('/run'),CONTROL):
        info=path.lstat();require(stat.S_ISDIR(info.st_mode) and info.st_uid==0 and info.st_gid==0 and not(info.st_mode&0o022) and path.resolve()==path,'ordinary control ancestor')
    return CONTROL.lstat()

def admission(expected):
    root_dir();path=CONTROL/'admission.json';info=path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid==0 and info.st_gid==0 and stat.S_IMODE(info.st_mode)==0o444 and info.st_nlink==1 and 0<info.st_size<=512,'ordinary admission record')
    require(json.loads(path.read_text())=={'guest':SERIAL,'manifest':expected},'ordinary admission identity')

class OrdinaryGuest:
    def __init__(self,expected):
        require(os.geteuid()==0 and Path('/sys/class/dmi/id/product_serial').read_text().strip()==SERIAL and {p.name for p in Path('/sys/class/net').iterdir()}=={'lo'},'ordinary guest guard')
        require(subprocess.run(['/usr/bin/systemd-detect-virt','--vm'],capture_output=True,timeout=5,check=True).stdout.strip()==b'qemu','ordinary guest VM')
        require(Path(__file__).resolve()==Path('/run/pb-suspend-preview/ordinary_packaged_guest.py'),'ordinary source path')
        for p in (Path('/'),Path('/run')):
            info=p.lstat();require(stat.S_ISDIR(info.st_mode) and info.st_uid==0 and info.st_gid==0 and not(info.st_mode&0o022),'ordinary marker ancestor')
        self.expected=expected;self.evidence=manifest((ROOT/'manifest.json').read_bytes(),expected)
        self.engine=executable_identity(self.evidence,lambda _:None);require(self.engine==ENGINE,'ordinary retained engine')
        self.process=None;self.child=None;self.bindings={};self.control=None;self.initialized=False;self.ready=None;self.released=False;self.started=None;self.pre_sleep_valid=False;self.authenticated_pre_sleep=False
    def start(self):
        require(self.process is None,'ordinary controller already started')
        CONTROL.mkdir(mode=0o755);CONTROL.chmod(0o755);self.control=root_dir()
        root_file(CONTROL/'admission.json',{'guest':SERIAL,'manifest':self.expected})
        self.started=time.monotonic()
        self.process=subprocess.Popen(['/usr/bin/python3',str(Path(__file__).resolve()),'controller',self.expected],cwd=ROOT,env={'PATH':'/usr/bin:/bin','HOME':str(ROOT),'TMPDIR':str(EXEC_TMP),'LANG':'C','PYTHONDONTWRITEBYTECODE':'1'},stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,user=UID,group=UID,extra_groups=[],umask=0o077,start_new_session=True)
        self.child=identity(self.process.pid)
    def initialize(self):
        require(self.process is not None and not self.initialized and identity(self.process.pid)==self.child,'ordinary controller unavailable')
        remaining=90-(time.monotonic()-self.started);require(remaining>0,'ordinary preparation budget')
        result=line(self.process.stdout,remaining);require(type(result) is dict and set(result)=={'state','bindings'} and result['state']=='initialized','ordinary initialization')
        bindings=result['bindings'];require(type(bindings) is dict and set(bindings)=={'A','B'},'ordinary two bindings')
        for label,phase in (('A','postcomplete'),('B','postclaim')):
            row=bindings[label];require(type(row) is dict and set(row)=={'workspace','incarnation','pid','start','job','phase'} and row['phase']==phase and re.fullmatch(r'[0-9a-f]+:[0-9a-f]+',row['workspace']) and re.fullmatch(r'[0-9a-f]{32}',row['incarnation']) and re.fullmatch(r'build-find-[0-9a-f]{64}',row['job']) and type(row['pid']) is int and row['pid']>1 and type(row['start']) is int and row['start']>0,'ordinary marker shape')
            ws=ROOT/('ordinary-'+label)/'org.productbrain.desktop'/'workspace-v1';info=ws.lstat();require(stat.S_ISDIR(info.st_mode) and ws.resolve()==ws and info.st_uid==UID and stat.S_IMODE(info.st_mode)==0o700 and f'{info.st_dev:x}:{info.st_ino:x}'==row['workspace'],'ordinary root binding')
            require(not (ws.parent.parent/'.productbrain-draft-smoke').exists(),'ordinary marked')
            record_path=ws/'.productbrain.owner.json';record_info=record_path.lstat();require(stat.S_ISREG(record_info.st_mode) and record_info.st_uid==UID and stat.S_IMODE(record_info.st_mode)==0o600 and record_info.st_nlink==1 and record_info.st_size<=512,'ordinary record binding')
            record=json.loads(record_path.read_text());require(all(record[k]==row[k] for k in ('pid','workspace','incarnation')) and identity(row['pid'])[:3]==(row['pid'],row['start'],UID),'ordinary owner binding')
            require(belongs(self.process,row['pid']) and os.getpgid(row['pid'])==self.process.pid,'ordinary actual child owner ancestry')
            rows,results=snapshot(ws/JOURNAL);require(len(rows)==1 and rows[0][:4]==(row['job'],'pending',0,None) and not results,'ordinary prepared exact journal')
        require(bindings['A']['pid']!=bindings['B']['pid'] and bindings['A']['workspace']!=bindings['B']['workspace'] and bindings['A']['job']!=bindings['B']['job'],'ordinary no shared owner')
        self.bindings=bindings
        self.check_control()
        for label in ('A','B'):
            for kind in ('ready','release'):
                p=CONTROL/(label+'.'+kind);os.mkfifo(p,0o660);os.chown(p,0,UID);p.chmod(0o660)
        root_file(CONTROL/'marker.json',{'guest':SERIAL,**bindings})
        self.initialized=True
    def check_control(self):
        current=root_dir();require(self.control is not None and (current.st_dev,current.st_ino)==(self.control.st_dev,self.control.st_ino),'ordinary control replaced')
    def prepare(self):
        require(self.initialized and self.ready is None and identity(self.process.pid)==self.child,'ordinary controller not initialized')
        self.process.stdin.write(b'prepare\n');self.process.stdin.flush();r=line(self.process.stdout,8)
        keys={'a_commit_before_ack','a_ack_lost','b_leased_fence_one'}
        require(type(r) is dict and set(r)=={'state','expires'}|keys and r['state']=='prepared' and type(r['expires']) is int and time.time_ns()//1_000_000<r['expires'] and all(r[k] is True for k in keys),'ordinary ready')
        self.ready=r;self.pre_sleep_valid=True;return {k:True for k in keys}
    def _live_lease(self):
        row=self.bindings['B'];path=ROOT/'ordinary-B'/'org.productbrain.desktop'/'workspace-v1'/JOURNAL
        info=path.lstat()
        require(stat.S_ISREG(info.st_mode) and info.st_uid==UID and info.st_nlink==1 and stat.S_IMODE(info.st_mode)==0o600 and identity(row['pid'])[:3]==(row['pid'],row['start'],UID),'ordinary pre-sleep lease identity')
        # The claim transaction is committed before the barrier. A busy or
        # changed journal is held, never a reason to delay stock logind.
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=.1)) as db:
            db.execute("PRAGMA trusted_schema=OFF");db.execute("PRAGMA query_only=ON")
            rows=db.execute("SELECT id,state,fence,expires FROM jobs LIMIT 2").fetchall()
            results=db.execute("SELECT 1 FROM results LIMIT 1").fetchall()
        current=path.lstat()
        require((info.st_dev,info.st_ino)==(current.st_dev,current.st_ino) and rows==[(row['job'],'leased',1,self.ready['expires'])] and not results,'ordinary pre-sleep lease changed')
        return time.time_ns()//1_000_000<self.ready['expires']
    def check_pre_sleep(self,authenticated=False):
        # Recheck at ready emission, then the real authenticated logind signal
        # before its delay inhibitor is released. Once held, never resurrect.
        if not self.pre_sleep_valid:return False
        try:require(self._live_lease(),'ordinary lease already expired')
        except (RuntimeError,OSError,ValueError,KeyError,TypeError,sqlite3.Error):
            self.pre_sleep_valid=False;self.authenticated_pre_sleep=False;return False
        if authenticated:self.authenticated_pre_sleep=True
        return True
    def release(self):
        require(self.ready is not None and self.pre_sleep_valid and self.authenticated_pre_sleep and not self.released and identity(self.process.pid)==self.child and time.time_ns()//1_000_000>=self.ready['expires'],'ordinary real resume boundary')
        self.process.stdin.write(b'resume\n');self.process.stdin.flush();self.released=True
    def collect(self):
        require(self.released and identity(self.process.pid)==self.child,'ordinary controller unavailable')
        require(line(self.process.stdout,20)=={'state':'released'},'ordinary release not terminal')
        self.check_control();(CONTROL/'marker.json').unlink();self.process.stdin.write(b'cold\n');self.process.stdin.flush()
        result=line(self.process.stdout,25);require(result=={'state':'passed',**{k:True for k in PASS_FIELDS}} and all(result[k] is True for k in PASS_FIELDS),'ordinary pass incomplete')
        self.process.stdin.close();require(self.process.wait(timeout=5)==0 and self.process.stdout.read(1)==b'','ordinary cleanup failed')
        for label in ('A','B'):
            area=ROOT/('ordinary-'+label);ws=area/'org.productbrain.desktop'/'workspace-v1'
            require(not (ws/'.productbrain.owner.json').exists() and not any((area/'r').glob('*.sock')),'ordinary owner cleanup incomplete')
        return {k:True for k in PASS_FIELDS}
    def close(self):
        if self.process is not None:
            if self.process.poll() is None:
                require(identity(self.process.pid)==self.child and os.getpgid(self.process.pid)==self.process.pid,'ordinary controller cleanup identity')
                os.killpg(self.process.pid,signal.SIGTERM)
                try:self.process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    require(identity(self.process.pid)==self.child and os.getpgid(self.process.pid)==self.process.pid,'ordinary controller termination identity')
                    os.killpg(self.process.pid,signal.SIGKILL);self.process.wait(timeout=5)
            # A crash before binding or return can leave descendants. Never
            # send to a recycled PID/group: only known same-process identities.
            for row in self.bindings.values():
                try:observed=identity(row['pid'])
                except OSError:continue
                if observed[:3]==(row['pid'],row['start'],UID):
                    require(os.getpgid(row['pid'])==self.process.pid,'ordinary descendant group changed')
                    os.kill(row['pid'],signal.SIGKILL)
                    deadline=time.monotonic()+5
                    while time.monotonic()<deadline:
                        try:still=identity(row['pid'])
                        except OSError:break
                        if still[:3]!=(row['pid'],row['start'],UID):break
                        time.sleep(.05)
                    else:raise RuntimeError('ordinary owner cleanup incomplete')
            # A nonempty former process group is held, never credited. Do
            # not send a signal to a potentially reused group after exit.
            deadline=time.monotonic()+5
            while True:
                try:os.killpg(self.process.pid,0)
                except ProcessLookupError:break
                require(time.monotonic()<deadline,'ordinary process group still present')
                time.sleep(.05)
            if not self.process.stdin.closed:self.process.stdin.close()
            self.process.stdout.close();self.process=None
        if self.control is not None:
            self.check_control();names={p.name for p in CONTROL.iterdir()};require(names<=CONTROL_NAMES,'ordinary cleanup unexpected inventory')
            for name in names:
                path=CONTROL/name;info=path.lstat();require(info.st_uid==0 and info.st_nlink==1 and (stat.S_ISREG(info.st_mode) if name.endswith('.json') else stat.S_ISFIFO(info.st_mode)),'ordinary cleanup shape');path.unlink()
            CONTROL.rmdir();self.control=None

if __name__=='__main__':
    require(len(sys.argv)==3 and sys.argv[1]=='controller','ordinary fixed controller command')
    admission(sys.argv[2]);evidence=manifest((ROOT/'manifest.json').read_bytes(),sys.argv[2]);engine=executable_identity(evidence,lambda _:None);require(engine==ENGINE,'ordinary engine digest')
    controller(engine)
