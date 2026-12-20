import React, {type Ref} from 'react';

export function InvestigationPreview({title, context, packet, onClose, titleRef, packetRef}:{
  title:string; context:string; packet:string; onClose:()=>void;
  titleRef?:Ref<HTMLHeadingElement>; packetRef?:Ref<HTMLTextAreaElement>;
}) {
  const field = React.useRef<HTMLTextAreaElement>(null);
  return <aside className="investigation-preview" aria-label="Investigation preview">
    <header>
      <p className="eyebrow">Nothing sent</p>
      <h3 ref={titleRef} tabIndex={-1}>{title}</h3>
    </header>
    <p className="investigation-meta">{context}</p>
    <details>
      <summary>Review the handoff</summary>
      <textarea aria-label="Investigation Markdown" ref={node=>{
        field.current=node;
        if (typeof packetRef==='function') packetRef(node);
        else if (packetRef) packetRef.current=node;
      }} readOnly rows={8} value={packet}/>
      <p className="investigation-meta">Select the Markdown, then copy it to a destination you trust.</p>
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
