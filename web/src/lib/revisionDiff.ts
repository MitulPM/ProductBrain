import {diffLines,diffWordsWithSpace,type Change} from "diff";

type Line={number:number;text:string;kind:"same"|"removed"|"added";words?:Change[]};
export type RevisionRow={before?:Line;after?:Line};

export function revisionDiff(before:string,after:string): RevisionRow[]|undefined {
  if(before.length+after.length>160_000) return;
  const changes=diffLines(before,after,{timeout:200,maxEditLength:4000,ignoreNewlineAtEof:true});
  if(!changes)return;
  const rows:RevisionRow[]=[];
  const lines=(text:string)=>text.match(/[^\n]*\n|[^\n]+$/g)??[];
  let old=1,current=1;
  for(let i=0;i<changes.length;i++){
    const change=changes[i];
    if(change.removed&&changes[i+1]?.added){
      const left=lines(change.value),right=lines(changes[i+1].value);
      if(left.length===1&&right.length===1&&left[0].length+right[0].length<8000){
        const words=diffWordsWithSpace(left[0],right[0],{timeout:20,maxEditLength:150});
        const same=words?.filter(part=>!part.added&&!part.removed).reduce((n,part)=>n+part.value.trim().length,0)??0;
        if(words&&same>=Math.max(left[0].trim().length,right[0].trim().length)*.55){
          rows.push({before:{number:old++,text:left[0],kind:"removed",words:words.filter(x=>!x.added)},
            after:{number:current++,text:right[0],kind:"added",words:words.filter(x=>!x.removed)}});
          i++;
          continue;
        }
      }
    }
    for(const text of lines(change.value)){
      const kind=change.removed?"removed":change.added?"added":"same";
      rows.push({before:change.added?undefined:{number:old++,text,kind},
        after:change.removed?undefined:{number:current++,text,kind}});
    }
  }
  return rows;
}
