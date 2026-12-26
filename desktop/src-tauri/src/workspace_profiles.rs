// App-owned startup-only workspace profiles. No arbitrary paths or import.
use serde::{Deserialize, Serialize};
use std::{ffi::CString, fs, io::{Read, Write}, os::{fd::{AsRawFd,FromRawFd},unix::{ffi::OsStrExt, fs::{DirBuilderExt, MetadataExt, OpenOptionsExt}}}, path::{Path, PathBuf}};
pub const DEFAULT: &str = "local-default";
const LIMIT: usize = 32;
const ERR: &str = "The private workspace profile is unavailable.";
const ROOT: &str = "profiles-v1";
#[derive(Clone, Serialize)]
pub struct ProfileInfo { pub id: String, pub label: String }
#[derive(Serialize)]
pub struct ProfileCatalog { pub profiles: Vec<ProfileInfo>, pub unavailable: usize }
#[derive(Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Descriptor { version: u8, id: String, label: String, workspace: String }
#[derive(Clone, Deserialize, Serialize, PartialEq, Eq, Debug)]
#[serde(deny_unknown_fields)]
pub struct ProductBinding { pub product: String, pub draft: String }
#[derive(Clone)]
pub struct Target { pub path: PathBuf, pub identity: String, pub product: Option<ProductBinding> }
pub fn opaque(s: &str) -> bool { s.len()==32 && s.bytes().all(|c|c.is_ascii_digit()||(b'a'..=b'f').contains(&c)) }
fn name(s:&str)->bool{!s.trim().is_empty()&&s.trim()==s&&s.len()<=80&&!s.chars().any(char::is_control)}
fn private_dir(path:&Path)->Result<fs::Metadata,&'static str>{
    if fs::canonicalize(path).map_err(|_|ERR)?.as_path()!=path{return Err(ERR);}
    let m=fs::symlink_metadata(path).map_err(|_|ERR)?;
    if !m.is_dir()||m.uid()!=unsafe{libc::geteuid()}||m.mode()&0o7777!=0o700{return Err(ERR);}
    Ok(m)
}
pub fn identity(path:&Path)->Result<String,&'static str>{let m=private_dir(path)?;Ok(format!("{:x}:{:x}",m.dev(),m.ino()))}
fn owned_data(path:&Path)->Result<(),&'static str>{
    if fs::canonicalize(path).map_err(|_|ERR)?.as_path()!=path{return Err(ERR);}
    let m=fs::symlink_metadata(path).map_err(|_|ERR)?;
    if !m.is_dir()||m.uid()!=unsafe{libc::geteuid()}||m.mode()&0o022!=0{return Err(ERR);} Ok(())
}
const APP_DATA_IDENTIFIER:&str="org.productbrain.desktop";

