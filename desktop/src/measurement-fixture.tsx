import React,{useState} from 'react';
import {MeasurementContext} from './measurement-context';
import {MeasurementChart} from './measurement-chart';
import type {Measurement} from './measurement-comparison';

const earlier:Measurement={
  label:'Earlier observation',metric:'guest-comment-rate',definitionRevision:'fixture-v1',
  definition:'Invited guests who posted at least one comment, divided by eligible invitees.',unit:'percent',
  cohort:'Pilot customers',populationRevision:'pilot-fixture-v1',
  window:{start:'2026-12-01T00:00:00.000Z',end:'2026-12-08T00:00:00.000Z',zone:'UTC',cadence:'7 days'},
  numerator:20,denominator:100,suppressed:false,
};
const later:Measurement={...earlier,label:'Later observation',numerator:24,
  window:{...earlier.window,start:earlier.window.end,end:'2026-12-15T00:00:00.000Z'},
};
type Variant='comparable'|'missing-denominator'|'different-cohort';
export function MeasurementAcceptanceFixture(){
  const [variant,setVariant]=useState<Variant>('comparable');
  const after:Measurement=variant==='missing-denominator'?{...later,denominator:null}
    :variant==='different-cohort'?{...later,cohort:'Enterprise customers',populationRevision:'enterprise-fixture-v1'}:later;
  return <section aria-label="Fixture measurement scenarios">
    <label>Measurement scenario <select value={variant} onChange={event=>setVariant(event.target.value as Variant)}>
      <option value="comparable">Comparable weeks</option>
      <option value="missing-denominator">Missing denominator</option>
      <option value="different-cohort">Different customer cohort</option>
    </select></label>
    <MeasurementContext fixture question="Did more invited guests comment?" before={earlier} after={after}
      renderChart={(points,unit)=><MeasurementChart points={points} unit={unit}/>}/>
  </section>;
}
