import React from 'react';
import { Bar, BarChart, LabelList, ResponsiveContainer, XAxis, YAxis } from 'recharts';
import type { ChartPoint } from './measurement-context';
import { formatFigure, type Measurement } from './measurement-comparison';

export function MeasurementChart({points,unit}:{points:readonly ChartPoint[];unit:Measurement['unit']}){
  const formatter=(value:unknown)=>typeof value==='number'?formatFigure(value,unit):'';
  return <div style={{minHeight:180,width:'100%'}}>
    <ResponsiveContainer width="100%" height={180}>
      <BarChart data={[...points]} accessibilityLayer={false} margin={{top:22,right:12,left:8,bottom:8}}>
        <XAxis dataKey="name"/><YAxis domain={unit==='percent'?[0,100]:[0,'auto']} tickFormatter={formatter}/>
        <Bar dataKey="value" fill="currentColor" isAnimationActive={false}>
          <LabelList dataKey="value" position="top" formatter={formatter}/>
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  </div>;
}
