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


# Stock Linux v6.8 kernel/trace/trace_syscalls.c prints enter argument
# values as bare %%lx and exit return as 0x%%lx, regardless of success.
# include/trace/events/sched.h defines these exact lifecycle payloads.
LIFE_FORK=re.compile(r'^sched_process_fork: comm=.{1,16} pid=([0-9]+) child_comm=.{1,16} child_pid=([0-9]+)$')
LIFE_EXEC=re.compile(r'^sched_process_exec: filename=(\S+) pid=([0-9]+) old_pid=([0-9]+)$')
LIFE_EXIT=re.compile(r'^sched_process_exit: comm=.{1,16} pid=([0-9]+) prio=-?[0-9]+$')
DOMAIN_ENTER=re.compile(r'^sys_(socket|socketpair)\(family: ([0-9a-f]{1,16}), type: [0-9a-f]{1,16}, protocol: [0-9a-f]{1,16}(, usockvec: [0-9a-f]{1,16})?\)$')
DOMAIN_EXIT=re.compile(r'^sys_(socket|socketpair) -> 0x([0-9a-f]{1,16})$')
ORDERED=re.compile(r'^\s*.+?-([0-9]+)\s+\[([0-9]+)\]\s+.*?([0-9]+)\.([0-9]{1,9}):\s+(.*)$')
DOMAIN_FIELDS=('af_unix','af_inet','af_inet6','other')
DOMAIN_PREFIXES=('sys_socket(', 'sys_socketpair(', 'sys_socket ->','sys_socketpair ->','sys_enter_socket','sys_exit_socket')
CONNECT_PREFIXES=('sys_connect(', 'sys_connect ->','sys_enter_connect','sys_exit_connect')
CONNECT_ENTER=re.compile(r'^sys_connect\(fd: [0-9a-f]{1,16}, uservaddr: [0-9a-f]{1,16}, addrlen: [0-9a-f]{1,16}\)$')
CONNECT_EXIT=re.compile(r'^sys_connect -> 0x([0-9a-f]{1,16})$')


def family_event(payload):
    entry=DOMAIN_ENTER.fullmatch(payload)
    if entry:
        op,family,tail=entry.groups();require((op=='socketpair')==(tail is not None))
        return op,{'1':'af_unix','2':'af_inet','a':'af_inet6'}.get(format(int(family,16),'x'),'other'),None
    result=DOMAIN_EXIT.fullmatch(payload)
    if result:
        op,value=result.groups();return op,None,bool(int(value,16)&(1<<63))
    raise trace.Held('domain_grammar_held')


def owned_lifecycle(raw,private,prefixes):
    """Private exact driver/descendant lineage; event prefixes are fixed."""
    require(prefixes in (DOMAIN_PREFIXES,CONNECT_PREFIXES))
    require(type(private)is dict and set(private)=={'driver_pid','product_pids'} and type(private['driver_pid'])is int and private['driver_pid']>1 and
            type(private['product_pids'])is list and len(private['product_pids'])==2 and all(type(pid)is int and pid>1 and pid!=private['driver_pid'] for pid in private['product_pids']))
    parse_inventory(raw)  # strict full-window header/counter/known event gate
    active={};generations={};parent={};ended=set();forked=set();domain=[];roots=[];driver=None
    previous_stamp=-1;previous_cpu=None;previous_relevant=False
    def born(pid,ancestor=None,observed=False):
        require(pid not in active);generation=generations.get(pid,0)+1;generations[pid]=generation
        key=(pid,generation);active[pid]=key;parent[key]=ancestor
        if observed:forked.add(key)
        return key
    def current(pid):
        if pid in active:return active[pid]
        require(pid not in generations)  # reuse requires an exact observed fork
        return born(pid)
    for line in raw.splitlines():
        if not line.strip() or line.startswith('#'):continue
        match=ORDERED.fullmatch(line);require(match is not None)
        raw_pid,cpu,sec,frac,payload=match.groups();pid=int(raw_pid)
        stamp=int(sec)*10**9+int(frac.ljust(9,'0'));require(stamp>=previous_stamp)
        relevant=payload.startswith(('sched_process_',*prefixes))
        require(stamp!=previous_stamp or cpu==previous_cpu or not(relevant or previous_relevant))
        previous_stamp,previous_cpu,previous_relevant=stamp,cpu,relevant
        if payload.startswith('sched_process_fork:'):
            row=LIFE_FORK.fullmatch(payload);require(row is not None)
            par,child=map(int,row.groups());require(par==pid and child>0 and child!=par)
            born(child,current(par),True)
        elif payload.startswith('sched_process_exec:'):
            row=LIFE_EXEC.fullmatch(payload);require(row is not None)
            filename,new,old=row.groups();require(int(new)==int(old)==pid and pid>0)
            key=current(pid)
            if pid==private['driver_pid'] and filename=='/usr/bin/python3':
                require(driver is None and key in forked);driver=key
            if filename=='/usr/bin/productbrain':
                require(driver is not None and key in forked and parent[key]==driver and len(roots)<2 and pid==private['product_pids'][len(roots)] and key not in roots)
                roots.append(key)
        elif payload.startswith('sched_process_exit:'):
            row=LIFE_EXIT.fullmatch(payload);require(row is not None and int(row.group(1))==pid and pid>0)
            key=current(pid);ended.add(key);del active[pid]
        elif payload.startswith(prefixes):
            domain.append((current(pid),payload))
    require(driver is not None and driver in ended and len(roots)==2 and all(root in ended for root in roots))
    # Roots' exact observed births include pre-exec activity; fixed ancestry
    # permits PID reuse only as a new generation with a different parent.
    # Parents precede children in insertion order; linear bounded projection.
    owned=set();rootset=set(roots)
    for key,ancestor in parent.items():
        if key in rootset or ancestor in owned:owned.add(key)
    require(owned and owned<=ended)
    return owned,domain


