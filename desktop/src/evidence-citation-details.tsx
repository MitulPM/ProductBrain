import React, {useId,useState} from 'react';

export function EvidenceCitationDetails({reference,label="Exact citation"}:{reference:string;label?:string}) {
  const [copy,setCopy]=useState('');
  const [expanded,setExpanded]=useState(false);
  const detailsId=useId();
  async function copyReference() {
    try {
      await navigator.clipboard.writeText(reference);
      setCopy('Reference copied.');
    } catch {
      setCopy('Couldn’t copy automatically. Select and copy the reference above.');
    }
  }
  return <div className="evidence-citation-details">
    <button type="button" className="quiet evidence-citation-details__toggle" aria-expanded={expanded} aria-controls={detailsId}
      onClick={()=>{setExpanded(!expanded);if(expanded)setCopy('');}}>{label}</button>
    <div id={detailsId} className="evidence-citation-details__content" hidden={!expanded}>
      <p><code>{reference}</code></p>
      <button type="button" className="quiet" onClick={()=>void copyReference()}>Copy reference</button>
      <span role="status">{copy}</span>
    </div>
  </div>;
}
