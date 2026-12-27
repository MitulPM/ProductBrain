//! Test-only next boundary. No caller, app wiring or live host test.
//! The real owner reducer remains authoritative; no work may run using this
//! transport until exact native signals and terminal worker ACK are proven.
use super::*;
use gio::{DBusSignalFlags, DBusCapabilityFlags, FilterId, SignalSubscription};
use glib::variant::Handle;
use std::{os::fd::OwnedFd, sync::{Arc, atomic::{AtomicU8, Ordering}}};

const REVIEWED_DELAY_PROBE:bool=false;
const ARMING:u8=0;
const AWAKE:u8=1;
const SLEEP:u8=2;
const RESUMED:u8=3;
const LOST:u8=4;

struct SignalFence(AtomicU8);
impl SignalFence {
    fn new()->Self{Self(AtomicU8::new(ARMING))}
    fn lose(&self){self.0.store(LOST,Ordering::SeqCst);}
    fn arm(&self)->Result<()>{
        self.0.compare_exchange(ARMING,AWAKE,Ordering::SeqCst,Ordering::SeqCst)
            .map(|_|()).map_err(|_|Hold::Refused)
    }
    fn sleep(&self,value:bool){
        // Before the full ACK + initial owner/sleep recheck even a true
        // signal means the initial snapshot is stale. An exact true/false
        // pair is a terminal resume observation, NOT renewed authority.
        let (from,to)=if value{(AWAKE,SLEEP)}else{(SLEEP,RESUMED)};
        if self.0.compare_exchange(from,to,Ordering::SeqCst,Ordering::SeqCst).is_err(){
            self.lose();
        }
    }
    fn awake(&self)->bool{self.0.load(Ordering::SeqCst)==AWAKE}
}

fn sleep_value(body:&Variant)->Result<bool>{
    if body.type_().as_str()!="(b)"{return Err(Hold::Refused);}
    body.get::<(bool,)>().map(|v|v.0).ok_or(Hold::Refused)
}
fn owner_changed(body:&Variant)->Result<()>{
    if body.type_().as_str()!="(sss)"{return Err(Hold::Refused);}
    let (name,old,new)=body.get::<(String,String,String)>().ok_or(Hold::Refused)?;
    if name!=LOGIN || (!old.is_empty()&&!unique(&old)) || (!new.is_empty()&&!unique(&new)) || old==new {
        return Err(Hold::Refused);
    }
    // Any transition, even a return to the same name later, is terminal.
    Ok(())
}

fn raw_reply(context:&MainContext,outer:&Cancellable,c:&DBusConnection,
             dest:&str,path:&str,iface:&str,method:&str,body:&Variant)->Result<DBusMessage>{
    let call=DBusMessage::new_method_call(Some(dest),path,Some(iface),method);
    call.set_flags(DBusMessageFlags::NO_AUTO_START);
    call.set_body(body);
    let serial=Cell::new(0);
    let reply=phase(context,outer,|cancel,done|serial.set(c.send_message_with_reply(
        &call,DBusSendMessageFlags::NONE,RPC_MS,Some(cancel),done)),drop)?;
    if reply.message_type()!=DBusMessageType::MethodReturn || serial.get()==0
        || reply.reply_serial()!=serial.get() || reply.sender().as_deref()!=Some(dest)
        || c.is_closed(){return Err(Hold::Refused);}
    Ok(reply)
}
fn add_match(context:&MainContext,outer:&Cancellable,c:&DBusConnection,rule:&str)->Result<()>{
    let reply=raw_reply(context,outer,c,DAEMON,DAEMON_PATH,DAEMON,"AddMatch",&(rule,).to_variant())?;
    if reply.num_unix_fds()!=0 || reply.unix_fd_list().is_some() ||
        reply.body().is_some_and(|b|b.type_().as_str()!="()"){return Err(Hold::Refused);}
    Ok(())
}
fn fd_reply(reply:&DBusMessage)->Result<OwnedFd>{
    if reply.num_unix_fds()!=1{return Err(Hold::Refused);}
    let body=reply.body().ok_or(Hold::Refused)?;
    if body.type_().as_str()!="(h)" || body.get::<(Handle,)>()!=Some((Handle(0),)){
        return Err(Hold::Refused);
    }
    let list=reply.unix_fd_list().ok_or(Hold::Refused)?;
    if list.length()!=1{return Err(Hold::Refused);}
    let fd=list.get(0).map_err(|_|Hold::Refused)?;
    let raw=fd.as_raw_fd();
    // Owned duplicate, exact CLOEXEC required; no descriptor transfer,
    // fallback, or unvalidated handle. Stock logind holds a FIFO ref.
    let flags=unsafe{libc::fcntl(raw,libc::F_GETFD)};
    let mut info=std::mem::MaybeUninit::<libc::stat>::uninit();
    if flags<0 || flags&libc::FD_CLOEXEC==0 || unsafe{libc::fstat(raw,info.as_mut_ptr())}!=0{
        return Err(Hold::Refused);
    }
    let info=unsafe{info.assume_init()};
    if info.st_mode&libc::S_IFMT!=libc::S_IFIFO{return Err(Hold::Refused);}
    Ok(fd)
}

