export type WorkspaceProfile={id:string;label:string};
export const defaultProfile:WorkspaceProfile={id:'local-default',label:'Default workspace'};
export function validProfile(value:unknown):value is WorkspaceProfile {
  if(!value||typeof value!=='object'||Array.isArray(value))return false;
  const p=value as WorkspaceProfile;
  return Object.keys(value).length===2&&typeof p.id==='string'&&(p.id==='local-default'||/^[a-f0-9]{32}$/.test(p.id))&&
    typeof p.label==='string'&&p.label.trim().length>0&&p.label.length<=80&&!/[\u0000-\u001f\u007f]/.test(p.label);
}
export type WorkspaceProfileCatalog={profiles:WorkspaceProfile[];unavailable:number};
export function readProfiles(value:unknown):WorkspaceProfileCatalog|null {
  if(!value||typeof value!=='object'||Array.isArray(value)||Object.keys(value).length!==2)return null;
  const {profiles,unavailable}=value as WorkspaceProfileCatalog;
  if(!Array.isArray(profiles)||profiles.length<1||profiles.length>33||!profiles.every(validProfile)||
    new Set(profiles.map(p=>p.id)).size!==profiles.length||!profiles.some(p=>p.id==='local-default')||
    !Number.isInteger(unavailable)||unavailable<0||unavailable>128||profiles.length-1+unavailable>128)return null;
  return {profiles,unavailable};
}
