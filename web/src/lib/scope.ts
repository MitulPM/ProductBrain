import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";

export const effective = (value?: string | null) => value || 'Unknown'
export const recorded = (value?: string) => value ? new Date(value).toLocaleString() : 'Unknown'

export function useUrlValues<T extends Record<string, string>>(defaults: T) {
  const [params,setParams] = useSearchParams();
  const keys = Object.keys(defaults) as (keyof T & string)[];
  const values = Object.fromEntries(keys.map(key=>[key,params.get(key) || defaults[key]])) as T;
  function update(next: Partial<T>) {
    const merged = {...values,...next};
    const query = new URLSearchParams(params);
    for (const key of keys) {
      if (merged[key] === defaults[key]) query.delete(key);
      else query.set(key,merged[key]);
    }
    setParams(query,{replace:true,preventScrollReset:true});
  }
  return [values,update] as const;
}


export function useMediaQuery(query: string) {
  const [matches, setMatches] = useState(() => matchMedia(query).matches);
  useEffect(() => {
    const media = matchMedia(query);
    const update = () => setMatches(media.matches);
    update();
    media.addEventListener("change",update);
    return () => media.removeEventListener("change",update);
  },[query]);
  return matches;
}


export type GraphChatContext = {graphPath:string; expanded:boolean};

export function graphChatContext(state:unknown):GraphChatContext|null {
  if (!state || typeof state!=="object" || !("graphPath" in state) || typeof state.graphPath!=="string" ||
    !/^\/graph(?:\?|$)/.test(state.graphPath)) return null;
  return {graphPath:state.graphPath,expanded:"expanded" in state && state.expanded===true};
}