// Strict private owner-loop wire contract. Never renderer input, not ordinary
// IPC, and no caller can activate the disabled native probe. One expected
// request is bound to the exact owner incarnation, lifecycle lease and epoch.
#[derive(Clone,Debug,PartialEq,Eq)]
struct OwnerBinding { workspace:String,incarnation:String,lease:String,epoch:u64 }
fn lower_hex(value:&str,len:usize)->bool{
    value.len()==len && value.bytes().all(|b|b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}
impl OwnerBinding {
    fn valid(&self)->bool{
        let Some((a,b))=self.workspace.split_once(':') else{return false;};
        (1..=16).contains(&a.len()) && (1..=16).contains(&b.len()) && lower_hex(a,a.len()) && lower_hex(b,b.len())
            && lower_hex(&self.incarnation,32) && lower_hex(&self.lease,32) && (1..(1u64<<53)).contains(&self.epoch)
    }
}
#[derive(serde::Deserialize)]
#[serde(deny_unknown_fields)]
struct TerminalWire {
    version:u64,workspace:String,incarnation:String,lease:String,epoch:u64,
    sequence:u64,event:String,nonce:String,previous:serde_json::Value,state:String,
}
#[derive(Clone,Copy,Debug,PartialEq,Eq)]
enum OwnerFenceEvent {Sleep,Stop}
impl OwnerFenceEvent {fn wire(self)->&'static str{match self{Self::Sleep=>"prepare_sleep",Self::Stop=>"stop"}}}
fn canonical_wire(value:serde_json::Value)->Result<Vec<u8>>{
    let map=value.as_object().ok_or(Hold::Refused)?;
    let ordered:std::collections::BTreeMap<_,_>=map.iter().collect();
    serde_json::to_vec(&ordered).map_err(|_|Hold::Refused)
}
struct OwnerAckGate {binding:OwnerBinding,event:OwnerFenceEvent,nonce:String,fence:Arc<SignalFence>,consumed:bool}
struct TerminalAck{epoch:u64,fence:Arc<SignalFence>,fence_state:u8,binding:OwnerBinding,nonce:String}
impl OwnerAckGate {
    fn new(binding:OwnerBinding,event:OwnerFenceEvent,nonce:String,fence:Arc<SignalFence>)->Result<Self>{
        if !binding.valid() || !lower_hex(&nonce,32){return Err(Hold::Refused);}
        Ok(Self{binding,event,nonce,fence,consumed:false})
    }
    // One canonical expected request, repeat bytes only while pending. The
    // future private channel must itself authenticate the exact native owner.
    fn expected_state(&self)->u8{match self.event{OwnerFenceEvent::Sleep=>SLEEP,OwnerFenceEvent::Stop=>LOST}}
    fn request(&self,fence:&Arc<SignalFence>)->Result<Vec<u8>>{
        if self.consumed || !Arc::ptr_eq(&self.fence,fence) || fence.0.load(Ordering::SeqCst)!=self.expected_state(){return Err(Hold::Refused);}
        canonical_wire(serde_json::json!({"version":1,"workspace":self.binding.workspace,
            "incarnation":self.binding.incarnation,"lease":self.binding.lease,"epoch":self.binding.epoch,
            "sequence":1,"event":self.event.wire(),"nonce":self.nonce,"previous":null}))
    }
    fn terminal(&mut self,raw:&[u8],fence:&Arc<SignalFence>)->Result<Option<TerminalAck>>{
        if self.consumed{return Err(Hold::Refused);}
        let check=(||{
            if raw.is_empty() || raw.len()>1024 || !Arc::ptr_eq(&self.fence,fence){return Err(Hold::Refused);}
            let row:TerminalWire=serde_json::from_slice(raw).map_err(|_|Hold::Refused)?;
            let state=fence.0.load(Ordering::SeqCst);
            if row.version!=1 || row.workspace!=self.binding.workspace || row.incarnation!=self.binding.incarnation
                || row.lease!=self.binding.lease || row.epoch!=self.binding.epoch || row.sequence!=1
                || row.event!=self.event.wire() || row.nonce!=self.nonce || !row.previous.is_null()
                || state!=self.expected_state(){return Err(Hold::Refused);}
            if row.state=="pending"{return Ok(None);}
            if row.state!="quiescent"{return Err(Hold::Refused);}
            Ok(Some(TerminalAck{epoch:row.epoch,fence:fence.clone(),fence_state:state,binding:self.binding.clone(),nonce:self.nonce.clone()}))
        })();
        match &check {
            Ok(None)=>(),
            Ok(Some(_))=>self.consumed=true,
            Err(_)=>{self.consumed=true;self.fence.lose();},
        }
        check
    }
}
fn ack_matches(epoch:u64,fence:&Arc<SignalFence>,ack:&TerminalAck)->bool{
    epoch!=0 && epoch==ack.epoch && Arc::ptr_eq(fence,&ack.fence) &&
        matches!(ack.fence_state,SLEEP|LOST) && fence.0.load(Ordering::SeqCst)==ack.fence_state
}
struct ClosedDelayReceipt{binding:OwnerBinding,previous:String}
impl ClosedDelayReceipt {
    // Cannot be constructed from a pending/late owner ack. This receipt is
    // returned only from actual owned fd drop; no automatic resume/renewal.
    fn confirm(self,nonce:&str)->Result<Vec<u8>>{
        if !lower_hex(nonce,32) || nonce==self.previous{return Err(Hold::Refused);}
        canonical_wire(serde_json::json!({"version":1,"workspace":self.binding.workspace,
            "incarnation":self.binding.incarnation,"lease":self.binding.lease,"epoch":self.binding.epoch,
            "sequence":2,"event":"release_confirmed","nonce":nonce,"previous":self.previous}))
    }
}
struct DelayLease<'a>{fd:Option<OwnedFd>,epoch:u64,subscriptions:&'a Subscriptions}
impl DelayLease<'_>{
    fn release(&mut self,ack:TerminalAck)->Result<ClosedDelayReceipt>{
        if !ack_matches(self.epoch,&self.subscriptions.fence,&ack) || self.fd.is_none(){return Err(Hold::Refused);}
        // Exactly one owned FD is dropped. Kernel/logind observation still
        // requires actual disposable guest qualification.
        self.fd.take();
        Ok(ClosedDelayReceipt{binding:ack.binding,previous:ack.nonce})
    }
}