// GUI main calls this before constructing any Tauri/WebKit runtime. App-owned
// defaults must be private even when the desktop session inherited umask 002.
// CLI/skill-only invocations do not call this GUI bootstrap.
pub fn prepare_gui_data_before_webview()->Result<(),&'static str>{
    // Single-threaded main before runtime setup; retain any stricter inherited
    // mask. WebKit and the later private owner inherit this process mask.
    unsafe{let inherited=libc::umask(0o077);libc::umask(inherited|0o077);}
    let absolute=|name|std::env::var_os(name).map(PathBuf::from).filter(|p|p.is_absolute());
    let base=absolute("XDG_DATA_HOME").or_else(||absolute("HOME").map(|p|p.join(".local/share"))).ok_or(ERR)?;
    prepare_private_app_data(&base)
}
fn prepare_private_app_data(base:&Path)->Result<(),&'static str>{
    // If the platform's data base does not exist, leave parent creation to
    // normal Tauri platform resolution under the restrictive process mask.
    // Never create or chmod unrelated parent paths. For an existing base,
    // anchor mkdirat to the verified owned directory, not a replaceable path.
    if !base.is_absolute(){return Err(ERR);}
    let named=match fs::symlink_metadata(base){
        Ok(m)=>m,
        Err(e) if e.kind()==std::io::ErrorKind::NotFound=>return Ok(()),
        Err(_)=>return Err(ERR)
    };
    if !named.is_dir()||named.uid()!=unsafe{libc::geteuid()}||
        fs::canonicalize(base).map_err(|_|ERR)?.as_path()!=base{return Err(ERR);}
    let parent=fs::OpenOptions::new().read(true).custom_flags(libc::O_DIRECTORY|libc::O_NOFOLLOW|libc::O_CLOEXEC).open(base).map_err(|_|ERR)?;
    let held=parent.metadata().map_err(|_|ERR)?;
    if named.dev()!=held.dev()||named.ino()!=held.ino()||held.uid()!=unsafe{libc::geteuid()}{return Err(ERR);}
    let name=CString::new(APP_DATA_IDENTIFIER).map_err(|_|ERR)?;
    let created=unsafe{libc::mkdirat(parent.as_raw_fd(),name.as_ptr(),0o700)}==0;
    if !created&&std::io::Error::last_os_error().kind()!=std::io::ErrorKind::AlreadyExists{return Err(ERR);}
    let fd=unsafe{libc::openat(parent.as_raw_fd(),name.as_ptr(),libc::O_RDONLY|libc::O_DIRECTORY|libc::O_NOFOLLOW|libc::O_CLOEXEC)};
    if fd<0{return Err(ERR);}
    let child=unsafe{fs::File::from_raw_fd(fd)};
    let observed=child.metadata().map_err(|_|ERR)?;
    let target=base.join(APP_DATA_IDENTIFIER);
    owned_data(&target)?;
    let current=fs::symlink_metadata(&target).map_err(|_|ERR)?;
    if current.dev()!=observed.dev()||current.ino()!=observed.ino()||observed.uid()!=unsafe{libc::geteuid()}||
        (created&&observed.mode()&0o7777!=0o700){return Err(ERR);}
    Ok(())
}
fn mkdir(path:&Path)->Result<(),&'static str>{
    let mut b=fs::DirBuilder::new();b.mode(0o700);
    match b.create(path){Ok(())=>(),Err(e) if e.kind()==std::io::ErrorKind::AlreadyExists=>(),Err(_)=>return Err(ERR)}
    private_dir(path)?;Ok(())
}
fn root(data:&Path,create:bool)->Result<Option<PathBuf>,&'static str>{
    if create{let mut b=fs::DirBuilder::new();b.recursive(true).mode(0o700);b.create(data).map_err(|_|ERR)?;}
    if !data.exists()&&!create{return Ok(None);}
    owned_data(data)?;let p=data.join(ROOT);
    if create{mkdir(&p)?;}else if !p.exists(){return Ok(None);}
    private_dir(&p)?;Ok(Some(p))
}
fn read<T:for<'de> Deserialize<'de>>(path:&Path)->Result<T,&'static str>{
    let file=fs::OpenOptions::new().read(true).custom_flags(libc::O_NOFOLLOW|libc::O_NONBLOCK).open(path).map_err(|_|ERR)?;
    let m=file.metadata().map_err(|_|ERR)?;
    if !m.is_file()||m.uid()!=unsafe{libc::geteuid()}||m.mode()&0o7777!=0o600||m.nlink()!=1||m.len()>4096{return Err(ERR);}
    let mut bytes=Vec::new();file.take(4097).read_to_end(&mut bytes).map_err(|_|ERR)?;
    let n=fs::symlink_metadata(path).map_err(|_|ERR)?;
    if bytes.len()!=m.len() as usize||m.dev()!=n.dev()||m.ino()!=n.ino()||m.mtime()!=n.mtime()||m.mtime_nsec()!=n.mtime_nsec(){return Err(ERR);}
    serde_json::from_slice(&bytes).map_err(|_|ERR)
}
fn write<T:Serialize>(path:&Path,value:&T)->Result<(),&'static str>{
    let bytes=serde_json::to_vec(value).map_err(|_|ERR)?;
    let mut f=fs::OpenOptions::new().write(true).create_new(true).mode(0o600).custom_flags(libc::O_NOFOLLOW).open(path).map_err(|_|ERR)?;
    f.write_all(&bytes).map_err(|_|ERR)?;f.sync_all().map_err(|_|ERR)?;Ok(())
}
fn sync(path:&Path)->Result<(),&'static str>{fs::File::open(path).and_then(|f|f.sync_all()).map_err(|_|ERR)}
fn publish(stage:&Path,target:&Path)->Result<(),&'static str>{
    let s=CString::new(stage.as_os_str().as_bytes()).map_err(|_|ERR)?;
    let t=CString::new(target.as_os_str().as_bytes()).map_err(|_|ERR)?;
    if unsafe{libc::renameat2(libc::AT_FDCWD,s.as_ptr(),libc::AT_FDCWD,t.as_ptr(),libc::RENAME_NOREPLACE)}!=0{return Err(ERR);} Ok(())
}
fn descriptor(root:&Path,id:&str)->Result<(Descriptor,Target),&'static str>{
    if !opaque(id){return Err(ERR);}
    let envelope=root.join(id);private_dir(&envelope)?;
    let r:Descriptor=read(&envelope.join("profile.json"))?;
    let path=envelope.join("workspace-v1");let observed=identity(&path)?;
    if r.version!=1||r.id!=id||!name(&r.label)||r.workspace!=observed{return Err(ERR);}
    let bound=envelope.join("product.json");
    let product=if fs::symlink_metadata(&bound).is_ok(){
        let known:ProductBinding=read(&bound)?;
        if !opaque(&known.product)||!opaque(&known.draft){return Err(ERR);}
        let m=fs::symlink_metadata(path.join("drafts-v1.sqlite3")).map_err(|_|ERR)?;
        if !m.is_file()||m.uid()!=unsafe{libc::geteuid()}||m.nlink()!=1||m.mode()&0o022!=0{return Err(ERR);}
        Some(known)
    }else{
        if fs::read_dir(&path).map_err(|_|ERR)?.next().is_some(){return Err(ERR);}
        None
    };
    Ok((r,Target{path,identity:observed,product}))
}
pub fn list(data:&Path)->Result<ProfileCatalog,&'static str>{
    let mut result=ProfileCatalog{profiles:vec![ProfileInfo{id:DEFAULT.into(),label:"Default workspace".into()}],unavailable:0};
    let Some(root)=root(data,false)? else{return Ok(result);};
    for (index,entry) in fs::read_dir(&root).map_err(|_|ERR)?.enumerate(){
        if index>=LIMIT*4{return Err(ERR);}
        let Ok(entry)=entry else{result.unavailable+=1;continue;};
        let Ok(id)=entry.file_name().into_string() else{result.unavailable+=1;continue;};
        if id==".profile-catalog.writer" {
            // Only the expected private lock file is excluded from the count.
            if !fs::symlink_metadata(entry.path()).is_ok_and(|m|m.is_file()&&m.uid()==unsafe{libc::geteuid()}&&
                m.nlink()==1&&m.mode()&0o7777==0o600){result.unavailable+=1;}
            continue;
        }
        if !opaque(&id){result.unavailable+=1;continue;}
        match descriptor(&root,&id){
            Ok((r,_))=>{
                if result.profiles.len()>LIMIT{return Err(ERR);}
                result.profiles.push(ProfileInfo{id,label:r.label});
            }
            Err(_)=>result.unavailable+=1,
        }
    }
    result.profiles[1..].sort_by(|a,b|a.label.cmp(&b.label).then(a.id.cmp(&b.id)));
    Ok(result)
}
pub fn resolve(data:&Path,id:&str)->Result<Target,&'static str>{
    descriptor(&root(data,false)?.ok_or(ERR)?,id).map(|(_,t)|t)
}
pub fn create(data:&Path,label:&str)->Result<ProfileInfo,&'static str>{
    if !name(label){return Err(ERR);}
    let root=root(data,true)?.ok_or(ERR)?;
    // Serialize profile publication and duplicate-label checks across app
    // processes. The empty lock inode is retained; no replacement race.
    let lock=fs::OpenOptions::new().read(true).write(true).create(true).mode(0o600).custom_flags(libc::O_NOFOLLOW|libc::O_NONBLOCK)
        .open(root.join(".profile-catalog.writer")).map_err(|_|ERR)?;
    let m=lock.metadata().map_err(|_|ERR)?;
    if !m.is_file()||m.uid()!=unsafe{libc::geteuid()}||m.nlink()!=1||m.mode()&0o7777!=0o600||
        unsafe{libc::flock(lock.as_raw_fd(),libc::LOCK_EX|libc::LOCK_NB)}!=0{return Err(ERR);}
    let existing=list(data)?;
    if existing.unavailable!=0||existing.profiles.len()>LIMIT||existing.profiles.iter().any(|p|p.label.eq_ignore_ascii_case(label)){return Err(ERR);}
    let mut random=[0u8;16];getrandom::fill(&mut random).map_err(|_|ERR)?;
    let id=random.iter().map(|b|format!("{b:02x}")).collect::<String>();
    let stage=tempfile::Builder::new().prefix(".pb-new-profile-").tempdir_in(&root).map_err(|_|ERR)?;
    private_dir(stage.path())?;let ws=stage.path().join("workspace-v1");mkdir(&ws)?;
    let record=Descriptor{version:1,id:id.clone(),label:label.into(),workspace:identity(&ws)?};
    write(&stage.path().join("profile.json"),&record)?;sync(&ws)?;sync(stage.path())?;
    publish(stage.path(),&root.join(&id))?;sync(&root)?;
    Ok(ProfileInfo{id,label:label.into()})
}
pub fn bind_product(target:&Target,observed:&ProductBinding)->Result<(),&'static str>{
    if !opaque(&observed.product)||!opaque(&observed.draft)||identity(&target.path)?!=target.identity{return Err(ERR);}
    if let Some(expected)=&target.product{return if expected==observed{Ok(())}else{Err(ERR)};}
    let envelope=target.path.parent().ok_or(ERR)?;private_dir(envelope)?;
    write(&envelope.join("product.json"),observed)?;sync(envelope)
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]
    fn managed_identity_and_binding(){
        let t=tempfile::tempdir().unwrap();let data=t.path().join("data");
        assert_eq!(list(&data).unwrap().profiles.len(),1);assert!(!data.exists());
        let a=create(&data,"Workspace A").unwrap();let b=create(&data,"Workspace B").unwrap();
        assert_eq!(fs::symlink_metadata(&data).unwrap().mode()&0o7777,0o700);
        assert!(create(&data,"workspace a").is_err());
        assert_ne!(a.id,b.id);let at=resolve(&data,&a.id).unwrap();let bt=resolve(&data,&b.id).unwrap();
        assert_ne!(at.identity,bt.identity);assert_eq!(list(&data).unwrap().profiles.len(),3);
        let p=ProductBinding{product:"a".repeat(32),draft:"b".repeat(32)};
        fs::write(at.path.join("drafts-v1.sqlite3"),b"scope identity fixture").unwrap();
        bind_product(&at,&p).unwrap();let opened=resolve(&data,&a.id).unwrap();
        assert_eq!(opened.product.as_ref(),Some(&p));
        assert!(bind_product(&opened,&ProductBinding{product:"c".repeat(32),draft:"b".repeat(32)}).is_err());
        assert!(resolve(&data,"../escape").is_err());
    }
    #[test]
    fn stale_inode_or_partial_initialization_denied(){
        let t=tempfile::tempdir().unwrap();let data=t.path().join("data");
        let a=create(&data,"A").unwrap();let target=resolve(&data,&a.id).unwrap();
        fs::write(target.path.join("unexpected"),b"not empty").unwrap();
        assert!(resolve(&data,&a.id).is_err());
        fs::rename(&target.path,target.path.with_file_name("old")).unwrap();mkdir(&target.path).unwrap();
        assert!(resolve(&data,&a.id).is_err());
    }
    #[test]
    fn unrelated_damage_leaves_healthy_profiles_selectable_without_new_creation(){
        let t=tempfile::tempdir().unwrap();let data=t.path().join("data");
        let a=create(&data,"A").unwrap();let b=create(&data,"B").unwrap();
        let partial=create(&data,"Interrupted").unwrap();
        let corrupt=create(&data,"Damaged").unwrap();
        let at=resolve(&data,&partial.id).unwrap();
        let ct=resolve(&data,&corrupt.id).unwrap();
        let debris=at.path.join("unfinished");
        let descriptor=ct.path.parent().unwrap().join("profile.json");
        fs::write(&debris,b"partial initialization").unwrap();
        fs::write(&descriptor,b"damaged descriptor").unwrap();
        let catalog=list(&data).unwrap();assert_eq!(catalog.unavailable,2);
        assert_eq!(catalog.profiles.iter().map(|p|p.id.as_str()).collect::<Vec<_>>(),vec![DEFAULT,a.id.as_str(),b.id.as_str()]);
        assert!(resolve(&data,&a.id).is_ok());assert!(resolve(&data,&b.id).is_ok());
        assert!(resolve(&data,&partial.id).is_err());assert!(resolve(&data,&corrupt.id).is_err());
        assert!(create(&data,"Unrelated").is_err());assert!(create(&data,"Damaged").is_err());
        assert_eq!(fs::read(&debris).unwrap(),b"partial initialization");
        assert_eq!(fs::read(&descriptor).unwrap(),b"damaged descriptor");
    }
    #[test]
    fn existing_group_writable_catalog_root_is_not_silently_changed(){
        use std::os::unix::fs::PermissionsExt;
        let t=tempfile::tempdir().unwrap();let data=t.path().join("data");
        fs::create_dir(&data).unwrap();
        fs::set_permissions(&data,fs::Permissions::from_mode(0o775)).unwrap();
        assert!(list(&data).is_err());assert!(create(&data,"Unsafe root").is_err());
        assert_eq!(fs::symlink_metadata(&data).unwrap().mode()&0o7777,0o775);
    }

    #[test]
    fn gui_bootstrap_uses_private_mode_under_umask002(){
        let t=tempfile::tempdir().unwrap();let base=t.path().join("xdg-data");mkdir(&base).unwrap();
        let sibling=base.join("untouched");fs::write(&sibling,b"untouched sibling").unwrap();
        let before=fs::symlink_metadata(&sibling).unwrap();
        // Isolated test process: no global umask change to other Rust tests.
        let status=std::process::Command::new("/bin/sh").args(["-c","umask 002; exec \"$1\" --ignored --exact workspace_profiles::tests::gui_bootstrap_umask002_child","pb-test"])
            .arg(std::env::current_exe().unwrap()).env("XDG_DATA_HOME",&base).env("PB_GUI_BOOTSTRAP_TEST","1").status().unwrap();
        assert!(status.success());
        let app=base.join(APP_DATA_IDENTIFIER);
        assert_eq!(fs::symlink_metadata(&app).unwrap().mode()&0o7777,0o700);
        assert!(fs::read_dir(&app).unwrap().next().is_none());
        let after=fs::symlink_metadata(&sibling).unwrap();
        assert_eq!((before.dev(),before.ino(),before.mode()),(after.dev(),after.ino(),after.mode()));
        assert_eq!(fs::read(&sibling).unwrap(),b"untouched sibling");
    }
    #[test]
    #[ignore = "only invoked by isolated umask bootstrap test"]
    fn gui_bootstrap_umask002_child(){
        assert_eq!(std::env::var("PB_GUI_BOOTSTRAP_TEST").unwrap_or_default(),"1");
        let base=PathBuf::from(std::env::var_os("XDG_DATA_HOME").unwrap());
        assert_eq!(base.file_name().unwrap(),"xdg-data");
        private_dir(&base).unwrap();
        prepare_gui_data_before_webview().unwrap();
        assert_eq!(unsafe{libc::umask(0o077)},0o077);
        private_dir(&base.join(APP_DATA_IDENTIFIER)).unwrap();
    }
    #[test]
    fn gui_bootstrap_never_repairs_existing_untrusted_root_or_follows_link(){
        use std::os::unix::fs::{PermissionsExt,symlink};
        let t=tempfile::tempdir().unwrap();let base=t.path().join("xdg-data");mkdir(&base).unwrap();
        let app=base.join(APP_DATA_IDENTIFIER);
        fs::create_dir(&app).unwrap();fs::set_permissions(&app,fs::Permissions::from_mode(0o775)).unwrap();
        assert!(prepare_private_app_data(&base).is_err());
        assert_eq!(fs::symlink_metadata(&app).unwrap().mode()&0o7777,0o775);
        fs::remove_dir(&app).unwrap();
        let sibling=t.path().join("outside");mkdir(&sibling).unwrap();symlink(&sibling,&app).unwrap();
        assert!(prepare_private_app_data(&base).is_err());assert!(fs::symlink_metadata(&app).unwrap().file_type().is_symlink());
        assert!(fs::read_dir(sibling).unwrap().next().is_none());
    }

}