def direct_socket_taxonomy(raw,private):
    """Exact two driver-bound product generations; never publishes identities."""
    owned,domain=owned_lifecycle(raw,private,DOMAIN_PREFIXES)
    attempts={name:0 for name in DOMAIN_FIELDS};failed={name:0 for name in DOMAIN_FIELDS};pending={}
    for key,payload in domain:
        if key not in owned:continue
        op,family,error=family_event(payload)
        if family is not None:
            require(key not in pending);pending[key]=(op,family);attempts[family]+=1
        else:
            require(key in pending and pending[key][0]==op);_,family=pending.pop(key)
            if error:failed[family]+=1
    require(not pending and sum(attempts.values())>0)
    return {'state':'finite_direct_socket_domains_observed','stage':'none','product_execs':2,'owned_task_generations':len(owned),
            'attempts':attempts,'failed_attempts':failed,'provider_trace_observed':False,'qualifies_product':False}


CONNECT_HELD_STAGES=frozenset({'clock_unavailable','negative_control_unavailable','lineage_or_grammar_held'})


def connect_held(stage='lineage_or_grammar_held'):
    require(stage in CONNECT_HELD_STAGES)
    return {'state':'held','stage':stage,'product_execs':None,'owned_task_generations':None,
            'attempts':None,'returned_zero':None,'returned_negative':None,'async_or_interrupted':None,
            'endpoint_qualified':False,'delegated_qualified':False,'provider_trace_observed':False,'qualifies_product':False}


def direct_connect_inventory(raw,private):
    """Pair actual owned connect syscalls, never infer endpoint or FD object."""
    import errno
    owned,events=owned_lifecycle(raw,private,CONNECT_PREFIXES)
    attempts=zero=negative=async_or_interrupted=0;pending=set()
    for key,payload in events:
        if key not in owned:continue
        if CONNECT_ENTER.fullmatch(payload):
            require(key not in pending);pending.add(key);attempts+=1
        else:
            result=CONNECT_EXIT.fullmatch(payload);require(result is not None and key in pending)
            pending.remove(key);value=int(result.group(1),16)
            if value==0:zero+=1
            else:
                require((1<<64)-4095<=value<(1<<64));negative+=1
                if (1<<64)-value in (errno.EALREADY,errno.EINPROGRESS,errno.EINTR):
                    async_or_interrupted+=1
    require(not pending and attempts==zero+negative)
    return {'state':'finite_direct_connect_syscalls_observed','stage':'none','product_execs':2,
            'owned_task_generations':len(owned),'attempts':attempts,'returned_zero':zero,
            'returned_negative':negative,'async_or_interrupted':async_or_interrupted,
            'endpoint_qualified':False,'delegated_qualified':False,'provider_trace_observed':False,'qualifies_product':False}


DOMAIN_HELD_STAGES=frozenset({'clock_unavailable','positive_domain_unavailable','lineage_or_grammar_held'})

def domain_held(stage='lineage_or_grammar_held'):
    require(stage in DOMAIN_HELD_STAGES)
    return {'state':'held','stage':stage,'product_execs':None,'owned_task_generations':None,'attempts':None,'failed_attempts':None,'provider_trace_observed':False,'qualifies_product':False}


def control(read_fd):
    try:
        if os.read(read_fd,1)!=b'Y':os._exit(2)
        os.close(read_fd)
        # Local socket creation only; no connect/send to any address.
        for family in (socket.AF_INET,socket.AF_INET6):
            try:
                with socket.socket(family,socket.SOCK_STREAM):pass
            except OSError:pass
        a,b=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
        with a,b:
            if a.sendmsg([b'x'])!=1 or b.recvmsg(1)[0]!=b'x':os._exit(2)
        os._exit(0)
    except BaseException:os._exit(2)