// Source-only future bounded phase. The existing read-only preflight does
// not call this. Hard refusal occurs before connecting or acquiring a lock.
fn acquire_delay_unwired<'a>(context:&MainContext,outer:&Cancellable,c:&DBusConnection,
                         epoch:u64, subscriptions:&'a Subscriptions)->Result<DelayLease<'a>>{
    let peer=subscriptions.peer.as_str();
    let fence=&subscriptions.fence;
    if !REVIEWED_DELAY_PROBE || &subscriptions.connection!=c || epoch==0 || !fence.awake() || !unique(peer)
        || !c.capabilities().contains(DBusCapabilityFlags::UNIX_FD_PASSING)
        || owner(context,outer,c)?!=peer{return Err(Hold::Refused);}
    let reply=raw_reply(context,outer,c,peer,LOGIN_PATH,MANAGER,"Inhibit",
        &("sleep","ProductBrain","Quiesce local metadata check","delay").to_variant())?;
    let fd=fd_reply(&reply)?;
    // Drop original message/list so the lease owns the sole local duplicate.
    drop(reply);
    snapshot(context,outer,c)?;
    if !fence.awake() || owner(context,outer,c)?!=peer || c.is_closed(){
        return Err(Hold::Refused); // fd dropped, no worker ever admitted
    }
    Ok(DelayLease{fd:Some(fd),epoch,subscriptions})
}

// Own all local subscriptions for the entire future lease scope. Dropping
// establishes loss before releasing callbacks, then initiates closing the
// dedicated connection. The outer context owner must confirm close (or hold).
struct Subscriptions {
    connection: DBusConnection,
    peer: String,
    fence: Arc<SignalFence>,
    filter: Option<FilterId>,
    sleep: Option<SignalSubscription>,
    changed: Option<SignalSubscription>,
    closed: Option<glib::SignalHandlerId>,
}
impl Drop for Subscriptions {
    fn drop(&mut self) {
        self.fence.lose();
        self.changed.take();self.sleep.take();
        if let Some(id)=self.filter.take(){self.connection.remove_filter(id);}
        if let Some(id)=self.closed.take(){self.connection.disconnect(id);}
        close_late(self.connection.clone());
    }
}

