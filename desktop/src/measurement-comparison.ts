export type Window = Readonly<{start:string;end:string;zone:string;cadence:string}>;
export type Measurement = Readonly<{
  label:string;metric:string;definitionRevision:string;definition:string;unit:'percent'|'count';
  cohort:string;populationRevision:string;window:Window;numerator:number|null;denominator:number|null;
  suppressed:boolean;source?:string;limitation?:string;
}>;
export type Observed = Readonly<{figure:number|null;numerator:number|null;denominator:number|null;state:'observed'|'suppressed'|'denominator'|'unknown'}>;
const whole=(value:number|null):value is number=>value!==null&&Number.isSafeInteger(value)&&value>=0;
const stamp=(value:string)=>{const ms=Date.parse(value);return Number.isFinite(ms)&&new Date(ms).toISOString()===value?ms:NaN;};
function bounds(window:Window){const start=stamp(window.start),end=stamp(window.end);return end>start&&window.zone.trim()&&window.cadence.trim()?{start,end}:null;}

export function observe(m:Measurement):Observed {
  if(m.suppressed)return {figure:null,numerator:null,denominator:null,state:'suppressed'};
  const numerator=whole(m.numerator)?m.numerator:null;
  const denominator=whole(m.denominator)&&m.denominator>0?m.denominator:null;
  if(m.unit==='percent'&&denominator===null)return {figure:null,numerator,denominator,state:'denominator'};
  if(numerator===null||(m.unit==='percent'&&denominator!==null&&numerator>denominator))
    return {figure:null,numerator,denominator,state:'unknown'};
  return {figure:m.unit==='percent'?numerator/(denominator as number)*100:numerator,numerator,denominator,state:'observed'};
}

export function compareMeasurements(before:Measurement,after:Measurement,enabled=true){
  const prior=observe(before),current=observe(after),a=bounds(before.window),b=bounds(after.window);
  const reason=!enabled?'Comparison is turned off.':prior.state==='suppressed'||current.state==='suppressed'?'A sample was suppressed.'
    :prior.denominator===null||current.denominator===null?'A denominator is missing.'
    :before.metric!==after.metric||!before.metric.trim()||before.definitionRevision!==after.definitionRevision||!before.definitionRevision||!before.definition.trim()||before.definition!==after.definition?'Metric definitions differ or are not recorded.'
    :before.unit!==after.unit?'The units differ.'
    :before.cohort!==after.cohort||!before.cohort.trim()||before.populationRevision!==after.populationRevision||!before.populationRevision?'The eligible populations differ or are not recorded.'
    :!a||!b||before.window.zone!==after.window.zone||before.window.cadence!==after.window.cadence||a.end-a.start!==b.end-b.start||a.end>b.start?'The observation windows are not comparable.'
    :prior.figure===null||current.figure===null?'An observation is unavailable.':null;
  return {prior,current,reason,delta:reason===null&&prior.figure!==null&&current.figure!==null?current.figure-prior.figure:null};
}

const number=new Intl.NumberFormat('en',{maximumFractionDigits:2});
const magnitude=(value:number)=>value>0&&value<0.005?'<0.01':number.format(value);
export const formatFigure=(value:number,unit:Measurement['unit'])=>magnitude(value)+(unit==='percent'?'%':'');
export function formatDelta(delta:number,unit:Measurement['unit']){
  return (delta===0?'0':(delta>0?'+':'−')+magnitude(Math.abs(delta)))+(unit==='percent'?' percentage points':' count');
}
