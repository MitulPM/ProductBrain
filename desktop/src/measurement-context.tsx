import React,{useId} from 'react';
import {compareMeasurements,formatDelta,formatFigure,type Measurement,type Observed} from './measurement-comparison';
export type ChartPoint={name:string;value:number};
type Props={question:string;before:Measurement;after:Measurement;showDelta?:boolean;fixture?:boolean;
  onOpenSource?:(exactRef:string)=>void;sourceButtonId?:(exactRef:string)=>string;renderChart?:(points:readonly ChartPoint[],unit:Measurement['unit'])=>React.ReactNode};
export function MeasurementContext({question,before,after,showDelta=true,fixture=false,onOpenSource,sourceButtonId,renderChart}:Props){
  const title=useId(),{prior,current,delta,reason}=compareMeasurements(before,after,showDelta);
  const pairs:readonly (readonly [Measurement,Observed])[]=[[before,prior],[after,current]];
  const chart=delta!==null&&prior.figure!==null&&current.figure!==null
    ?[{name:before.label,value:prior.figure},{name:after.label,value:current.figure}]:null;
  return <section aria-labelledby={title} className="measurement-context">
    {fixture&&<p>Example measurement · fictional figures</p>}
    <h2 id={title}>{question}</h2>
    <p role="status">{delta===null?`Comparison unavailable. ${reason??''}`:`Observed change: ${formatDelta(delta,after.unit)}.`}</p>
    <p>These observations do not establish cause or change accepted product behavior.</p>
    {chart&&renderChart&&<div aria-hidden="true">{renderChart(chart,after.unit)}</div>}
    <div role="region" aria-label="Exact measurement observations" tabIndex={0} style={{overflow:'auto',maxInlineSize:'100%'}}>
      <table><caption>Observations and measurement context</caption>
      <thead><tr><th scope="col">Observation</th><th scope="col">Population and window</th><th scope="col">Value</th>
        <th scope="col">Numerator</th><th scope="col">Denominator</th><th scope="col">Definition and unit</th></tr></thead>
      <tbody>{pairs.map(([record,value],index)=><tr key={index}><th scope="row">{record.label}</th>
        <td>{record.cohort||'Not recorded'}<br/>{record.window.start||'Start unknown'} to {record.window.end||'End unknown'}
          <br/>Reporting zone: {record.window.zone||'Not recorded'} · {record.window.cadence||'Cadence not recorded'}</td>
        <td>{value.figure!==null?formatFigure(value.figure,record.unit):value.state==='suppressed'?'Suppressed':value.state==='denominator'?'Unavailable without denominator':'Unknown'}</td>
        <td>{value.numerator??(value.state==='suppressed'?'Suppressed':'Not recorded')}</td>
        <td>{value.denominator??(value.state==='suppressed'?'Suppressed':'Not recorded')}</td>
        <td>{record.metric||'Metric not recorded'}<br/> {record.definition||'Not recorded'} · {record.unit==='percent'?'Percent':'Count'}
          {record.limitation&&<p>{record.limitation}</p>}
          {record.source&&onOpenSource&&<button id={sourceButtonId?.(record.source)} type="button" aria-label={`Open exact source for ${record.label}`} onClick={()=>onOpenSource(record.source!)}>Open exact source</button>}</td>
      </tr>)}</tbody></table>
    </div>
  </section>;
}