// Install local callbacks before explicit daemon AddMatch ACKs. A raw
// incoming-message filter closes the forwarding race before GLib dispatch;
// it checks ancillary FD absence and exact signal shape, never touches a
// worker or captures process data. One private connection only.
fn subscribe_unwired(context:&MainContext,outer:&Cancellable,c:&DBusConnection,
                     peer:&str,fence:&Arc<SignalFence>)->Result<Subscriptions>{
    if !REVIEWED_DELAY_PROBE || !unique(peer) || !context.is_owner()
        || MainContext::thread_default().as_ref()!=Some(context){return Err(Hold::Refused);}
    let f=fence.clone();
    let closed=c.connect_closed(move |_,_,_|f.lose());
    let f=fence.clone();let pinned=peer.to_owned();
    let filter=c.add_filter(move |_,message,incoming|{
        if incoming && message.message_type()==DBusMessageType::Signal{
            let sender=message.sender();let path=message.path();let iface=message.interface();let member=message.member();
            let sleep=sender.as_deref()==Some(pinned.as_str()) && path.as_deref()==Some(LOGIN_PATH)
                && iface.as_deref()==Some(MANAGER) && member.as_deref()==Some("PrepareForSleep");
            let changed=sender.as_deref()==Some(DAEMON) && path.as_deref()==Some(DAEMON_PATH)
                && iface.as_deref()==Some(DAEMON) && member.as_deref()==Some("NameOwnerChanged");
            if sleep || changed{
                if message.num_unix_fds()!=0 || message.unix_fd_list().is_some(){f.lose();}
                else if sleep{
                    match message.body().as_ref().map(sleep_value){
                        Some(Ok(value))=>f.sleep(value),_=>f.lose(),
                    }
                }else{
                    let _=message.body().as_ref().map(owner_changed);
                    // No other name-change can be admitted on this dedicated
                    // exact-match connection. Unexpected body also fences.
                    f.lose();
                }
            }
        }
        Some(message.clone())
    });
    // NO_MATCH_RULE prevents GIO from sending its unacknowledged AddMatch.
    // Raw filtering owns the state; these callbacks are deliberately local
    // delivery only, with no duplicate state transition.
    let sleep=c.subscribe_to_signal(Some(peer),Some(MANAGER),Some("PrepareForSleep"),
        Some(LOGIN_PATH),None,DBusSignalFlags::NO_MATCH_RULE,|_|{});
    let changed=c.subscribe_to_signal(Some(DAEMON),Some(DAEMON),Some("NameOwnerChanged"),
        Some(DAEMON_PATH),Some(LOGIN),DBusSignalFlags::NO_MATCH_RULE,|_|{});
    let owned=Subscriptions{connection:c.clone(),peer:peer.to_owned(),fence:fence.clone(),filter:Some(filter),
        sleep:Some(sleep),changed:Some(changed),closed:Some(closed)};
    let result=(||{
        add_match(context,outer,c,"type='signal',sender='org.freedesktop.DBus',interface='org.freedesktop.DBus',member='NameOwnerChanged',path='/org/freedesktop/DBus',arg0='org.freedesktop.login1'")?;
        let rule=format!("type='signal',sender='{peer}',interface='{MANAGER}',member='PrepareForSleep',path='{LOGIN_PATH}'");
        add_match(context,outer,c,&rule)?;
        if owner(context,outer,c)?!=peer{return Err(Hold::Refused);}
        snapshot(context,outer,c)?;
        if owner(context,outer,c)?!=peer || c.is_closed(){return Err(Hold::Refused);}
        fence.arm()
    })();
    // All partial ACK/failure paths close through owned drop and retain
    // terminal fence. Successful ownership is still private and unwired.
    result?;
    Ok(owned)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn exact_signal_shape(){
        assert_eq!(sleep_value(&(true,).to_variant()),Ok(true));
        assert_eq!(sleep_value(&(false,).to_variant()),Ok(false));
        assert!(sleep_value(&("true",).to_variant()).is_err());
        assert!(owner_changed(&(LOGIN,":1.2",":1.3").to_variant()).is_ok());
        assert!(owner_changed(&("else",":1.2",":1.3").to_variant()).is_err());
    }
    #[test]
    fn loss_and_early_sleep_are_terminal(){
        let f=SignalFence::new();f.sleep(true);assert!(f.arm().is_err());
        let f=SignalFence::new();f.arm().unwrap();assert!(f.awake());
        f.sleep(true);assert!(!f.awake());f.sleep(false);
        assert_eq!(f.0.load(Ordering::SeqCst),RESUMED);
        assert!(!f.awake());assert!(f.arm().is_err());
        f.sleep(true);assert_eq!(f.0.load(Ordering::SeqCst),LOST);
        let f=SignalFence::new();f.arm().unwrap();f.sleep(false);
        assert_eq!(f.0.load(Ordering::SeqCst),LOST);
        let f=SignalFence::new();f.lose();assert!(f.arm().is_err());
    }
    fn binding()->OwnerBinding{OwnerBinding{workspace:"a:b".into(),incarnation:"c".repeat(32),lease:"d".repeat(32),epoch:7}}
    fn wire(state:&str)->Vec<u8>{serde_json::to_vec(&serde_json::json!({"version":1,"workspace":"a:b","incarnation":"c".repeat(32),"lease":"d".repeat(32),"epoch":7,"sequence":1,"event":"prepare_sleep","nonce":"a".repeat(32),"previous":null,"state":state})).unwrap()}
    #[test]
    fn wrong_ack_cannot_release(){
        let f=Arc::new(SignalFence::new());f.arm().unwrap();f.sleep(true);
        let foreign=Arc::new(SignalFence::new());
        let mut gate=OwnerAckGate::new(binding(),OwnerFenceEvent::Sleep,"a".repeat(32),f.clone()).unwrap();
        assert!(gate.request(&f).is_ok());assert!(gate.terminal(&wire("pending"),&f).unwrap().is_none());
        let ack=gate.terminal(&wire("quiescent"),&f).unwrap().unwrap();
        assert!(!ack_matches(6,&f,&ack));assert!(!ack_matches(7,&foreign,&ack));assert!(ack_matches(7,&f,&ack));
        assert!(gate.terminal(&wire("quiescent"),&f).is_err());assert!(gate.request(&f).is_err());
        f.sleep(false);assert!(!ack_matches(7,&f,&ack));
    }
    #[test]
    fn exact_owner_ack_shape_and_pre_sleep_fence(){
        let f=Arc::new(SignalFence::new());f.arm().unwrap();
        let mut gate=OwnerAckGate::new(binding(),OwnerFenceEvent::Sleep,"a".repeat(32),f.clone()).unwrap();
        assert!(gate.request(&f).is_err());assert!(gate.terminal(&wire("quiescent"),&f).is_err());
        assert_eq!(f.0.load(Ordering::SeqCst),LOST);
        let raw=String::from_utf8(wire("quiescent")).unwrap();
        for bad in [raw.replace("\"epoch\":7","\"epoch\":8"),raw.replace("\"sequence\":1","\"sequence\":1,\"sequence\":1"),raw.replace("\"previous\":null,",""),raw.replace("\"workspace\":\"a:b\"","\"workspace\":\"a:c\"")]{
            let fence=Arc::new(SignalFence::new());fence.arm().unwrap();fence.sleep(true);
            let mut bad_gate=OwnerAckGate::new(binding(),OwnerFenceEvent::Sleep,"a".repeat(32),fence.clone()).unwrap();
            assert!(bad_gate.terminal(bad.as_bytes(),&fence).is_err());
            assert!(bad_gate.terminal(&wire("quiescent"),&fence).is_err());
            assert_eq!(fence.0.load(Ordering::SeqCst),LOST);
        }
    }
}

