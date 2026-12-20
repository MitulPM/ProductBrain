import { createRoot } from 'react-dom/client';
import { DraftEditor } from '../../src/draft';
import '../../src/start.css';

const evidence = 'Guest comments must not add a paid seat. Existing paid editors keep edit access.';
const reference = 'fixture-guest-policy-v1#text';
const draft = {
  product:'a'.repeat(32), draft:'b'.repeat(32), revision:1, receipt:'fixture-saved-draft',
  body:{title:'Guest comments guardrails',active_case:'earlier-invites',cases:[
    {id:'earlier-invites',name:'Earlier invitations',condition:'Invited before the change',outcome:'Keep prior guest access.'},
    {id:'new-invites',name:'New invitations',condition:'Invited after the change',outcome:'Guests can leave comments.'},
  ]},
};
// Local deterministic adapter: no workspace, owner, network, approval or real storage.
Object.defineProperty(window,'__TAURI_INTERNALS__',{value:{
  invoke:async (name:string,args?:{operation?:string;value?:{reference?:string}})=>{
    if(name==='edit_draft' && args?.operation==='read_draft')return {state:'draft',record:draft};
    if(name==='edit_draft' && args?.operation==='read_evidence' && args.value?.reference===reference)
      return {state:'passage',passage:{reference,source_id:'fixture-source',caption:'Guest policy',
        bytes:btoa(evidence),lines:1}};
    if(name==='edit_draft' && args?.operation==='save_draft')return {state:'unavailable'};
    return {state:'unavailable'};
  },
}});
createRoot(document.getElementById('root')!).render(<main><DraftEditor /></main>);
