"""Disabled, bounded private stock-bus deferred FD control, guest only.

A stock activation request originates in a live synthetic client. Its service
must receive the exact FD, authenticate the live sender, then wait until that
same client exits before writing the canary. This is not system-bus coverage,
whole broker loss accounting, or evidence about the ordinary desktop.
"""
import json
import os
from pathlib import Path
import re
import select
import socket
import stat
import subprocess
import sys
import tempfile
import time
if __package__:
    from . import broker_dispatch_control as stock
else:
    import broker_dispatch_control as stock

SOURCE=Path('/run/pb-suspend-preview/broker_deferred_control.py')
TEXT=b'pb-deferred-canary'
BUS='org.productbrain.SyntheticDeferred'
OBJ='/org/productbrain/SyntheticDeferred'
FIELDS={'client','sender','serial','device','inode'}
READY_FIELDS={'client','sender','serial','device','inode','service','receiver'}
FINAL_FIELDS=READY_FIELDS|{'caller_terminal','effect_count'}


def require(ok):stock.require(ok)


def guard():
    stock.guest_only();require(os.geteuid()==0 and Path(__file__).resolve()==SOURCE)
    require(subprocess.run(['/usr/bin/systemd-detect-virt','--vm'],capture_output=True,check=True,timeout=5).stdout.strip()==b'qemu')


def root_arg(raw):
    path=Path(raw);require(re.fullmatch(r'/tmp/pb-dispatch-[A-Za-z0-9_]+',raw) is not None and path.resolve()==path)
    info=path.lstat();require(stat.S_ISDIR(info.st_mode) and info.st_uid==os.geteuid() and stat.S_IMODE(info.st_mode)==0o700)
    return path


def put(root,name,value):
    require(name in {'request','ready','release','result'})
    raw=json.dumps(value,separators=(',',':'),sort_keys=True).encode('ascii');require(0<len(raw)<=1024)
    # Write a temporary exclusive file then publish by hardlink. No replacement.
    tmp=root/(name+'.new');fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    try:require(os.write(fd,raw)==len(raw))
    finally:os.close(fd)
    try:os.link(tmp,root/name,follow_symlinks=False)
    finally:tmp.unlink()


def get(root,name):
    require(name in {'request','ready','release','result'})
    fd=os.open(root/name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC)
    try:
        info=os.fstat(fd)
        # Atomic link publication briefly has two names; only the exact
        # writer temporary inode may be pending, never accepted as a receipt.
        if info.st_nlink==2:
            try:tmp=(root/(name+'.new')).lstat()
            except FileNotFoundError:raise FileNotFoundError() from None
            require((tmp.st_dev,tmp.st_ino)==(info.st_dev,info.st_ino));raise FileNotFoundError()
        require(stat.S_ISREG(info.st_mode) and info.st_uid==os.geteuid() and info.st_nlink==1 and stat.S_IMODE(info.st_mode)==0o600 and 0<info.st_size<=1024)
        raw=os.read(fd,1025);require(len(raw)==info.st_size)
    finally:os.close(fd)
    def unique(pairs):
        row={}
        for key,value in pairs:require(key not in row);row[key]=value
        return row
    return json.loads(raw,object_pairs_hook=unique)


def await_record(root,name,seconds=4,tick=lambda:None):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        tick()
        try:return get(root,name)
        except FileNotFoundError:time.sleep(.01)
    raise stock.Held('record_timeout')


def request_shape(row):
    require(type(row) is dict and set(row)==FIELDS and type(row['sender']) is str and stock.UNIQUE.fullmatch(row['sender']))
    require(all(type(row[k]) is int and row[k]>0 for k in FIELDS-{'sender'}) and row['client']>1)
    return row


def ready_shape(row,request):
    require(type(row)is dict and set(row)==READY_FIELDS and {k:row[k] for k in FIELDS}==request)
    require(type(row['service']) is int and row['service']>1 and row['service']!=request['client'] and
            type(row['receiver']) is str and stock.UNIQUE.fullmatch(row['receiver']) and row['receiver']!=request['sender'])
    return row


def final_shape(row,ready):
    require(type(row)is dict and set(row)==FINAL_FIELDS and {k:row[k] for k in READY_FIELDS}==ready and
            row['caller_terminal'] is True and type(row['effect_count']) is int and row['effect_count']==1)
    return row