// Private test-only counterpart of engine/python/owner_metadata_channel.py.
// No pathname, renderer credential, process launch or inherited Codex route.
// A future reviewed supervisor must retain the actual directly launched owner
// child handle until its terminal state, and must not pass an arbitrary PID.
const OWNER_FRAME_LIMIT:usize=1024;

fn private_owner_pair()->Result<(OwnedFd,OwnedFd)>{
    use std::os::fd::FromRawFd;
    let mut raw=[-1;2];
    if unsafe{libc::socketpair(libc::AF_UNIX,libc::SOCK_SEQPACKET|libc::SOCK_CLOEXEC,0,raw.as_mut_ptr())}!=0{
        return Err(Hold::Refused);
    }
    let pair=unsafe{(OwnedFd::from_raw_fd(raw[0]),OwnedFd::from_raw_fd(raw[1]))};
    let yes:libc::c_int=1;
    // Both ends before any peer can send (creation-time SO_PEERCRED is not
    // process authentication for an inherited socketpair).
    for fd in [&pair.0,&pair.1]{
        if unsafe{libc::setsockopt(fd.as_raw_fd(),libc::SOL_SOCKET,libc::SO_PASSCRED,
            (&yes as *const libc::c_int).cast(),std::mem::size_of_val(&yes) as libc::socklen_t)}!=0{
            return Err(Hold::Refused);
        }
    }
    Ok(pair)
}

fn socket_setting(fd:&OwnedFd,name:libc::c_int)->Result<libc::c_int>{
    let mut value:libc::c_int=0;
    let mut size=std::mem::size_of_val(&value) as libc::socklen_t;
    if unsafe{libc::getsockopt(fd.as_raw_fd(),libc::SOL_SOCKET,name,(&mut value as *mut libc::c_int).cast(),&mut size)}!=0
        || size as usize!=std::mem::size_of_val(&value){return Err(Hold::Refused);}
    Ok(value)
}

fn canonical_owner_frame(raw:&[u8])->bool{
    if raw.is_empty() || raw.len()>OWNER_FRAME_LIMIT{return false;}
    let Ok(row)=serde_json::from_slice::<serde_json::Value>(raw) else{return false;};
    canonical_wire(row).is_ok_and(|bytes|bytes==raw)
}

