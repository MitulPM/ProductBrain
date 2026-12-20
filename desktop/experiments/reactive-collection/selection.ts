/** Disposable collection trial state; neither derived rows nor draft text is authoritative. */
export type Row = Readonly<{id:string; product:string; label:string; alias:string; cohort:string}>;
export type Scope = Readonly<{product:string; grant:string}>;
export type Ticket = Readonly<Scope & {epoch:number}>;
type Frame = {selected:string|null; text:string|null; query:string; cohort:string; sort:'asc'|'desc'};

const frame = ():Frame => ({selected:null,text:null,query:'',cohort:'all',sort:'asc'});
const scopeKey = (scope:Scope) => JSON.stringify([scope.product,scope.grant]);

export class CollectionTrial {
  private epoch=0;
  private active:Ticket|null=null;
  private rows:readonly Row[]=[];
  private resolved=false;
  private frames = new Map<string,Frame>();
  private notes = new Map<string,Map<string,string>>();

  begin(scope:Scope):Ticket {
    const old=this.active;
    this.active={...scope,epoch:++this.epoch};
    if (!old || scopeKey(old)!==scopeKey(scope)) {
      this.rows=[];
      this.resolved=false; // Clear old rows, drafts and focus before the next response.
    }
    return {...this.active};
  }

  accept(ticket:Ticket, rows:readonly Row[]):boolean {
    if (!this.active || ticket.epoch!==this.active.epoch || scopeKey(ticket)!==scopeKey(this.active) ||
        rows.length>10000 || rows.some(row=>row.product!==ticket.product) ||
        new Set(rows.map(row=>row.id)).size!==rows.length) return false;
    this.rows=rows;
    this.resolved=true;
    return true;
  }

  revoke(scope:Scope) {
    this.frames.delete(scopeKey(scope));
    this.notes.delete(scopeKey(scope));
    if (this.active && scopeKey(scope)===scopeKey(this.active)) {
      this.active=null;
      this.epoch++;
      this.rows=[];
      this.resolved=false;
    }
  }

  view() {
    const saved=this.active && this.resolved ? this.frames.get(scopeKey(this.active)) : null;
    return { rows:this.rows, ...frame(), ...saved, loading:!this.resolved };
  }

  set(patch:Partial<Frame>) {
    if (!this.active || !this.resolved) return;
    const name=scopeKey(this.active);
    const current=this.frames.get(name) ?? frame();
    const next={...current,...patch};
    const notes=this.notes.get(name) ?? new Map<string,string>();
    if (typeof patch.text==='string' && next.selected) notes.set(next.selected,patch.text);
    else if (patch.selected!==undefined && next.selected) next.text=notes.get(next.selected) ?? null;
    this.notes.set(name,notes);
    this.frames.set(name,next);
  }
}

export function fixture(product:string):readonly Row[] {
  return Array.from({length:10000},(_,index)=>({
    id:`${product}-${String(index).padStart(5,'0')}`,product,
    label:`Product case ${String(index).padStart(5,'0')}`,
    alias:index%5===0?'Common guest alias':`Alias ${index%173}`,
    cohort:index%2===0?'annual':'monthly',
  }));
}