def client(root,fd):
    guard();import dbus
    bus=stock.connect('unix:path='+str(root/'bus'))
    try:
        require(not bus.name_has_owner(BUS));info=os.fstat(fd);require(stat.S_ISSOCK(info.st_mode))
        call=dbus.lowlevel.MethodCallMessage(BUS,OBJ,BUS,'DeferredTransfer')
        call.set_no_reply(True);call.append(dbus.types.UnixFd(fd),signature='h')
        serial=bus.send_message(call);require(type(serial) is int and serial>0);bus.flush()
        request={'client':os.getpid(),'sender':str(bus.get_unique_name()),'serial':serial,'device':info.st_dev,'inode':info.st_ino}
        request_shape(request);put(root,'request',request)
        ready=ready_shape(await_record(root,'ready'),request)
        require(await_record(root,'release')=={'service':ready['service'],'client':request['client']})
    finally:bus.close();os.close(fd)


def service(root):
    guard();import dbus
    import dbus.service
    from dbus.mainloop.glib import DBusGMainLoop
    from gi.repository import GLib
    bus=stock.connect(os.environ.get('DBUS_STARTER_ADDRESS',''),DBusGMainLoop())
    name=dbus.service.BusName(BUS,bus=bus,do_not_queue=True);loop=GLib.MainLoop();completed=[]
    class Control(dbus.service.Object):
        @dbus.service.method(BUS,in_signature='h',out_signature='',sender_keyword='sender',message_keyword='message')
        def DeferredTransfer(self,descriptor,sender=None,message=None):
            fd=descriptor.take();pidfd=None
            try:
                require(not completed and message.get_no_reply())
                request=request_shape(await_record(root,'request'))
                require(str(sender)==request['sender'] and message.get_serial()==request['serial'])
                pid=int(bus.call_blocking('org.freedesktop.DBus','/org/freedesktop/DBus','org.freedesktop.DBus',
                        'GetConnectionUnixProcessID','s',(sender,),timeout=2))
                require(pid==request['client']);pidfd=os.pidfd_open(pid)
                require(not select.select([pidfd],[],[],0)[0]);info=os.fstat(fd)
                require(stat.S_ISSOCK(info.st_mode) and (info.st_dev,info.st_ino)==(request['device'],request['inode']))
                ready={**request,'service':os.getpid(),'receiver':str(bus.get_unique_name())};ready_shape(ready,request);put(root,'ready',ready)
                require(select.select([pidfd],[],[],4)[0])
                require(os.write(fd,TEXT)==len(TEXT));completed.append(True)
                put(root,'result',{**ready,'caller_terminal':True,'effect_count':1})
                GLib.idle_add(lambda:(loop.quit(),False)[1])
            finally:
                if pidfd is not None:os.close(pidfd)
                os.close(fd)
    obj=Control(name,OBJ);GLib.timeout_add_seconds(8,lambda:(loop.quit(),False)[1]);loop.run();require(completed==[True]);bus.flush();bus.close()


def stop_child(process):
    # All children stay in the supervisor's dedicated session/group. Only
    # these direct owned Popen handles are signalled here; the outer guest
    # wrapper can bound the whole group even if cleanup itself fails.
    if process is None or process.poll() is not None:return
    process.terminate()
    try:process.wait(timeout=2)
    except subprocess.TimeoutExpired:process.kill();process.wait(timeout=2);raise stock.Held('cleanup held') from None