struct OwnerPeerChannel{
    socket:Option<OwnedFd>,pidfd:OwnedFd,pid:libc::pid_t,uid:libc::uid_t,gid:libc::gid_t,
    outstanding:bool,
}
impl OwnerPeerChannel {
    fn bind(socket:OwnedFd,pid:libc::pid_t)->Result<Self>{
        use std::os::fd::FromRawFd;
        if pid<=1 || socket_setting(&socket,libc::SO_DOMAIN)?!=libc::AF_UNIX
            || socket_setting(&socket,libc::SO_TYPE)?!=libc::SOCK_SEQPACKET
            || socket_setting(&socket,libc::SO_PASSCRED)?!=1{return Err(Hold::Refused);}
        let fd=unsafe{libc::syscall(libc::SYS_pidfd_open,pid,0u32)};
        if fd<0{return Err(Hold::Refused);}
        let value=Self{socket:Some(socket),pidfd:unsafe{OwnedFd::from_raw_fd(fd as libc::c_int)},pid,
            uid:unsafe{libc::geteuid()},gid:unsafe{libc::getegid()},outstanding:false};
        if !value.live(){return Err(Hold::Refused);}
        Ok(value)
    }
    fn live(&self)->bool{
        let mut row=libc::pollfd{fd:self.pidfd.as_raw_fd(),events:libc::POLLIN,revents:0};
        (unsafe{libc::poll(&mut row,1,0)==0}) && row.revents==0
    }
    fn lose<T>(&mut self)->Result<T>{self.socket.take();self.outstanding=false;Err(Hold::Refused)}
    fn send(&mut self,raw:&[u8])->Result<()> {
        if self.outstanding || !self.live() || !canonical_owner_frame(raw){return self.lose();}
        let Some(socket)=self.socket.as_ref() else{return Err(Hold::Refused);};
        let size=unsafe{libc::send(socket.as_raw_fd(),raw.as_ptr().cast(),raw.len(),libc::MSG_DONTWAIT|libc::MSG_NOSIGNAL)};
        if size<0 || size as usize!=raw.len() || !self.live(){return self.lose();}
        self.outstanding=true;Ok(())
    }
    // One bounded nonblocking receive per serviced GLib tick. No retry of a
    // request until its exact pending reply is consumed; errors close the
    // channel and never become an OwnerAckGate terminal receipt.
    fn receive(&mut self)->Result<Option<Vec<u8>>>{
        if !self.outstanding || !self.live(){return self.lose();}
        let Some(socket)=self.socket.as_ref() else{return Err(Hold::Refused);};
        let mut data=[0u8;OWNER_FRAME_LIMIT+1];
        // usize backing ensures cmsghdr alignment. Bound to memory here even
        // if the peer sends many descriptors; Linux closes excess truncated
        // rights, and every complete returned descriptor below is closed.
        let mut control=[0usize;16];
        let mut iov=libc::iovec{iov_base:data.as_mut_ptr().cast(),iov_len:data.len()};
        let mut msg:libc::msghdr=unsafe{std::mem::zeroed()};
        msg.msg_iov=&mut iov;msg.msg_iovlen=1;
        msg.msg_control=control.as_mut_ptr().cast();msg.msg_controllen=std::mem::size_of_val(&control);
        let size=unsafe{libc::recvmsg(socket.as_raw_fd(),&mut msg,libc::MSG_DONTWAIT|libc::MSG_CMSG_CLOEXEC)};
        if size<0{
            if std::io::Error::last_os_error().raw_os_error()==Some(libc::EAGAIN) && self.live(){return Ok(None);}
            return self.lose();
        }
        let mut credentials=0usize;let mut valid=msg.msg_controllen<=std::mem::size_of_val(&control);
        if valid {
            unsafe {
                let start=msg.msg_control as usize;let end=start+msg.msg_controllen;
                let header_len=libc::CMSG_LEN(0) as usize;
                let mut cmsg=libc::CMSG_FIRSTHDR(&msg);
                while !cmsg.is_null(){
                    let addr=cmsg as usize;
                    if addr<start || end.saturating_sub(addr)<header_len{valid=false;break;}
                    let length=(*cmsg).cmsg_len as usize;
                    if length<header_len || length>end-addr{valid=false;break;}
                    let payload=libc::CMSG_DATA(cmsg);let count=length-header_len;
                    if (*cmsg).cmsg_level==libc::SOL_SOCKET && (*cmsg).cmsg_type==libc::SCM_RIGHTS {
                        // Never retain, use, or accept a received descriptor.
                        for offset in (0..count/std::mem::size_of::<libc::c_int>()).map(|n|n*std::mem::size_of::<libc::c_int>()){
                            let fd=std::ptr::read_unaligned(payload.add(offset).cast::<libc::c_int>());
                            libc::close(fd);
                        }
                        valid=false;
                    }else if (*cmsg).cmsg_level==libc::SOL_SOCKET && (*cmsg).cmsg_type==libc::SCM_CREDENTIALS
                        && count==std::mem::size_of::<libc::ucred>() {
                        let cred=std::ptr::read_unaligned(payload.cast::<libc::ucred>());
                        credentials+=1;
                        if cred.pid!=self.pid || cred.uid!=self.uid || cred.gid!=self.gid{valid=false;}
                    }else{valid=false;}
                    cmsg=libc::CMSG_NXTHDR(&msg,cmsg);
                }
            }
        }
        if !valid || credentials!=1 || msg.msg_flags&(libc::MSG_TRUNC|libc::MSG_CTRUNC)!=0
            || size==0 || size as usize>OWNER_FRAME_LIMIT || !self.live(){return self.lose();}
        let raw=&data[..size as usize];
        if !canonical_owner_frame(raw){return self.lose();}
        self.outstanding=false;Ok(Some(raw.to_vec()))
    }
}

