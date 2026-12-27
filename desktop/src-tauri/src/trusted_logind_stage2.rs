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
