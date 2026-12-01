import { useLocation } from "react-router-dom";
import type { ButtonHTMLAttributes, ComponentProps, ReactNode, Ref } from "react";
import { Button as RegistryButton } from "./ui/button";
import { AlertDialog, AlertDialogTrigger, AlertDialogContent, AlertDialogTitle, AlertDialogDescription, AlertDialogCancel, AlertDialogAction } from "./ui/alert-dialog";
import { Popover, PopoverTrigger, PopoverContent } from "./ui/popover";
import { Sheet, SheetContent, SheetTitle } from "./ui/sheet";
import { Select, SelectTrigger, SelectValue, SelectContent, SelectItem } from "./ui/select";
import { WorkspaceLink } from "./WorkspaceLink";
import { Label } from "./ui/label";
import { Alert } from "./ui/alert";
import { citationHref, type CitationRef } from "../lib/api";

export function Page({title,description,children,actions}: {title: string; description?: string; children: ReactNode; actions?: ReactNode}) {
  return <div className="page"><header className="page-heading"><div><h1>{title}</h1>{description && <p>{description}</p>}</div>{actions}</header>{children}</div>;
}
export function Panel({title,children,className = ""}: {title?: string; children: ReactNode; className?: string}) {
  return <section className={`panel ${className}`}>{title && <h2>{title}</h2>}{children}</section>;
}
export function Status({children,kind="notice"}: {children: ReactNode; kind?: "notice" | "error" | "loading"}) {
  return kind==="error" ? <Alert variant="destructive" className="status status-error">{children}</Alert> : <p className={`status status-${kind}`} role="status">{children}</p>;
}
export function Field({label,children}: {label: string; children: ReactNode}) {
  return <Label className="field"><span>{label}</span>{children}</Label>;
}
export function Button({variant="secondary", type="button", className="", ...props}: ButtonHTMLAttributes<HTMLButtonElement> & {variant?: "primary" | "secondary" | "ghost" | "danger"; ref?: Ref<HTMLButtonElement>}) {
  return <RegistryButton type={type} variant={variant==="primary" ? "default" : variant==="danger" ? "destructive" : variant} className={`button button-${variant} ${className}`} {...props}/>;
}
export function ActionLink({variant="ghost",className="",...props}:ComponentProps<typeof WorkspaceLink> & {
  variant?:"primary"|"secondary"|"ghost";
}) {
  return <RegistryButton asChild size="sm" variant={variant==="primary" ? "default" : variant}
    className={`action-link action-link-${variant} ${className}`}>
    <WorkspaceLink {...props}/>
  </RegistryButton>;
}
export function Citation({refData,children,state}: {refData: CitationRef; children?: ReactNode; state?:unknown}) {
  const location=useLocation();
  return <WorkspaceLink className="citation" href={citationHref(refData)} state={state ?? {returnTo:location.pathname+location.search}}>{children || refData.title || refData.source_id || "Inspect evidence"}</WorkspaceLink>;
}
export function Confirm({trigger,title,description,onConfirm}: {trigger: ReactNode; title: string; description: string; onConfirm: () => void}) {
  return <AlertDialog><AlertDialogTrigger asChild>{trigger}</AlertDialogTrigger>
    <AlertDialogContent><AlertDialogTitle>{title}</AlertDialogTitle><AlertDialogDescription>{description}</AlertDialogDescription>
      <div className="actions"><AlertDialogCancel>Cancel</AlertDialogCancel><AlertDialogAction onClick={onConfirm}>Apply reviewed items</AlertDialogAction></div>
    </AlertDialogContent>
  </AlertDialog>;
}

export function FilterPopover({label, trigger, children, open, onOpenChange}: {label: string; trigger: ReactNode; children: ReactNode; open?: boolean; onOpenChange?: (open: boolean) => void}) {
  return <Popover open={open} onOpenChange={onOpenChange}>
    <PopoverTrigger asChild>{trigger}</PopoverTrigger>
    <PopoverContent aria-label={label} className="workbench-popover" align="start" sideOffset={8}>
      <h2>{label}</h2>{children}
    </PopoverContent>
  </Popover>;
}

export function FilterActions({onCancel,onReset}: {onCancel:()=>void;onReset:()=>void}) {
  return <div className="actions">
    <Button type="submit" variant="primary">Apply filters</Button>
    <Button onClick={onCancel}>Cancel</Button>
    <Button onClick={onReset}>Reset filters</Button>
  </div>;
}

export function InspectorSheet({title, children, onClose, returnFocus, initialFocus}: {title: string; children: ReactNode; onClose: () => void; returnFocus?: ()=>HTMLElement|null; initialFocus?:()=>HTMLElement|null}) {
  return <Sheet open onOpenChange={open => {if(!open) onClose();}}>
    <SheetContent side="right" aria-describedby={undefined} className="v7-sheet"
      onOpenAutoFocus={event=>{
        const target=initialFocus?.();
        if(target?.isConnected){event.preventDefault();target.focus();}
      }}
      onCloseAutoFocus={event=>{
        const target=returnFocus?.();
        if(target?.isConnected){event.preventDefault();target.focus();}
      }}>
      <SheetTitle>{title}</SheetTitle><div className="v7-sheet-body">{children}</div>
    </SheetContent>
  </Sheet>;
}

export function ChoiceSelect({label,value,onChange,options,disabled,showLabel=false}:{
 label:string; value:string; onChange:(value:string)=>void; showLabel?:boolean; options:{value:string;label:string;disabled?:boolean}[]; disabled?:boolean
}) {
  const control=<Select value={value || "__all"} onValueChange={next=>onChange(next==="__all" ? "" : next)} disabled={disabled}>
    <SelectTrigger aria-label={label} className="v7-control"><SelectValue/></SelectTrigger>
    <SelectContent>{options.map(option=><SelectItem disabled={option.disabled} key={option.value} value={option.value || "__all"}>{option.label}</SelectItem>)}</SelectContent>
  </Select>;
  return showLabel ? <div className="field"><span>{label}</span>{control}</div> : control;
}
