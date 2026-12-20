import React, {useState} from 'react';

export function EvidenceCitationDetails({reference,label="Exact citation"}:{reference:string;label?:string}) {
  const [copy,setCopy]=useState('');
  async function copyReference() {
    try {
      await navigator.clipboard.writeText(reference);
      setCopy('Reference copied.');
    } catch {
      setCopy('Couldn’t copy automatically. Select and copy the reference above.');
    }
  }
  return <details className="evidence-citation-details" onToggle={event=>{if(!event.currentTarget.open)setCopy('');}}>
    <summary>{label}</summary>
    <p><code>{reference}</code></p>
    <button type="button" className="quiet" onClick={()=>void copyReference()}>Copy reference</button>
    <span role="status">{copy}</span>
  </details>;
}
