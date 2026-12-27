"""Disabled, same-interval guest-only process/network syscall inventory.

Records a strict bounded zero-loss tracefs window around the existing ordinary
GUI storage witness. Does NOT prove endpoint, FD-object, delegated request or
provider absence. Every such route remains held until causally reconciled.
No raw traces or per-task identities leave the private guest.
"""
import os
from pathlib import Path
import re
import secrets
import socket
import signal
import time
if __package__:
    from . import tracefs_calibration as trace
else:
    import tracefs_calibration as trace

SOURCE=Path('/run/pb-suspend-preview/gui_first_launch_observer.py')
SYSCALLS=('socket','socketpair','connect','bind','listen','accept','accept4','sendto','sendmsg','sendmmsg',
          'recvfrom','recvmsg','recvmmsg','shutdown','dup','dup2','dup3','fcntl','close','close_range',
          'execve','execveat','clone','clone3','fork','vfork','io_uring_setup','io_uring_enter','io_uring_register')
EVENTS=tuple(('syscalls','sys_'+part+'_'+name) for name in SYSCALLS for part in ('enter','exit'))+tuple(
    ('sched',name) for name in ('sched_process_fork','sched_process_exec','sched_process_exit'))
NAMES={event for _,event in EVENTS}
BUFFER_KIB=16384
MAX_TEXT=64*1024*1024
WINDOW_HEADER=re.compile(r'^#\s*entries-in-buffer/entries-written:\s*([0-9]+)/([0-9]+)\s+#P:[0-9]+\s*$')
DIRECT=re.compile(r'^sys_([a-z0-9_]+)(\(|\s+->\s+)')
NAMED=re.compile(r'^(sys_(?:enter|exit)_[a-z0-9_]+|sched_process_(?:fork|exec|exit)):\s')


def require(ok):
    trace.require(ok,'gui_observer_held')


def parse_inventory(raw):
    """Pure parser: strict header, known event rows, exact count; no raw output."""
    counts={name:0 for name in NAMES};tasks={};header=None;total=0
    for line in raw.splitlines():
        match=WINDOW_HEADER.fullmatch(line)
        if match:
            require(header is None);header=tuple(map(int,match.groups()));continue
        if not line.strip() or line.startswith('#'):continue
        match=trace.RECORD.match(line);require(match is not None)
        pid,payload=match.groups();m=NAMED.match(payload)
        if m:event=m.group(1)
        else:
            m=DIRECT.match(payload);require(m is not None)
            name,delimiter=m.groups();event='sys_'+('enter_' if delimiter=='(' else 'exit_')+name
        require(event in NAMES and int(pid)>=0)
        counts[event]+=1;total+=1
        key=(int(pid),event);tasks[key]=tasks.get(key,0)+1
    require(header is not None and header==(total,total) and total>0)
    return counts,tasks


def control(read_fd):
    try:
        if os.read(read_fd,1)!=b'Y':os._exit(2)
        os.close(read_fd)
        a,b=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
        with a,b:
            if a.sendmsg([b'x'])!=1 or b.recvmsg(1)[0]!=b'x':os._exit(2)
        os._exit(0)
    except BaseException:os._exit(2)


def read_inventory(instance,before):
    require(trace.bounded(instance/'tracing_on').strip()=='0')
    losses=trace.delta(before,trace.stats(instance));require(not any(losses.values()))
    return parse_inventory(trace.bounded(instance/'trace',MAX_TEXT))


def phase_begin(instance):
    trace.write(instance,'trace','');before=trace.stats(instance)
    trace.write(instance,'tracing_on','1');require(trace.bounded(instance/'tracing_on').strip()=='1')
    return before


def positive(instance):
    read_fd,write_fd=os.pipe()
    try:pid=os.fork()
    except BaseException:
        os.close(read_fd);os.close(write_fd);raise
    if pid==0:
        os.close(write_fd);control(read_fd)
    os.close(read_fd);reaped=False
    try:
        trace.write(instance,'set_event_pid',str(pid))
        require(trace.bounded(instance/'set_event_pid').split()==[str(pid)])
        before=phase_begin(instance)
        require(os.write(write_fd,b'Y')==1)
        status=trace.wait_child(pid);reaped=True;require(status==0)
    finally:
        os.close(write_fd);trace.write(instance,'tracing_on','0')
        if not reaped:
            try:os.kill(pid,signal.SIGKILL)
            except ProcessLookupError:pass
            os.waitpid(pid,0)
    counts,tasks=read_inventory(instance,before)
    for name in ('socketpair','sendmsg','recvmsg'):
        for part in ('enter','exit'):
            event='sys_'+part+'_'+name;require(tasks.get((pid,event))==1 and counts[event]==1)
    trace.write(instance,'set_event_pid','')
    require(trace.bounded(instance/'set_event_pid').strip() in ('','no pid'))


def observe(launch):
    """Future explicitly admitted guest caller; actual launch, no acceptance."""
    trace.guest_guard();require(Path(__file__).resolve()==SOURCE)
    instance=trace.ROOT/'instances'/('pb-b1-gui-'+secrets.token_hex(8));instance.mkdir(mode=0o700)
    try:
        trace.write(instance,'tracing_on','0');trace.write(instance,'current_tracer','nop')
        require(trace.bounded(instance/'current_tracer').strip()=='nop')
        for name,value in (('options/event-fork','0'),('options/overwrite','1')):
            trace.write(instance,name,value);require(trace.bounded(instance/name).strip()==value)
        trace.write(instance,'events/enable','0')
        ids=set()
        for group,event in EVENTS:
            path='events/'+group+'/'+event
            number=int(trace.bounded(instance/path/'id').strip());require(number>0 and number not in ids);ids.add(number)
            trace.write(instance,path+'/enable','1');require(trace.bounded(instance/path/'enable').strip()=='1')
        trace.write(instance,'buffer_size_kb',str(BUFFER_KIB))
        size=int(trace.bounded(instance/'buffer_size_kb').strip());require(BUFFER_KIB<=size<=BUFFER_KIB+256)
        positive(instance)
        before=phase_begin(instance)
        try:
            result=launch()
            require(type(result) is dict and result.get('state')=='ordinary_empty_storage_observed' and
                    result.get('zero_imported_sample_records') is True and result.get('quit_writer_released') is True and
                    result.get('ordinary_reopen_empty') is True and result.get('qualifies_product') is False)
            #Finite post-Quit observation, not proof that all delegated queues drained.
            time.sleep(2)
        finally:trace.write(instance,'tracing_on','0')
        counts,_=read_inventory(instance,before)
        require(all(counts[name]>0 for name in ('sched_process_exec','sched_process_exit','sys_enter_socket')))
        return {'state':'ordinary_storage_and_syscall_window_observed_routes_held',
                'ordinary':result,'positive_socket_control':True,'trace_loss_zero':True,'event_counts':counts,
                'post_quit_observation_seconds':2,'fd_object_causality_qualified':False,
                'delegated_queue_drain_qualified':False,'provider_trace_observed':False,'qualifies_product':False}
    finally:
        try:
            trace.write(instance,'tracing_on','0');trace.write(instance,'events/enable','0')
        finally:instance.rmdir()
