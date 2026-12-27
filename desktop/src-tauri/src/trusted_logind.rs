//! Unwired, test-only GIO transport preflight. Replaces the libdbus adapter.
//!
//! No inhibitor, worker, lifecycle permit, service activation, or normal IPC
//! entrypoint. The owner reducer remains authoritative. This proves only a
//! candidate read-only handshake when later exercised in a disposable guest.
//! A future production adapter must add acknowledged exact signal matches,
//! closed/loss fencing, validated FD replies and worker terminal/release ack.
use gio::{Cancellable, DBusAuthObserver, DBusConnection, DBusConnectionFlags,
    DBusMessage, DBusMessageFlags, DBusMessageType, DBusSendMessageFlags,
    SocketClient, SocketConnection, SocketFamily, UnixSocketAddress, prelude::*};
use glib::{MainContext, Priority, Variant, variant::ToVariant};
use std::{cell::{Cell,RefCell}, fs, path::Path, rc::Rc,
    os::{fd::AsRawFd, unix::fs::{FileTypeExt,MetadataExt}},
    time::{Duration,Instant}, thread};

const SOCKET:&str="/run/dbus/system_bus_socket";
const DAEMON:&str="org.freedesktop.DBus";
const DAEMON_PATH:&str="/org/freedesktop/DBus";
const LOGIN:&str="org.freedesktop.login1";
const LOGIN_PATH:&str="/org/freedesktop/login1";
const MANAGER:&str="org.freedesktop.login1.Manager";
const PHASE_TIMEOUT:Duration=Duration::from_secs(2);
const RPC_MS:i32=1500;

#[derive(Clone,Copy,Debug,PartialEq,Eq)]
pub(crate) enum Hold { Refused, TimeoutCleanupPending, CloseUnconfirmed }
type Result<T>=std::result::Result<T,Hold>;

fn unique(name:&str)->bool {
    let Some(body)=name.strip_prefix(':') else{return false;};
    let Some((a,b))=body.split_once('.') else{return false;};
    !a.is_empty() && !b.is_empty() && a.len()<=20 && b.len()<=20
        && a.bytes().all(|v|v.is_ascii_digit()) && b.bytes().all(|v|v.is_ascii_digit())
}
fn stock_socket()->Result<()> {
    for p in ["/","/run","/run/dbus"] {
        let m=fs::symlink_metadata(p).map_err(|_|Hold::Refused)?;
        if !m.is_dir() || m.uid()!=0 || m.mode()&0o022!=0{return Err(Hold::Refused);}
    }
    let m=fs::symlink_metadata(SOCKET).map_err(|_|Hold::Refused)?;
    if !m.file_type().is_socket() || m.uid()!=0{return Err(Hold::Refused);}
    Ok(())
}
fn root_peer(stream:&SocketConnection)->Result<()> {
    // GDBusConnection::peer_credentials() is always None for a bus client.
    // Inspect kernel peer on the *connected socket before GDBus handoff*.
    let socket=stream.socket();
    if socket.family()!=SocketFamily::Unix{return Err(Hold::Refused);}
    let mut peer=libc::ucred{pid:0,uid:u32::MAX,gid:u32::MAX};
    let mut len=std::mem::size_of::<libc::ucred>() as libc::socklen_t;
    let rc=unsafe{libc::getsockopt(socket.as_raw_fd(),libc::SOL_SOCKET,libc::SO_PEERCRED,
        (&mut peer as *mut libc::ucred).cast(),&mut len)};
    if rc!=0 || len as usize!=std::mem::size_of::<libc::ucred>() || peer.uid!=0 || peer.pid<=0 {
        return Err(Hold::Refused);
    }
    Ok(())
}

// One fresh phase slot. A cancelled attempt never adopts a late object.
// The context owner MUST continue servicing callbacks through cleanup if
// TimeoutCleanupPending occurs. No timeout is a successful close receipt.
struct Slot<T> {
    abandoned:Cell<bool>,
    value:RefCell<Option<std::result::Result<T,glib::Error>>>,
    late:RefCell<Option<Box<dyn FnOnce(T)>>>,
}
impl<T> Slot<T> {
    fn new(late:impl FnOnce(T)+'static)->Rc<Self>{
        Rc::new(Self{abandoned:Cell::new(false),value:RefCell::new(None),
                     late:RefCell::new(Some(Box::new(late)))})
    }
    fn close_value(&self,value:T){
        if let Some(close)=self.late.borrow_mut().take(){close(value);}
    }
    fn complete(&self,result:std::result::Result<T,glib::Error>) {
        if self.abandoned.get(){
            if let Ok(value)=result {self.close_value(value);}
        }else{*self.value.borrow_mut()=Some(result);}
    }
    fn abandon(&self){
        self.abandoned.set(true);
        if let Some(Ok(value))=self.value.borrow_mut().take(){self.close_value(value);}
    }
}

