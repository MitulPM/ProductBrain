type Check={id:string;status:string;expected:boolean|number;unit:string;observations:unknown[]};
type Run={run:string;receipt:string;artifact_digest:string;environment:string;checks:Check[]};
function unambiguous<T extends Run>(expected:T,runs:T[]):boolean {
  const matching=runs.filter(row=>row.run===expected.run||row.receipt===expected.receipt);
  return matching.length===1&&matching[0].run===expected.run&&matching[0].receipt===expected.receipt;
}
export function comparisonChoices<T extends Run>(original:T,runs:T[],assertion:string):T[]{
  const failed=original.checks.find(row=>row.id===assertion&&row.status==='mismatch');
  if(!failed||!failed.observations.length||!unambiguous(original,runs))return [];
  return runs.filter(row=>row.run!==original.run&&row.receipt!==original.receipt&&
    unambiguous(row,runs)&&
    row.artifact_digest!==original.artifact_digest&&row.environment===original.environment&&
    row.checks.some(check=>check.id===assertion&&check.status==='pass'&&check.unit===failed.unit&&
      check.expected===failed.expected&&check.observations.length>0));
}
export function recheckComparison<T extends Run>(original:T,selected:T,assertion:string,runs:T[]):T|undefined {
  return comparisonChoices(original,runs,assertion).some(row=>JSON.stringify(row)===JSON.stringify(selected))&&
    runs.some(row=>JSON.stringify(row)===JSON.stringify(original))?selected:undefined;
}
