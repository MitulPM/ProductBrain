import { WorkspaceHealth } from "./CanonicalKnowledge";
import providerSetupUrl from "../../../docs/ANSWER_PROVIDER.md?url&no-inline";
import skillUrl from "../../../skills/productbrain-graph/SKILL.md?url&no-inline";
import cliGuideUrl from "../../../skills/productbrain-graph/references/cli-api.md?url&no-inline";
import proposalSchemaUrl from "../../../skills/productbrain-graph/references/graph-proposal.schema.json?url&no-inline";
import {Download} from "lucide-react";
import {useState,type ReactNode} from "react";
import {ActionLink,Button,ChoiceSelect,Page,Status} from "../components/ui";
import {Input} from "../components/ui/input";
import {Separator} from "../components/ui/separator";
import {Badge} from "../components/ui/badge";
import {AlertDialog,AlertDialogContent,AlertDialogTitle,AlertDialogDescription,AlertDialogCancel,AlertDialogAction} from "../components/ui/alert-dialog";
import type {ModelStatus} from "../lib/api";
import {copyText} from "../lib/browser";
import {getPreferences,preferenceKey,type Preferences} from "../lib/preferences";
import {useResource} from "../lib/useResource";
import {useMediaQuery} from "../lib/scope";
import "./settings.css";

const validationCommand="productbrain graph validate proposal.json";
const retrieval=[
  {value:"temporal_graph",label:"Temporal graph"},{value:"graph",label:"Graph"},{value:"vector",label:"Concept vector"},
  {value:"keyword",label:"Keyword"},{value:"semantic",label:"Learned embeddings"},
];

function Row({title,help,children}: {title:string;help?:string;children:ReactNode}) {
  return <div className="v7-setting-row"><div><strong>{title}</strong>{help&&<p>{help}</p>}</div><div className="v7-setting-value">{children}</div></div>;
}

