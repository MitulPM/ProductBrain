// Ordinary local scope observations only. No scheduler, network request,
// content retrieval, hidden-window host, or background grant.
use serde::Serialize;
use std::{fs, io::Read, sync::Mutex, time::{SystemTime,UNIX_EPOCH}};

#[derive(Clone,Serialize)]
pub struct Observation {
    pub window:&'static str,
    pub window_action:&'static str,
    pub sleep:&'static str,
    pub local_link:&'static str,
    pub checked_at_ms:Option<u64>,
    pub next_scope:&'static str,
}
struct History {
    gap:Option<f64>,
    resumed:bool,
    minimized_requested:bool,
    returned:bool,
    termination:Option<&'static str>,
}
pub struct NativeLifecycle(Mutex<History>);

fn clock(clock:libc::clockid_t)->Option<f64>{
    let mut ts=libc::timespec{tv_sec:0,tv_nsec:0};
    if unsafe{libc::clock_gettime(clock,&mut ts)}!=0||ts.tv_sec<0||!(0..1_000_000_000).contains(&ts.tv_nsec){return None;}
    Some(ts.tv_sec as f64+ts.tv_nsec as f64/1e9)
}
fn suspend_gap()->Option<f64>{
    let before=clock(libc::CLOCK_MONOTONIC)?;
    let boot=clock(libc::CLOCK_BOOTTIME)?;
    let after=clock(libc::CLOCK_MONOTONIC)?;
    // Discard an interrupted/slow sample; never infer suspend from timing
    // jitter, user clock edits, or a single timer elapsed in the renderer.
    if after<before||after-before>0.10{return None;}
    let gap=boot-(before+after)*0.5;
    if gap< -0.10||!gap.is_finite(){None}else{Some(gap.max(0.0))}
}
pub fn window_state(visible:Option<bool>,minimized:Option<bool>)->&'static str{
    match (visible,minimized){
        (_,Some(true))=>"minimized",
        (Some(true),Some(false))=>"visible",
        (Some(false),Some(false))=>"hidden",
        _=>"unknown",
    }
}
fn link_state<'a>(states:impl Iterator<Item=&'a str>)->&'static str{
    let mut unknown=false;
    for state in states {
        match state.trim(){
            "up"=>return "local_link",
            "down"|"lowerlayerdown"|"dormant"|"notpresent"=>(),
            _=>unknown=true,
        }
    }
    if unknown{"unknown"}else{"no_active_link"}
}
fn local_link()->&'static str{
    // Stock local kernel metadata only. No device identifiers leave this
    // module; no socket, DNS, route, packet, ping or Internet probe.
    let Ok(entries)=fs::read_dir("/sys/class/net")else{return "unknown";};
    let mut states=Vec::new();
    for (i,entry) in entries.enumerate(){
        if i>=64{return "unknown";}
        let Ok(entry)=entry else{return "unknown";};
        if entry.file_name()=="lo"{continue;}
        let Ok(file)=fs::File::open(entry.path().join("operstate"))else{states.push(String::new());continue;};
        let mut value=String::new();
        if file.take(32).read_to_string(&mut value).is_err(){states.push(String::new());}else{states.push(value);}
    }
    link_state(states.iter().map(String::as_str))
}
impl History{
    fn observe_gap(&mut self,gap:Option<f64>)->&'static str{
        let Some(now)=gap else{return "unknown";};
        let previous=self.gap.replace(now);
        let Some(last)=previous else{return "unknown";};
        if now-last>=1.0 {self.resumed=true;}
        if self.resumed{"resume_observed"}else{"no_resume_observed"}
    }
}
impl Default for NativeLifecycle{
    fn default()->Self{Self(Mutex::new(History{gap:suspend_gap(),resumed:false,minimized_requested:false,returned:false,termination:None}))}
}
impl NativeLifecycle{
    pub fn minimized(&self){if let Ok(mut h)=self.0.lock(){h.minimized_requested=true;h.returned=false;}}
    pub fn focused(&self,window:&str){
        if let Ok(mut h)=self.0.lock(){if h.minimized_requested&&window=="visible"{h.returned=true;}}
    }
    pub fn terminate(&self,reason:&'static str){
        if let Ok(mut h)=self.0.lock(){
            if h.termination!=Some("quit"){h.termination=Some(reason);}
        }
    }
    pub fn termination(&self)->Option<&'static str>{self.0.lock().ok().and_then(|h|h.termination)}
    // Unlike display-only termination history, a poisoned lock cannot
    // establish that new foreground work remains admissible.
    pub fn foreground_not_terminated(&self)->bool{self.0.lock().is_ok_and(|h|h.termination.is_none())}
    pub fn observe(&self,window:&'static str)->Observation{
        let mut sleep="unknown";let mut action="none";
        if let Ok(mut h)=self.0.lock(){
            sleep=h.observe_gap(suspend_gap());
            action=if h.returned{"focused_after_minimize"}else if h.minimized_requested{"minimize_requested"}else{"none"};
        }
        Observation{window,window_action:action,sleep,local_link:local_link(),
            checked_at_ms:SystemTime::now().duration_since(UNIX_EPOCH).ok().and_then(|t|u64::try_from(t.as_millis()).ok()),
            next_scope:"none"}
    }
}

#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn scope_of_native_state(){
        let lifecycle=NativeLifecycle::default();
        assert!(lifecycle.foreground_not_terminated());
        lifecycle.terminate("close");
        assert!(!lifecycle.foreground_not_terminated());
        lifecycle.terminate("quit");
        assert!(!lifecycle.foreground_not_terminated());
        assert_eq!(window_state(Some(false),Some(true)),"minimized");
        assert_eq!(window_state(Some(false),Some(false)),"hidden");
        assert_eq!(window_state(Some(true),Some(false)),"visible");
        assert_eq!(window_state(None,None),"unknown");
        assert_eq!(link_state(["down","lowerlayerdown"].into_iter()),"no_active_link");
        assert_eq!(link_state(["up","unknown"].into_iter()),"local_link");
        assert_eq!(link_state(["unknown","down"].into_iter()),"unknown");
        assert_eq!(link_state(std::iter::empty::<&str>()),"no_active_link");
        let mut h=History{gap:Some(3.0),resumed:false,minimized_requested:false,returned:false,termination:None};
        assert_eq!(h.observe_gap(Some(3.01)),"no_resume_observed");
        assert_eq!(h.observe_gap(None),"unknown");
        assert_eq!(h.observe_gap(Some(12.0)),"resume_observed");
        assert_eq!(h.observe_gap(Some(12.01)),"resume_observed");
    }
}
