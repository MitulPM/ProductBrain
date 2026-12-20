/** A temporary return frame. It is local presentation state, not saved draft data. */
type ScrollPoint = {element: HTMLElement; x: number; y: number};
export type InteractionReturn = {
  opener: HTMLElement;
  preferredField?: HTMLElement;
  ancestors: ScrollPoint[];
  viewport: {x: number; y: number};
};

export function captureInteractionReturn(opener: HTMLElement, preferredField?: HTMLElement): InteractionReturn {
  const ancestors: ScrollPoint[] = [];
  for (let element=opener.parentElement; element && element!==document.body; element=element.parentElement) {
    const style=getComputedStyle(element);
    if ([style.overflowX,style.overflowY].some(value=>value==='auto' || value==='scroll' || value==='overlay')) {
      ancestors.push({element,x:element.scrollLeft,y:element.scrollTop});
    }
  }
  return {opener,preferredField,ancestors,viewport:{x:window.scrollX,y:window.scrollY}};
}

export function restoreInteractionReturn(frame: InteractionReturn, fallback?: HTMLElement|null) {
  // Restore before paint. Opening a shorter reader can clamp the previous scroll position.
  for (const {element,x,y} of frame.ancestors) {
    if (element.isConnected) element.scrollTo({left:x,top:y,behavior:'instant'});
  }
  window.scrollTo({left:frame.viewport.x,top:frame.viewport.y,behavior:'instant'});
  for (const candidate of [frame.preferredField,frame.opener,fallback]) {
    if (!candidate?.isConnected || candidate.closest('[hidden], [inert]')) continue;
    candidate.focus({preventScroll:true});
    if (document.activeElement!==candidate) continue;
    const bounds=candidate.getBoundingClientRect();
    const nearest=frame.ancestors.find(point=>point.element.isConnected&&point.element.contains(candidate));
    const content=nearest?.element.getBoundingClientRect();
    if (bounds.top<Math.max(0,content?.top??0) || bounds.bottom>Math.min(window.innerHeight,content?.bottom??window.innerHeight)) {
      candidate.scrollIntoView({block:'nearest',inline:'nearest',behavior:'instant'});
    }
    return;
  }
}