export default function Settings(){
  const [saved,setSaved]=useState(getPreferences);
  const [values,setValues]=useState(saved);
  const [confirmation,setConfirmation]=useState(false);
  const [notice,setNotice]=useState("");
  const [error,setError]=useState("");
  const [copyState,setCopyState]=useState("");
  const models=useResource<ModelStatus>("/api/v4/models");
  const systemReduced=useMediaQuery("(prefers-reduced-motion: reduce)");
  const next={...values,workspace:values.workspace.trim()};
  const dirty=(Object.keys(next) as (keyof Preferences)[]).some(key=>next[key]!==saved[key]);
  const renames=next.workspace!==saved.workspace;
  function save(){
    try{
      localStorage.setItem(preferenceKey,JSON.stringify(next));
      setSaved(next);setValues(next);setError("");
      window.dispatchEvent(new Event("productbrain:conversations"));
      document.documentElement.classList.toggle("reduce-motion",next.motion==="reduced");
      setNotice("Preferences saved.");
    }catch{setError("Browser storage is unavailable. Your changes are still in this form.");}
  }
  return <Page title="Settings"><div className="v7-settings"><div id="workspace"><WorkspaceHealth/></div>
    <form onSubmit={event=>{
      event.preventDefault();setNotice("");setError("");
      if(!next.workspace){setError("Enter a workspace name.");return;}
      if(!dirty)return;
      if(renames)setConfirmation(true);else save();
    }}>
      <section aria-labelledby="settings-workspace">
        <h2 id="settings-workspace">Workspace</h2>
        <Row title="Workspace name" help="The name identifies conversation history in this browser.">
          <Input aria-label="Workspace name" value={values.workspace} required maxLength={80} onChange={e=>setValues({...values,workspace:e.target.value})}/>
        </Row>
        {renames&&<p className="v7-setting-warning">Renaming switches to another local history. Your previous conversations remain under the old name.</p>}
      </section>
      <Separator/>
      <section aria-labelledby="settings-retrieval">
        <h2 id="settings-retrieval">Retrieval and models</h2>
        <Row title="Default retrieval" help="Used when starting a conversation."><ChoiceSelect label="Default retrieval" options={retrieval} value={values.mode} onChange={mode=>setValues({...values,mode})}/></Row>
        <Row title="Graph neighborhood depth"><ChoiceSelect label="Graph neighborhood depth" value={String(values.graphHops)} onChange={value=>setValues({...values,graphHops:Number(value)})}
          options={[1,2,3].map(n=>({value:String(n),label:`${n} ${n===1?"hop":"hops"}`}))}/></Row>
        {models.loading&&<Status kind="loading">Checking local service status…</Status>}
        {models.error&&<Status kind="error">{models.error} <Button onClick={models.retry}>Retry status</Button></Status>}
        <Row title="Answer provider" help="External Answer requests require consent each time.">
          <Badge variant="secondary">{models.data ? models.data.answer.configured ? models.data.answer.model || "Configured" : "Unconfigured"
            : models.loading ? "Checking" : "Status unavailable"}</Badge>
          <ActionLink href={providerSetupUrl} download="ANSWER_PROVIDER.md"><Download aria-hidden="true"/>Answer provider setup</ActionLink>
        </Row>
        {models.data&&<Row title="Local embeddings" help="Other retrieval methods remain available when embeddings are unavailable."><Badge variant="secondary">{models.data.semantic.configured?models.data.semantic.model_id:models.data.semantic.status==="unavailable"?"Unavailable":"Unconfigured"}</Badge></Row>}
      </section>
      <Separator/>
      <section aria-labelledby="settings-access"><h2 id="settings-access">Accessibility</h2>
        <Row title="Motion" help={`System preference: ${systemReduced?"reduced motion":"standard motion"}.`}>
          <ChoiceSelect label="Motion" value={values.motion} onChange={motion=>setValues({...values,motion:motion==="reduced"?"reduced":"system"})}
            options={[{value:"system",label:"Follow system"},{value:"reduced",label:"Reduced motion"}]}/>
        </Row>
      </section>
      <div className="v7-setting-actions">
        {error&&<Status kind="error">{error}</Status>}{notice&&<Status>{notice}</Status>}
        {!notice&&!error&&<p>{dirty?"Unsaved changes":"No changes to save"}</p>}
        {dirty&&<Button onClick={()=>{setValues(saved);setNotice("");setError("");}}>Revert</Button>}
        <Button type="submit" variant="primary" disabled={!dirty}>Save preferences</Button>
      </div>
      <AlertDialog open={confirmation} onOpenChange={setConfirmation}>
        <AlertDialogContent><AlertDialogTitle>Switch local conversation history?</AlertDialogTitle>
          <AlertDialogDescription>New conversations will use the new workspace name. Your existing conversations remain under the old name.</AlertDialogDescription>
          <div className="actions"><AlertDialogCancel>Cancel</AlertDialogCancel><AlertDialogAction onClick={save}>Save new workspace name</AlertDialogAction></div>
        </AlertDialogContent>
      </AlertDialog>
    </form>
    <Separator/>
    <section aria-labelledby="settings-agent"><h2 id="settings-agent">Agent integration</h2>
      <Row title="Validate a proposal" help={validationCommand}><Button onClick={async()=>{try{await copyText(validationCommand);setCopyState("Command copied.");}catch{setCopyState("Could not copy the command.");}}}>Copy command</Button>
        <ActionLink href="/jobs">Open Graph updates</ActionLink></Row>
      <Row title="Agent Skill documentation"><ActionLink href={skillUrl} download="SKILL.md"><Download aria-hidden="true"/>Download Agent Skill</ActionLink>
        <ActionLink href={cliGuideUrl} download="cli-api.md"><Download aria-hidden="true"/>CLI reference</ActionLink>
        <ActionLink href={proposalSchemaUrl} download="graph-proposal.schema.json"><Download aria-hidden="true"/>Proposal schema</ActionLink></Row>{copyState&&<Status>{copyState}</Status>}
    </section>
  </div></Page>;
}
