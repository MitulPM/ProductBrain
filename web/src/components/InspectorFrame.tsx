import type { ReactNode } from "react";
import { ResizableHandle, ResizablePanel, ResizablePanelGroup } from "./ui/resizable";
import { InspectorSheet } from "./ui";

export function InspectorFrame({main, detail, title, onClose, returnFocus, initialFocus, mode="docked", detailFirst=false}:{
 main:ReactNode; detail?:ReactNode; title:string; onClose:()=>void;
 returnFocus?:()=>HTMLElement|null; initialFocus?:()=>HTMLElement|null; mode?:"docked"|"sheet"|"expanded"; detailFirst?:boolean;
}) {
  if (!detail) return <>{main}</>;
  if (mode==="sheet") return <>{main}<InspectorSheet title={title} onClose={onClose} returnFocus={returnFocus} initialFocus={initialFocus}>{detail}</InspectorSheet></>;
  if (mode==="expanded") return <>{detail}</>;
  const primary=<ResizablePanel id="workspace" defaultSize={detailFirst ? "74%":"69%"} minSize="50%">{main}</ResizablePanel>;
  const secondary=<ResizablePanel id="inspector" defaultSize={detailFirst ? "26%":"31%"} minSize={detailFirst ? "18%":"25%"} maxSize="50%">{detail}</ResizablePanel>;
  return <ResizablePanelGroup orientation="horizontal" className="v7-resizable">
    {detailFirst ? secondary : primary}<ResizableHandle aria-label="Resize detail panel"/>{detailFirst ? primary : secondary}
  </ResizablePanelGroup>;
}
