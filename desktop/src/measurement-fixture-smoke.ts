const root=()=>document.querySelector<HTMLElement>('section[aria-label="Fixture measurement scenarios"]');
const status=()=>root()?.querySelector('[role="status"]')?.textContent??'';
const row=(index:number)=>Array.from(root()?.querySelectorAll('tbody tr')??[])[index];
async function ready(predicate:()=>boolean){
  for(let i=0;i<80;i++){
    if(predicate())return;
    await new Promise<void>(done=>window.setTimeout(done,30));
  }
  throw Error('The measurement fixture did not reach its expected state.');
}
export async function verifyMeasurementFixture(){
  const delta='+4 percentage points';
  await ready(()=>status().includes(delta));
  const panel=root();
  if(!panel?.textContent?.includes('Example measurement · fictional figures'))throw Error('Fixture is not labelled.');
  const picker=panel.querySelector<HTMLSelectElement>('select');
  const table=panel.querySelector<HTMLTableElement>('table');
  const region=table?.closest<HTMLElement>('[role="region"]');
  if(!picker||!table||region?.tabIndex!==0||!table.caption?.textContent?.includes('measurement context')||
    !table.querySelector('thead th[scope="col"]')||table.querySelectorAll('tbody th[scope="row"]').length!==2)
    throw Error('The table lacks keyboard access or table semantics.');
  if(row(0)?.querySelectorAll('td')[1]?.textContent!=='20%'||row(1)?.querySelectorAll('td')[1]?.textContent!=='24%'||
      !table.textContent?.includes('Reporting zone: UTC')||!table.textContent.includes('divided by eligible invitees'))
    throw Error('The table lost absolute figures or methodology.');
  await ready(()=>!!panel.querySelector('[aria-hidden="true"] svg.recharts-surface'));
  function set(value:string){
    Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype,'value')?.set?.call(picker,value);
    picker!.dispatchEvent(new Event('change',{bubbles:true}));
  }
  picker.focus();
  set('missing-denominator');
  await ready(()=>status().includes('A denominator is missing.'));
  let cells=row(1)?.querySelectorAll('td');
  if(status().includes(delta)||cells?.[1]?.textContent!=='Unavailable without denominator'||
      cells[2]?.textContent!=='24'||cells[3]?.textContent!=='Not recorded'||panel.querySelector('svg.recharts-surface'))
    throw Error('A missing denominator left a derived rate, delta or chart.');
  set('comparable');
  await ready(()=>status().includes(delta));
  set('different-cohort');
  await ready(()=>status().includes('The eligible populations differ'));
  cells=row(1)?.querySelectorAll('td');
  if(status().includes(delta)||cells?.[1]?.textContent!=='24%'||!cells[0]?.textContent?.includes('Enterprise customers')||
      panel.querySelector('svg.recharts-surface')||document.activeElement!==picker)
    throw Error('A cohort change left stale comparison or lost the selection.');
  region.focus();
  if(document.activeElement!==region)throw Error('Exact observations could not receive keyboard focus.');
}