#[cfg(test)]
mod channel_tests {
    use super::*;
    fn send_raw(fd:&OwnedFd,raw:&[u8]){
        assert_eq!(unsafe{libc::send(fd.as_raw_fd(),raw.as_ptr().cast(),raw.len(),libc::MSG_NOSIGNAL)},raw.len() as isize);
    }
    #[test]
    fn actual_seqpacket_credentials_and_pending_gate(){
        let (native,owner)=private_owner_pair().unwrap();
        let mut channel=OwnerPeerChannel::bind(native,unsafe{libc::getpid()}).unwrap();
        let f=Arc::new(SignalFence::new());f.arm().unwrap();f.sleep(true);
        let binding=OwnerBinding{workspace:"a:b".into(),incarnation:"c".repeat(32),lease:"d".repeat(32),epoch:7};
        let mut gate=OwnerAckGate::new(binding,OwnerFenceEvent::Sleep,"a".repeat(32),f.clone()).unwrap();
        let raw=gate.request(&f).unwrap();channel.send(&raw).unwrap();
        assert!(channel.receive().unwrap().is_none());
        let mut buf=[0u8;OWNER_FRAME_LIMIT];
        let n=unsafe{libc::recv(owner.as_raw_fd(),buf.as_mut_ptr().cast(),buf.len(),0)};
        assert!(n>0);assert_eq!(&buf[..n as usize],raw.as_slice());
        for state in ["pending","quiescent"]{
            let mut fields:serde_json::Value=serde_json::from_slice(&raw).unwrap();
            fields["state"]=state.into();send_raw(&owner,&canonical_wire(fields).unwrap());
            let reply=channel.receive().unwrap().unwrap();
            let ack=gate.terminal(&reply,&f).unwrap();assert_eq!(ack.is_some(),state=="quiescent");
            if state=="pending"{
                channel.send(&raw).unwrap();
                let n=unsafe{libc::recv(owner.as_raw_fd(),buf.as_mut_ptr().cast(),buf.len(),0)};
                assert!(n>0);assert_eq!(&buf[..n as usize],raw.as_slice());
            }
        }
    }
    #[test]
    fn malformed_duplicate_and_oversized_frames_are_terminal(){
        for raw in [b"{\"x\":1,\"x\":2}".to_vec(),b"{ \"x\":1}".to_vec(),vec![b'x';OWNER_FRAME_LIMIT+2]]{
            let (native,owner)=private_owner_pair().unwrap();
            let mut channel=OwnerPeerChannel::bind(native,unsafe{libc::getpid()}).unwrap();
            channel.send(b"{}").unwrap();send_raw(&owner,&raw);
            assert!(channel.receive().is_err());assert!(channel.socket.is_none());
            assert!(channel.send(b"{}").is_err());
        }
    }
    #[test]
    fn ancillary_rights_are_refused(){
        let (native,owner)=private_owner_pair().unwrap();
        let mut channel=OwnerPeerChannel::bind(native,unsafe{libc::getpid()}).unwrap();
        channel.send(b"{}").unwrap();
        let mut raw=*b"{}";
        let mut iov=libc::iovec{iov_base:raw.as_mut_ptr().cast(),iov_len:raw.len()};
        let mut ancillary=[0usize;8];
        let mut msg:libc::msghdr=unsafe{std::mem::zeroed()};
        msg.msg_iov=&mut iov;msg.msg_iovlen=1;msg.msg_control=ancillary.as_mut_ptr().cast();
        unsafe{
            msg.msg_controllen=libc::CMSG_SPACE(std::mem::size_of::<libc::c_int>() as u32) as usize;
            let header=libc::CMSG_FIRSTHDR(&msg);
            assert!(!header.is_null());
            (*header).cmsg_len=libc::CMSG_LEN(std::mem::size_of::<libc::c_int>() as u32) as usize;
            (*header).cmsg_level=libc::SOL_SOCKET;(*header).cmsg_type=libc::SCM_RIGHTS;
            std::ptr::write_unaligned(libc::CMSG_DATA(header).cast::<libc::c_int>(),owner.as_raw_fd());
            assert_eq!(libc::sendmsg(owner.as_raw_fd(),&msg,libc::MSG_NOSIGNAL),2);
        }
        assert!(channel.receive().is_err());assert!(channel.socket.is_none());
        assert!(unsafe{libc::fcntl(owner.as_raw_fd(),libc::F_GETFD)}>=0);
    }
    #[test]
    fn duplicate_request_and_wrong_process_credentials_close(){
        let (native,_owner)=private_owner_pair().unwrap();
        let mut channel=OwnerPeerChannel::bind(native,unsafe{libc::getpid()}).unwrap();
        channel.send(b"{}").unwrap();assert!(channel.send(b"{}").is_err());
        let (native,owner)=private_owner_pair().unwrap();
        let mut channel=OwnerPeerChannel::bind(native,unsafe{libc::getpid()}).unwrap();
        // Deliberately incorrect expected sender; actual kernel packet still
        // carries this real test process PID and must be refused.
        channel.pid=channel.pid.checked_add(1).unwrap();channel.send(b"{}").unwrap();
        send_raw(&owner,b"{}");assert!(channel.receive().is_err());assert!(channel.socket.is_none());
    }
}

