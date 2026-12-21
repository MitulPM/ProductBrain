import React, {type Ref} from 'react';

export function InvestigationPreview({title, context, packet, onClose, titleRef, packetRef, task}:{
  title:string; context:string; packet:string; onClose:()=>void;
  task?:string; titleRef?:Ref<HTMLHeadingElement>; packetRef?:Ref<HTMLTextAreaElement>;
}) {
  const field = React.useRef<HTMLTextAreaElement>(null);
  return <aside className="investigation-preview" aria-label="Investigation preview" onKeyDown={event=>{
    if(event.key==='Escape'&&!event.defaultPrevented){event.preventDefault();event.stopPropagation();onClose();}
  }}>
    <header>
      <p className="eyebrow">Nothing sent</p>
      <h3 ref={titleRef} tabIndex={-1}>{title}</h3>
    </header>
    <p className="investigation-meta">{context}</p>
    {task&&<dl className="investigation-meta">
      <div><dt>Question</dt><dd>{task}</dd></div>
      <div><dt>Included</dt><dd>Saved case only. No linked evidence.</dd></div>
      <div><dt>Destination</dt><dd>Local preview. No agent is connected for this handoff.</dd></div>
      <div><dt>Cost</dt><dd>No model call. No agent launched or billed.</dd></div>
    </dl>}
    <details>
      <summary>Review the handoff</summary>
      <textarea aria-label="Investigation Markdown" ref={node=>{
        field.current=node;
        if (typeof packetRef==='function') packetRef(node);
        else if (packetRef) packetRef.current=node;
      }} readOnly rows={8} value={packet}/>
      <p className="investigation-meta">{task?'If you copy this to an agent, its provider may receive the text.':'Select the Markdown, then copy it to a destination you trust.'}</p>
    </details>
    <footer>
      <button type="button" onClick={() => {
        const target=field.current;
        const details=target?.closest('details');
        if (details) details.open=true;
        target?.focus(); target?.select();
      }}>Select Markdown</button>
      <button type="button" className="quiet" onClick={onClose}>Close preview</button>
    </footer>
  </aside>;
}