fn phase<T: 'static>(
    context:&MainContext, outer:&Cancellable,
    initiate:impl FnOnce(&Cancellable,Box<dyn FnOnce(std::result::Result<T,glib::Error>)>),
    late:impl FnOnce(T)+'static,
)->Result<T>{
    if outer.is_cancelled(){return Err(Hold::Refused);}
    let slot=Slot::new(late);
    let cb=slot.clone();
    let cancel=Cancellable::new();
    initiate(&cancel,Box::new(move |result|cb.complete(result)));
    let deadline=Instant::now()+PHASE_TIMEOUT;
    loop {
        if outer.is_cancelled() || Instant::now()>=deadline {
            // Any already-returned object is treated as late too. Fence
            // before cancel; never readopt an object after owner revocation.
            slot.abandon();
            cancel.cancel();
            return Err(Hold::TimeoutCleanupPending);
        }
        if let Some(result)=slot.value.borrow_mut().take(){return result.map_err(|_|Hold::Refused);}
        context.iteration(false);
        thread::sleep(Duration::from_millis(1));
    }
}
fn close_stream(stream:SocketConnection){
    stream.close_async(Priority::DEFAULT,Cancellable::NONE,|_|{});
}
fn close_late(connection:DBusConnection){
    connection.set_exit_on_close(false);
    connection.close(Cancellable::NONE,|_|{});
}
fn connect(context:&MainContext,outer:&Cancellable)->Result<DBusConnection>{
    stock_socket()?;
    let client=SocketClient::new();
    client.set_enable_proxy(false);
    client.set_tls(false);
    client.set_family(SocketFamily::Unix);
    client.set_timeout(2);
    let address=UnixSocketAddress::new(Path::new(SOCKET));
    let stream=phase(context,outer,|cancel,done|client.connect_async(&address,Some(cancel),done),close_stream)?;
    if stock_socket().is_err() || root_peer(&stream).is_err(){
        close_stream(stream);
        return Err(Hold::CloseUnconfirmed);
    }
    let observer=DBusAuthObserver::new();
    observer.connect_allow_mechanism(|_,mechanism|mechanism=="EXTERNAL");
    let connection=phase(context,outer,|cancel,done|
        DBusConnection::new(&stream,None,
            DBusConnectionFlags::AUTHENTICATION_CLIENT|DBusConnectionFlags::MESSAGE_BUS_CONNECTION,
            Some(&observer),Some(cancel),done),close_late)?;
    // Do not interact with stream again after handing it to GDBus.
    connection.set_exit_on_close(false);
    if connection.is_closed() || !connection.unique_name().is_some_and(|name|unique(name.as_str())){
        close_late(connection);
        return Err(Hold::CloseUnconfirmed);
    }
    Ok(connection)
}