// Private no-work diagnostic, distinct from the disabled production lifecycle
// lease. No Suspend, signal simulation, owner grant or metadata dispatch.
const PROBE_WHO:&str="ProductBrain B1 delay control";
const PROBE_WHY:&str="Disposable guest no-work lease";
fn delay_budget(value:&Variant)->Result<u64>{
    if value.type_().as_str()!="(v)"{return Err(Hold::Refused);}
    let usec=value.child_value(0).as_variant().and_then(|v|v.get::<u64>()).ok_or(Hold::Refused)?;
    if !(1_000_000..=30_000_000).contains(&usec){return Err(Hold::Refused);}
    Ok(usec)
}
fn probe_count(value:&Variant,pid:u32,uid:u32)->Result<usize>{
    if value.type_().as_str()!="(a(ssssuu))"{return Err(Hold::Refused);}
    let rows=value.child_value(0);
    if rows.n_children()>128{return Err(Hold::Refused);}
    let mut own=0;
    for i in 0..rows.n_children(){
        let (what,who,why,mode,row_uid,row_pid)=rows.child_value(i).get::<(String,String,String,String,u32,u32)>().ok_or(Hold::Refused)?;
        if [&what,&who,&why,&mode].into_iter().any(|s|s.len()>512){return Err(Hold::Refused);}
        if who==PROBE_WHO || why==PROBE_WHY {
            if what!="sleep" || who!=PROBE_WHO || why!=PROBE_WHY || mode!="delay" || row_uid!=uid || row_pid!=pid {return Err(Hold::Refused);}
            own+=1;
        }
    }
    Ok(own)
}
fn listed(context:&MainContext,outer:&Cancellable,c:&DBusConnection,peer:&str)->Result<usize>{
    let result=strict_reply(context,outer,c,peer,LOGIN_PATH,MANAGER,"ListInhibitors",&().to_variant(),"(a(ssssuu))")?;
    probe_count(&result,std::process::id(),unsafe{libc::geteuid()})
}
pub(super) fn delay_probe(context:&MainContext,outer:&Cancellable)->Result<()>{
    if !context.is_owner() || MainContext::thread_default().as_ref()!=Some(context)
        || context==&MainContext::default(){return Err(Hold::Refused);}
    let c=connect(context,outer)?;
    let work=(||{
        let peer=owner(context,outer,&c)?;
        snapshot(context,outer,&c)?;
        let budget=strict_reply(context,outer,&c,&peer,LOGIN_PATH,"org.freedesktop.DBus.Properties","Get",
            &(MANAGER,"InhibitDelayMaxUSec").to_variant(),"(v)")?;
        let delay=delay_budget(&budget)?;
        if !c.capabilities().contains(DBusCapabilityFlags::UNIX_FD_PASSING) || listed(context,outer,&c,&peer)?!=0
            || owner(context,outer,&c)?!=peer{return Err(Hold::Refused);}
        let held_at=Instant::now();
        let reply=raw_reply(context,outer,&c,&peer,LOGIN_PATH,MANAGER,"Inhibit",
            &("sleep",PROBE_WHO,PROBE_WHY,"delay").to_variant())?;
        let fd=fd_reply(&reply)?;drop(reply);
        // This diagnostic has NO worker, hence no synthetic terminal ACK.
        // Bound actual observed hold and immediately drop the sole local FD
        // even when the read fails. No successful receipt on error.
        let present=listed(context,outer,&c,&peer);
        let within=held_at.elapsed()<Duration::from_micros(delay.min(3_000_000));
        drop(fd);
        if present?!=1 || !within{return Err(Hold::Refused);}
        let deadline=Instant::now()+Duration::from_secs(2);
        loop {
            let remaining=listed(context,outer,&c,&peer)?;
            if remaining==0{break;}
            if remaining!=1 || Instant::now()>=deadline{return Err(Hold::Refused);}
            thread::sleep(Duration::from_millis(20));
        }
        snapshot(context,outer,&c)?;
        if owner(context,outer,&c)?!=peer || c.is_closed(){return Err(Hold::Refused);}
        Ok(())
    })();
    // Even an invalid or late acquisition is closed, never called success.
    let close_cancel=Cancellable::new();
    let closed=phase(context,&close_cancel,|cancel,done|c.close(Some(cancel),done),drop);
    if closed.is_err() || !c.is_closed(){return Err(Hold::CloseUnconfirmed);}
    work
}
#[cfg(test)]
mod delay_tests{
    use super::*;
    #[test]
    fn bounded_actual_delay_type(){
        for v in [1_000_000u64,5_000_000,30_000_000]{assert_eq!(delay_budget(&(v.to_variant(),).to_variant()),Ok(v));}
        for v in [0u64,999_999,30_000_001,u64::MAX]{assert!(delay_budget(&(v.to_variant(),).to_variant()).is_err());}
        assert!(delay_budget(&(5000000u32.to_variant(),).to_variant()).is_err());
    }
    #[test]
    fn exact_no_work_lease_row(){
        let row=("sleep",PROBE_WHO,PROBE_WHY,"delay",65534u32,777u32);
        assert_eq!(probe_count(&(vec![row],).to_variant(),777,65534),Ok(1));
        assert_eq!(probe_count(&(Vec::<(&str,&str,&str,&str,u32,u32)>::new(),).to_variant(),777,65534),Ok(0));
        assert!(probe_count(&(vec![row],).to_variant(),778,65534).is_err());
        assert!(probe_count(&(vec![("sleep",PROBE_WHO,PROBE_WHY,"block",65534u32,777u32)],).to_variant(),777,65534).is_err());
        assert_eq!(probe_count(&(vec![row,row],).to_variant(),777,65534),Ok(2));
    }
}