def read_inventory(instance,before,*,include_raw=False):
    require(trace.bounded(instance/'tracing_on').strip()=='0')
    losses=trace.delta(before,trace.stats(instance));require(not any(losses.values()))
    raw=trace.bounded(instance/'trace',MAX_TEXT)
    counts,tasks=parse_inventory(raw)
    return (counts,tasks,raw) if include_raw else (counts,tasks)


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
    counts,tasks,raw=read_inventory(instance,before,include_raw=True)
    for name in ('socketpair','sendmsg','recvmsg'):
        for part in ('enter','exit'):
            event='sys_'+part+'_'+name;require(tasks.get((pid,event))==1 and counts[event]==1)
    trace.write(instance,'set_event_pid','')
    require(trace.bounded(instance/'set_event_pid').strip() in ('','no pid'))
    # Exact positive domain decoding, including attempts that failed. A new
    # decoder shape holds taxonomy without discarding the prior calibration.
    try:
        attempted=[];pending=None
        for line in raw.splitlines():
            row=trace.RECORD.match(line)
            if row and row.group(2).startswith(('sys_socket(', 'sys_socketpair(', 'sys_socket ->','sys_socketpair ->','sys_enter_socket','sys_exit_socket')):
                require(int(row.group(1))==pid)
                op,family,error=family_event(row.group(2))
                if family is not None:
                    require(pending is None);pending=op;attempted.append(family)
                else:require(pending==op);pending=None
        return pending is None and sorted(attempted)==sorted(('af_inet','af_inet6','af_unix'))
    except (trace.Held,ValueError):return False


def optional_negative_connect(instance):
    # The signed GUI-only inventory authenticates this module before import.
    # A clean unavailable calibration stays separate; unknown cleanup aborts
    # rather than contaminating the later real product trace.
    if __package__:
        from . import negative_connect_control as negative
    else:
        import negative_connect_control as negative
    negative.clean_window(instance)
    try:
        result=negative.run(instance)
    except negative.CleanupHeld:raise
    except (trace.Held,OSError,ValueError):
        result=negative.held()
    negative.clean_window(instance)
    return negative.validate_result(result)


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
        # Cross-CPU ancestry requires synchronized trace clock; unsupported
        # clocks hold only taxonomy, not the existing storage/trace witness.
        global_clock=False
        try:
            trace.write(instance,'trace_clock','global')
            global_clock='[global]' in trace.bounded(instance/'trace_clock').split()
        except OSError:pass
        domain_calibrated=positive(instance)
        negative_connect=optional_negative_connect(instance)
        before=phase_begin(instance)
        try:
            result=launch()
            private=result.pop('private_trace_binding',None) if type(result)is dict else None
            require(type(result) is dict and result.get('state')=='ordinary_empty_storage_observed' and
                    result.get('zero_imported_sample_records') is True and result.get('quit_writer_released') is True and
                    result.get('ordinary_reopen_empty') is True and result.get('qualifies_product') is False)
            #Finite post-Quit observation, not proof that all delegated queues drained.
            time.sleep(2)
        finally:trace.write(instance,'tracing_on','0')
        counts,_,raw=read_inventory(instance,before,include_raw=True)
        taxonomy=domain_held('clock_unavailable' if not global_clock else 'positive_domain_unavailable' if not domain_calibrated else 'lineage_or_grammar_held')
        if global_clock and domain_calibrated:
            try:taxonomy=direct_socket_taxonomy(raw,private)
            except (trace.Held,ValueError,KeyError,TypeError):pass
        connect=connect_held('clock_unavailable' if not global_clock else
            'negative_control_unavailable' if negative_connect['state']!='denied_loopback_connect_observed' else 'lineage_or_grammar_held')
        if global_clock and negative_connect['state']=='denied_loopback_connect_observed':
            try:connect=direct_connect_inventory(raw,private)
            except (trace.Held,ValueError,KeyError,TypeError):pass
        require(all(counts[name]>0 for name in ('sched_process_exec','sched_process_exit','sys_enter_socket')))
        return {'state':'ordinary_storage_and_syscall_window_observed_routes_held',
                'ordinary':result,'positive_socket_control':True,'trace_loss_zero':True,'event_counts':counts,
                'post_quit_observation_seconds':2,'direct_socket_taxonomy':taxonomy,'negative_connect_control':negative_connect,'direct_connect_inventory':connect,'fd_object_causality_qualified':False,
                'delegated_queue_drain_qualified':False,'provider_trace_observed':False,'qualifies_product':False}
    finally:
        try:
            trace.write(instance,'tracing_on','0');trace.write(instance,'events/enable','0')
        finally:instance.rmdir()