fn strict_reply(context:&MainContext,outer:&Cancellable,connection:&DBusConnection,
                dest:&str,path:&str,interface:&str,method:&str,args:&Variant,
                signature:&str)->Result<Variant>{
    let call=DBusMessage::new_method_call(Some(dest),path,Some(interface),method);
    call.set_flags(DBusMessageFlags::NO_AUTO_START);
    call.set_body(args);
    let sent=Cell::new(0);
    let reply=phase(context,outer,|cancel,done|{
        sent.set(connection.send_message_with_reply(&call,DBusSendMessageFlags::NONE,
            RPC_MS,Some(cancel),done));
    },drop)?;
    // No FD-bearing response is valid in this read-only preflight. Dropping
    // a rejected/late DBusMessage also drops its owning FD list.
    if reply.message_type()!=DBusMessageType::MethodReturn || sent.get()==0 ||
        reply.reply_serial()!=sent.get() || reply.sender().as_deref()!=Some(dest) ||
        reply.num_unix_fds()!=0 || reply.unix_fd_list().is_some(){return Err(Hold::Refused);}
    let body=reply.body().ok_or(Hold::Refused)?;
    if body.type_().as_str()!=signature{return Err(Hold::Refused);}
    Ok(body)
}
fn owner(context:&MainContext,outer:&Cancellable,c:&DBusConnection)->Result<String>{
    let (peer,)=strict_reply(context,outer,c,DAEMON,DAEMON_PATH,DAEMON,"GetNameOwner",
        &(LOGIN,).to_variant(),"(s)")?.get::<(String,)>().ok_or(Hold::Refused)?;
    if !unique(&peer){return Err(Hold::Refused);}
    let (uid,)=strict_reply(context,outer,c,DAEMON,DAEMON_PATH,DAEMON,"GetConnectionUnixUser",
        &(peer.as_str(),).to_variant(),"(u)")?.get::<(u32,)>().ok_or(Hold::Refused)?;
    if uid!=0{return Err(Hold::Refused);}
    Ok(peer)
}
fn snapshot(context:&MainContext,outer:&Cancellable,c:&DBusConnection)->Result<()>{
    let peer=owner(context,outer,c)?;
    let value=strict_reply(context,outer,c,&peer,LOGIN_PATH,"org.freedesktop.DBus.Properties","Get",
        &(MANAGER,"PreparingForSleep").to_variant(),"(v)")?;
    if value.child_value(0).as_variant().and_then(|v|v.get::<bool>())!=Some(false)
        || owner(context,outer,c)?!=peer || c.is_closed(){return Err(Hold::Refused);}
    Ok(())
}

/// Source-only candidate preflight on a dedicated, caller-owned GLib context.
/// No normal route calls this. Calling thread must own and continuously service
/// that private thread-default context, including late asynchronous closures.
/// Success is a read-only snapshot, never a grant or permission to dispatch.
pub(crate) fn preflight(context:&MainContext,outer:&Cancellable)->Result<()>{
    if !context.is_owner() || MainContext::thread_default().as_ref()!=Some(context)
        || context==&MainContext::default(){return Err(Hold::Refused);}
    let connection=connect(context,outer)?;
    let result=snapshot(context,outer,&connection);
    // Close independently of owner cancellation. Do not return connection,
    // inhibitor, or proof token to any caller.
    let close_cancel=Cancellable::new();
    let closed=phase(context,&close_cancel,|cancel,done|connection.close(Some(cancel),done),drop);
    if closed.is_err() || !connection.is_closed(){return Err(Hold::CloseUnconfirmed);}
    result
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn identity_rejects_names_and_injection(){
        assert!(unique(":1.42"));
        for bad in [LOGIN,":1.",":1.2.3",":1.2'",""]{assert!(!unique(bad));}
    }
    #[test]
    fn cancelled_slot_never_adopts_late_resource(){
        let closed=Rc::new(Cell::new(false));
        let seen=closed.clone();
        let slot=Slot::new(move |_|seen.set(true));
        slot.abandon();
        slot.complete(Ok(5));
        assert!(closed.get());
        assert!(slot.value.borrow().is_none());
        let closed=Rc::new(Cell::new(false));
        let seen=closed.clone();
        let slot=Slot::new(move |_|seen.set(true));
        slot.complete(Ok(5));
        slot.abandon();
        assert!(closed.get());
    }
    #[test]
    fn exact_boolean_variant_not_string(){
        let good=(true.to_variant(),).to_variant();
        let bad=("true".to_variant(),).to_variant();
        assert_eq!(good.child_value(0).as_variant().and_then(|v|v.get::<bool>()),Some(true));
        assert_eq!(bad.child_value(0).as_variant().and_then(|v|v.get::<bool>()),None);
    }
}


// This module remains exclusive to the private example, never the app.
// The delay-only diagnostic has a separate guest admission marker. The
// ordinary lifecycle worker path remains hard-disabled.
#[path = "trusted_logind_stage2.rs"]
mod stage2;

// Only the separate signed-guest marker may call the inactive-work diagnostic.
pub(crate) fn delay_probe(context:&MainContext,outer:&Cancellable)->Result<()>{
    stage2::delay_probe(context,outer)
}