def control():
    guard();import dbus
    from dbus.mainloop.glib import DBusGMainLoop
    from gi.repository import GLib
    daemon=stock.trusted('/usr/bin/dbus-daemon');python=stock.trusted('/usr/bin/python3')
    with tempfile.TemporaryDirectory(prefix='pb-dispatch-',dir='/tmp') as directory:
        root=root_arg(directory);services=root/'services';services.mkdir(mode=0o700)
        (services/(BUS+'.service')).write_text('[D-BUS Service]\nName='+BUS+'\nExec='+str(python)+' '+str(SOURCE)+' --service '+directory+'\n')
        address='unix:path='+directory+'/bus';config=root/'bus.conf'
        config.write_text('<busconfig><type>session</type><listen>'+address+'</listen><auth>EXTERNAL</auth><servicedir>'+str(services)+'</servicedir><policy context="default"><allow send_destination="*"/><allow receive_sender="*"/><allow own="*"/></policy></busconfig>')
        env={'PATH':'/usr/bin:/bin','HOME':directory,'TMPDIR':directory,'LANG':'C','PYTHONDONTWRITEBYTECODE':'1'}
        broker=child=monitor=None;service_pidfd=None
        a,b=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
        try:
            broker=subprocess.Popen([str(daemon),'--nofork','--config-file='+str(config)],cwd=root,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=False)
            deadline=time.monotonic()+3
            while not(root/'bus').exists():require(broker.poll() is None and time.monotonic()<deadline);time.sleep(.01)
            # Dedicated private monitor, fixed headers only. No whole-bus claim.
            monitor=stock.connect(address,DBusGMainLoop());rows=[];overflow=[]
            def capture(_,message):
                if message.get_type()==dbus.lowlevel.MESSAGE_TYPE_METHOD_CALL and (message.get_interface(),message.get_member(),message.get_path())==(BUS,'DeferredTransfer',OBJ):
                    if len(rows)<4:rows.append((str(message.get_sender()),str(message.get_destination()),message.get_serial(),message.get_no_reply()))
                    else:overflow.append(True)
            monitor.add_message_filter(capture)
            monitor.call_blocking('org.freedesktop.DBus','/org/freedesktop/DBus','org.freedesktop.DBus.Monitoring','BecomeMonitor','asu',([],0),timeout=2)
            context=GLib.MainContext.default()
            def tick():
                for _ in range(16):
                    if not context.pending():break
                    context.iteration(False)
                require(not overflow)
            identity=os.fstat(a.fileno());child=subprocess.Popen([str(python),str(SOURCE),'--client',directory,str(a.fileno())],cwd=root,env=env,pass_fds=(a.fileno(),),stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=False);a.close()
            request=request_shape(await_record(root,'request',tick=tick));require(request['client']==child.pid and (request['device'],request['inode'])==(identity.st_dev,identity.st_ino))
            ready=ready_shape(await_record(root,'ready',tick=tick),request);service_pidfd=os.pidfd_open(ready['service'])
            require(child.poll() is None and not select.select([service_pidfd],[],[],0)[0] and ready['service'] not in (broker.pid,os.getpid()))
            require(not(root/'result').exists() and not select.select([b],[],[],0)[0])
            put(root,'release',{'service':ready['service'],'client':child.pid});require(child.wait(timeout=4)==0)
            final_shape(await_record(root,'result',tick=tick),ready)
            b.settimeout(2);require(b.recv(64)==TEXT)
            require(select.select([service_pidfd],[],[],3)[0]);tick()
            require(rows==[(request['sender'],BUS,request['serial'],True)] and not overflow)
            # Close the observer's possible copy before checking sender EOF.
            monitor.close();monitor=None
            # Query through a separate exact private connection after service exit.
            query=stock.connect(address)
            try:
                deadline=time.monotonic()+2
                while query.name_has_owner(BUS):
                    require(time.monotonic()<deadline and broker.poll() is None);time.sleep(.01)
                # No extra observable effect or open sender. This is finite only.
                require(b.recv(64)==b'')
            finally:query.close()
        finally:
            if service_pidfd is not None:os.close(service_pidfd)
            a.close();b.close()
            try:
                if monitor is not None:monitor.close()
            finally:
                try:
                    stop_child(child)
                finally:
                    stop_child(broker)
    return {'state':'private_deferred_stock_control_observed','one_request':True,'caller_terminal_before_effect':True,
            'fd_identity_and_canary':True,'service_terminal':True,'finite_queue_effect_once':True,
            'system_bus_qualified':False,'whole_broker_loss_accounted':False,'qualifies_product':False}


if __name__=='__main__':
    try:
        if len(sys.argv)==3 and sys.argv[1]=='--service':service(root_arg(sys.argv[2]))
        elif len(sys.argv)==4 and sys.argv[1]=='--client':client(root_arg(sys.argv[2]),int(sys.argv[3]))
        elif len(sys.argv)==1:print(json.dumps(control(),sort_keys=True),flush=True)
        else:raise stock.Held()
    except Exception:
        if len(sys.argv)==1:print('{"state":"held","qualifies_product":false}',flush=True)
        raise SystemExit(1) from None
