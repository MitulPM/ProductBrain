//! Save the exact explicitly selected unapproved editor buffer, without opening
//! the database or granting authority. Native-only folder selection, no replace.
use serde_json::Value;
use std::{ffi::CString, fs::{self,File}, io::{Read,Seek,SeekFrom,Write},
    os::{fd::{AsRawFd,FromRawFd},unix::{ffi::OsStrExt,fs::MetadataExt}},
    path::{Component,Path}};

const MAX:usize=4*1024*1024;
pub const FILENAME:&str="ProductBrain-unsaved-draft.json";

// A strict typed decode rejects duplicate and unknown keys before the exact
// original JSON string is written. The Value checks below retain required
// nullable field presence and enforce the editor's size and ID limits.
#[allow(dead_code)]
#[derive(serde::Deserialize)]
#[serde(deny_unknown_fields)]
struct CopyEnvelope { format:String, based_on_revision:u64, body:CopyBody }
#[allow(dead_code)]
#[derive(serde::Deserialize)]
#[serde(deny_unknown_fields)]
struct CopyBody { title:String, active_case:String, cases:Vec<CopyCase> }
#[allow(dead_code)]
#[derive(serde::Deserialize)]
#[serde(deny_unknown_fields)]
struct CopyCase { id:String, name:String, condition:String, outcome:Option<String>, action:Option<String> }
fn hex_id(s:&str)->bool{s.len()==32&&s.bytes().all(|c| c.is_ascii_digit()||(b'a'..=b'f').contains(&c))}
fn text(v:&Value,limit:usize)->bool{v.as_str().is_some_and(|s|s.encode_utf16().count()<=limit)}
pub fn validate(buffer:&str)->bool{
    if buffer.len()>MAX||serde_json::from_str::<CopyEnvelope>(buffer).is_err(){return false;}
    let Ok(v)=serde_json::from_str::<Value>(buffer) else{return false;};
    let Some(root)=v.as_object() else{return false;};
    if root.len()!=3||root.get("format").and_then(Value::as_str)!=Some("productbrain-draft-copy-v1")
        ||root.get("based_on_revision").and_then(Value::as_u64).is_none_or(|n| n>i64::MAX as u64){return false;}
    let Some(body)=root.get("body").and_then(Value::as_object) else{return false;};
    if body.len()!=3||!body.get("title").is_some_and(|v|text(v,512)){return false;}
    let Some(active)=body.get("active_case").and_then(Value::as_str).filter(|x|hex_id(x)) else{return false;};
    let Some(cases)=body.get("cases").and_then(Value::as_array) else{return false;};
    if cases.is_empty()||cases.len()>50{return false;}
    let mut ids=std::collections::HashSet::new();
    for row in cases{
        let Some(row)=row.as_object() else{return false;};
        if !(row.len()==4||row.len()==5&&row.get("action").is_some_and(|v|v.is_null()||text(v,4096)))
            ||!row.get("name").is_some_and(|v|text(v,512))
            ||!row.get("condition").is_some_and(|v|text(v,4096))
            ||!row.get("outcome").is_some_and(|v|v.is_null()||text(v,4096)){return false;}
        let Some(id)=row.get("id").and_then(Value::as_str).filter(|x|hex_id(x)) else{return false;};
        if !ids.insert(id){return false;}
    }
    ids.contains(active)
}
fn same(a:&fs::Metadata,b:&fs::Metadata)->bool{
    a.dev()==b.dev()&&a.ino()==b.ino()&&a.uid()==b.uid()&&a.mode()&0o7777==b.mode()&0o7777
}
fn fail()->std::io::Error{std::io::Error::other("Private draft copy unavailable")}
fn open_at(dir:&File,name:&CString,flags:i32,mode:libc::mode_t)->std::io::Result<File>{
    let fd=unsafe{libc::openat(dir.as_raw_fd(),name.as_ptr(),flags,mode)};
    if fd<0{return Err(std::io::Error::last_os_error());}
    Ok(unsafe{File::from_raw_fd(fd)})
}
fn directory(path:&Path)->std::io::Result<File>{
    use std::os::unix::fs::OpenOptionsExt;
    let mut current=fs::OpenOptions::new().read(true).custom_flags(libc::O_DIRECTORY|libc::O_NOFOLLOW|libc::O_CLOEXEC).open("/")?;
    for component in path.components(){
        match component{
            Component::RootDir=>{},
            Component::Normal(name)=>current=open_at(&current,&CString::new(name.as_bytes()).map_err(|_|fail())?,
                libc::O_RDONLY|libc::O_DIRECTORY|libc::O_NOFOLLOW|libc::O_CLOEXEC,0)?,
            _=>return Err(fail())
        }
    }
    Ok(current)
}
pub fn save(buffer:&str,parent:&Path,selected:&fs::Metadata,app_data:&Path)->std::io::Result<()>{
    if !validate(buffer)||!parent.is_absolute()||fs::canonicalize(parent)?!=parent
        ||parent.starts_with(app_data)||!selected.is_dir()||selected.uid()!=unsafe{libc::geteuid()}
        ||selected.mode()&0o7777!=0o700{return Err(fail());}
    let dir=directory(parent)?;
    let same_parent=||->std::io::Result<bool>{Ok(fs::canonicalize(parent)?==parent&&same(&dir.metadata()?,selected)
        &&same(&fs::symlink_metadata(parent)?,selected))};
    if !same_parent()?{return Err(fail());}
    let mut random=[0u8;16];getrandom::fill(&mut random).map_err(|_|fail())?;
    let temp=CString::new(format!(".productbrain-copy-{}",random.iter().map(|b|format!("{b:02x}")).collect::<String>())).map_err(|_|fail())?;
    let name=CString::new(FILENAME).map_err(|_|fail())?;
    let mut out=open_at(&dir,&temp,libc::O_RDWR|libc::O_CREAT|libc::O_EXCL|libc::O_NOFOLLOW|libc::O_CLOEXEC,0o600)?;
    let identity=out.metadata()?;
    let result=(||{
        if !identity.is_file()||identity.nlink()!=1||identity.mode()&0o7777!=0o600||identity.uid()!=unsafe{libc::geteuid()}{return Err(fail());}
        out.write_all(buffer.as_bytes())?;out.sync_all()?;out.seek(SeekFrom::Start(0))?;
        let mut bytes=Vec::new();Read::by_ref(&mut out).take((MAX+1) as u64).read_to_end(&mut bytes)?;
        let check=open_at(&dir,&temp,libc::O_RDONLY|libc::O_NOFOLLOW|libc::O_CLOEXEC,0)?;
        if bytes!=buffer.as_bytes()||!same(&check.metadata()?,&identity)||!same_parent()?{return Err(fail());}
        let published=unsafe{libc::renameat2(dir.as_raw_fd(),temp.as_ptr(),dir.as_raw_fd(),name.as_ptr(),libc::RENAME_NOREPLACE)};
        if published!=0{return Err(std::io::Error::last_os_error());}
        dir.sync_all()?;
        let mut final_file=open_at(&dir,&name,libc::O_RDONLY|libc::O_NOFOLLOW|libc::O_CLOEXEC,0)?;
        let mut final_bytes=Vec::new();Read::by_ref(&mut final_file).take((MAX+1) as u64).read_to_end(&mut final_bytes)?;
        if !same(&final_file.metadata()?,&identity)||final_file.metadata()?.nlink()!=1||final_bytes!=buffer.as_bytes()||!same_parent()?{return Err(fail());}
        Ok(())
    })();
    if let Ok(check)=open_at(&dir,&temp,libc::O_RDONLY|libc::O_NOFOLLOW|libc::O_CLOEXEC,0){
        if check.metadata().is_ok_and(|value|same(&value,&identity)){
            unsafe{libc::unlinkat(dir.as_raw_fd(),temp.as_ptr(),0);}
        }
    }
    result
}

