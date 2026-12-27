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

// Exact terminal acknowledgement shape. No constructor is exposed; real
// reducer/worker wiring must bind freshly issued session + epoch and prove
// terminal quiescence. Tests use a local synthetic value only.
struct TerminalAck{epoch:u64,fence:Arc<SignalFence>}
fn ack_matches(epoch:u64,fence:&Arc<SignalFence>,ack:&TerminalAck)->bool{
    epoch!=0 && epoch==ack.epoch && Arc::ptr_eq(fence,&ack.fence)
}
struct DelayLease<'a>{fd:Option<OwnedFd>,epoch:u64,subscriptions:&'a Subscriptions}
impl DelayLease<'_>{
    fn release(&mut self,ack:TerminalAck)->Result<()>{
        if !ack_matches(self.epoch,&self.subscriptions.fence,&ack) || self.fd.is_none(){return Err(Hold::Refused);}
        // Exactly one owned FD is dropped. No claim of kernel/logind
        // observation: an actual guest must witness release independently.
        self.fd.take();
        Ok(())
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
    #[test]
    fn wrong_ack_cannot_release(){
        let f=Arc::new(SignalFence::new());
        let foreign=Arc::new(SignalFence::new());
        assert!(!ack_matches(7,&f,&TerminalAck{epoch:6,fence:f.clone()}));
        assert!(!ack_matches(7,&f,&TerminalAck{epoch:7,fence:foreign}));
        assert!(ack_matches(7,&f,&TerminalAck{epoch:7,fence:f.clone()}));
    }
}