#[cfg(test)]
mod tests{
    use super::*;
    use std::os::unix::fs::PermissionsExt;
    #[test]
    fn exact_private_copy_refuses_overwrite(){
        let root=tempfile::tempdir().unwrap();
        fs::set_permissions(root.path(),fs::Permissions::from_mode(0o700)).unwrap();
        let active=root.path().join("active");fs::create_dir(&active).unwrap();
        let dest=root.path().join("dest");fs::create_dir(&dest).unwrap();
        fs::set_permissions(&dest,fs::Permissions::from_mode(0o700)).unwrap();
        let id="1".repeat(32);
        let data=serde_json::json!({"format":"productbrain-draft-copy-v1","based_on_revision":2,"body":{
            "title":"Unsaved 🦄","active_case":id,"cases":[{"id":id,"name":"Current","condition":"Guest","outcome":"Draft only"}]
        }}).to_string();
        let meta=fs::symlink_metadata(&dest).unwrap();
        save(&data,&dest,&meta,&active).unwrap();
        assert_eq!(fs::read(dest.join(FILENAME)).unwrap(),data.as_bytes());
        assert_eq!(fs::metadata(dest.join(FILENAME)).unwrap().mode()&0o777,0o600);
        assert!(save(&data,&dest,&meta,&active).is_err());
        assert_eq!(fs::read(dest.join(FILENAME)).unwrap(),data.as_bytes());
        assert!(!validate("{\"credential\":\"x\"}"));
        assert_eq!(fs::read_dir(&dest).unwrap().count(),1);
    }
}
