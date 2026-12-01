import { useLocation, useNavigate } from "react-router-dom";
import { WorkspaceLink } from "../components/WorkspaceLink";
import {Component, useEffect, useRef, useState, type ReactNode} from "react";
import {Dialog,DialogContent,DialogTitle,DialogDescription,DialogClose} from "../components/ui/dialog";
import {Sheet,SheetTrigger,SheetContent,SheetTitle,SheetDescription,SheetClose} from "../components/ui/sheet";
import {AlertDialog,AlertDialogContent,AlertDialogTitle,AlertDialogDescription,AlertDialogCancel,AlertDialogAction} from "../components/ui/alert-dialog";
import {DropdownMenu,DropdownMenuTrigger,DropdownMenuContent,DropdownMenuItem} from "../components/ui/dropdown-menu";
import {Tooltip,TooltipProvider,TooltipTrigger,TooltipContent} from "../components/ui/tooltip";
import {Collapsible,CollapsibleTrigger,CollapsibleContent} from "../components/ui/collapsible";
import {Command,CommandInput,CommandList,CommandGroup,CommandItem,CommandEmpty} from "../components/ui/command";
import {BookOpen, Braces, ChartNoAxesColumn, ChevronDown, GitFork, History, Menu, MessagesSquare, MoreHorizontal, PanelLeft, Plus, Search, Settings, Workflow, X} from "lucide-react";
import {Button, Status} from "../components/ui";
import {browseState,lastConversation} from "../lib/conversations";
import {getPreferences} from "../lib/preferences";

export const destinations = [
  {path:"/chat", label:"Chat", icon:MessagesSquare},
  {path:"/graph", label:"Graph explorer", icon:GitFork},
  {path:"/timeline", label:"Timeline", icon:History},
  {path:"/sources", label:"Sources", icon:BookOpen},
  {path:"/jobs", label:"Graph updates", icon:Workflow},
  {path:"/evaluation", label:"Evaluation", icon:ChartNoAxesColumn},
  {path:"/settings", label:"Settings", icon:Settings},
];

type Recent = {id: string; title: string; entries?: {askedAt: string}[]};
const sessionHref = (id: string) => "/chat?session=" + encodeURIComponent(id);
const selectedId = () => new URLSearchParams(location.search).get("session") ?? lastConversation(browseState<Recent>().storageKey);
const railPreference = "productbrain.sidebar.v6";

export class RouteErrorBoundary extends Component<{children: ReactNode}, {failed: boolean}> {
  state = {failed:false};
  static getDerivedStateFromError() {return {failed:true};}
  render() {
    return this.state.failed ? <div className="page"><h1>Unable to open this view</h1>
      <Status kind="error">The workspace view could not load.</Status><Button onClick={() => location.reload()}>Reload view</Button></div> : this.props.children;
  }
}

export function AppShell({path, children}: {path: string; children: ReactNode}) {
  const route = useLocation();
  const navigate = useNavigate();
  const workspace = getPreferences();
  const [rail, setRail] = useState(() => {
    try {const saved=localStorage.getItem(railPreference); if (saved !== null) return saved === "rail";}
    catch { /* use responsive default */ }
    return matchMedia("(max-width: 1024px)").matches;
  });
  const [drawer, setDrawer] = useState(false);
  const [search, setSearch] = useState(false);
  const [recentOpen, setRecentOpen] = useState(() => {try {return localStorage.getItem("productbrain.recent.v7") !== "closed";} catch {return true;}});
  const [recent, setRecent] = useState(() => browseState<Recent>().sessions);
  const [selected, setSelected] = useState(selectedId);
  useEffect(() => {setSelected(selectedId());}, [route.search, route.pathname]);
  const [editing, setEditing] = useState<Recent>();
  const [removing, setRemoving] = useState<Recent>();
  const [name, setName] = useState("");
  const [failure, setFailure] = useState("");
  const returnToDrawer = useRef(false);
  const previousFocus = useRef<HTMLElement|null>(null);
  const sidebarToggle = useRef<HTMLButtonElement>(null);
  const ordered = [...recent].sort((a,b) => (b.entries?.at(-1)?.askedAt || "").localeCompare(a.entries?.at(-1)?.askedAt || ""));
  const active = path === "/chat" ? recent.find(row => row.id === (selected ?? recent[0]?.id)) : undefined;

  useEffect(() => {
    document.documentElement.classList.toggle("reduce-motion", workspace.motion === "reduced");
    const refresh = () => {setRecent(browseState<Recent>().sessions);setSelected(selectedId());};
    const mobile = matchMedia("(max-width: 767px)");
    const tablet = matchMedia("(max-width: 1024px)");
    const resize = () => {
      if (!mobile.matches) setDrawer(false);
      try {if (localStorage.getItem(railPreference) !== null) return;} catch { /* use responsive default */ }
      setRail(tablet.matches);
    };
    window.addEventListener("productbrain:conversations", refresh);
    window.addEventListener("storage", refresh);
    mobile.addEventListener("change",resize);
    tablet.addEventListener("change",resize);
    return () => {
      window.removeEventListener("productbrain:conversations",refresh);
      window.removeEventListener("storage",refresh);
      mobile.removeEventListener("change",resize);
      tablet.removeEventListener("change",resize);
    };
  },[workspace.motion]);

  function showSearch() {
    previousFocus.current = document.activeElement as HTMLElement;
    returnToDrawer.current = drawer;
    setDrawer(false);
    setSearch(true);
  }

  function searchDestination(href: string) {
    returnToDrawer.current = false;
    setSearch(false);
    navigate(href);
  }

  useEffect(() => {
    const key = (event: KeyboardEvent) => {
      if (event.repeat || event.isComposing || !(event.metaKey || event.ctrlKey) || event.key.toLowerCase() !== "k") return;
      event.preventDefault();
      if (search) setSearch(false);
      else showSearch();
    };
    window.addEventListener("keydown",key);
    return () => window.removeEventListener("keydown",key);
  });

  function toggleRail() {
    const next = !rail;
    setRail(next);
    try {localStorage.setItem(railPreference,next ? "rail" : "expanded");} catch { /* transient preference */ }
  }

  function modify(id: string, label?: string) {
    const stored = browseState<Recent>();
    const next = label === undefined ? stored.sessions.filter(row => row.id !== id) : stored.sessions.map(row => row.id === id ? {...row,title:label} : row);
    try {localStorage.setItem(stored.storageKey,JSON.stringify(next));}
    catch {setFailure("Conversation changes could not be saved in this browser.");return;}
    setFailure("");
    if (label === undefined && active?.id === id) navigate(sessionHref("new"),{replace:true});
    window.dispatchEvent(new Event("productbrain:history-edit"));
    window.dispatchEvent(new Event("productbrain:conversations"));
  }

  function navigation(compact: boolean) {
    const item = (label: string, content: ReactNode) => compact ?
      <Tooltip><TooltipTrigger asChild>{content}</TooltipTrigger><TooltipContent className="workbench-tooltip" side="right" sideOffset={8}>{label}</TooltipContent></Tooltip> : content;
    return <nav aria-label="Workbench" className="workbench-navigation">
      <WorkspaceLink className="workbench-brand" href="/chat" aria-label="ProductBrain"><Braces aria-hidden="true" size={23}/>{!compact && <span>ProductBrain</span>}</WorkspaceLink>
      <div className="workbench-nav-actions">
        {item("New chat",<WorkspaceLink href={sessionHref("new")} onClick={()=>setDrawer(false)} className="workbench-new" aria-label="New chat"><Plus aria-hidden="true" size={18}/>{!compact && "New chat"}</WorkspaceLink>)}
        {item("Search chats",<button className="workbench-nav-link" data-search-launcher aria-label="Search chats" onClick={showSearch}><Search aria-hidden="true" size={17}/><span className={compact ? "sr-only":""}>Search chats</span>{!compact && <kbd>Ctrl K</kbd>}</button>)}
      </div>
      {!compact && <span className="workbench-nav-heading">Workspace</span>}
      <div className="workbench-nav-pages">
        {destinations.slice(0,-1).map(({path:href, label, icon:Icon}) => <div key={href}>
          {item(label,<WorkspaceLink className="workbench-nav-link" href={href==="/chat" && selected && selected!=="new" ? sessionHref(selected) : href} onClick={()=>setDrawer(false)} aria-label={label} aria-current={path === href ? "page" : undefined}><Icon aria-hidden="true" size={17}/>{!compact && label}</WorkspaceLink>)}
        </div>)}
      </div>
      {!compact && <Collapsible className="workbench-recent" open={recentOpen}>
        <CollapsibleTrigger className="workbench-nav-heading workbench-recent-toggle" aria-expanded={recentOpen} onClick={() => {setRecentOpen(!recentOpen);try {localStorage.setItem("productbrain.recent.v7", recentOpen ? "closed":"open");} catch { /* transient preference */ }}}>Recent chats <ChevronDown size={14} aria-hidden="true"/></CollapsibleTrigger>
        <CollapsibleContent>{ordered.length ? <ul>{ordered.map(row => <li key={row.id}>
          <WorkspaceLink className="workbench-recent-link" href={sessionHref(row.id)} onClick={()=>setDrawer(false)} aria-current={active?.id === row.id ? "page" : undefined} title={row.title}>{row.title}</WorkspaceLink>
          <DropdownMenu><DropdownMenuTrigger asChild><button className="workbench-thread-menu" aria-label={`Actions for ${row.title}`}><MoreHorizontal size={17} aria-hidden="true"/></button></DropdownMenuTrigger>
            <DropdownMenuContent className="workbench-popover" align="end" sideOffset={4}>
              <DropdownMenuItem onSelect={() => {setName(row.title);setEditing(row);}}>Rename</DropdownMenuItem>
              <DropdownMenuItem onSelect={() => setRemoving(row)}>Delete</DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </li>)}</ul> : <p>No conversations yet.</p>}</CollapsibleContent>
      </Collapsible>}
      <div className="workbench-nav-footer">{item("Settings",<WorkspaceLink className="workbench-nav-link" href="/settings" onClick={()=>setDrawer(false)} aria-label="Settings" aria-current={path === "/settings" ? "page" : undefined}><Settings size={17} aria-hidden="true"/>{!compact && "Settings"}</WorkspaceLink>)}</div>
    </nav>;
  }

  return <TooltipProvider delayDuration={200}>
    <WorkspaceLink className="skip" href="#main-content">Skip to content</WorkspaceLink>
    <div className={`workbench-shell ${rail ? "workbench-rail" : ""} ${path === "/chat" ? "workbench-chat" : ""}`}>
      <aside className="workbench-sidebar">{!drawer && navigation(rail)}</aside>
      <div className="workbench-body bg-workbench font-interface">
        <header className="workbench-header" aria-label="Workspace controls">
          <button ref={sidebarToggle} className="button button-ghost workbench-collapse" title={rail ? "Expand sidebar" : "Collapse sidebar"} aria-label={rail ? "Expand sidebar" : "Collapse sidebar"} onClick={toggleRail}><PanelLeft size={19} aria-hidden="true"/></button>
          <Sheet open={drawer} onOpenChange={setDrawer}>
            <SheetTrigger asChild><Button className="workbench-menu" variant="ghost" aria-label="Open navigation"><Menu size={20} aria-hidden="true"/></Button></SheetTrigger>
            <SheetContent side="left" showCloseButton={false} className="workbench-sheet dialog" onCloseAutoFocus={event=>{if(returnToDrawer.current) event.preventDefault();}} onOpenAutoFocus={event=>{
              const target=document.querySelector<HTMLElement>(".workbench-sheet [data-search-launcher]");
              if(returnToDrawer.current && target){event.preventDefault();returnToDrawer.current=false;target.focus();}
            }}>
              <SheetTitle className="sr-only">Workspace navigation</SheetTitle><SheetDescription className="sr-only">Choose a destination or conversation.</SheetDescription>
              <SheetClose asChild><Button className="workbench-close" variant="ghost" aria-label="Close navigation"><X size={18} aria-hidden="true"/></Button></SheetClose>
              {drawer && navigation(false)}
            </SheetContent>
          </Sheet>
          {active && <div className="workbench-location"><span>Chat</span><span aria-hidden="true">/</span>
            <strong title={active.title}>{active.title}</strong></div>}
        </header>
        {failure && <Status kind="error">{failure}</Status>}
        <main id="main-content" tabIndex={-1}><RouteErrorBoundary>{children}</RouteErrorBoundary></main>
      </div>
    </div>
    <Dialog open={search} onOpenChange={setSearch}>
      <DialogContent className="dialog workbench-command" showCloseButton={false} onCloseAutoFocus={e => {e.preventDefault();
        if(returnToDrawer.current && matchMedia("(max-width: 767px)").matches){requestAnimationFrame(()=>setDrawer(true));return;}
        returnToDrawer.current=false;
        const target=previousFocus.current;
        if(target?.isConnected) target.focus();
        else document.querySelector<HTMLElement>(".workbench-menu")?.focus();}}>
        <DialogTitle>Search chats and pages</DialogTitle><DialogDescription className="sr-only">Search by conversation title or page name.</DialogDescription>
        <Command><CommandInput aria-label="Search chats and pages" placeholder="Type a chat title or page…"/><CommandList>
          <CommandEmpty>No matching chats or pages.</CommandEmpty>
          <CommandGroup heading="Chats">{ordered.map(row => <CommandItem key={row.id} value={row.id} keywords={[row.title]} onSelect={() => searchDestination(sessionHref(row.id))}>{row.title}</CommandItem>)}</CommandGroup>
          <CommandGroup heading="Pages">{destinations.map(({path:href,label}) => <CommandItem key={href} value={label} onSelect={() => searchDestination(href)}>{label}</CommandItem>)}</CommandGroup>
        </CommandList></Command>
      </DialogContent>
    </Dialog>
    <Dialog open={!!editing} onOpenChange={open => {if(!open) setEditing(undefined);}}>
      <DialogContent className="dialog">
        <DialogTitle>Rename conversation</DialogTitle><DialogDescription>Change the title stored in this browser.</DialogDescription>
        <form onSubmit={event => {event.preventDefault();if(editing && name.trim()) {modify(editing.id,name.trim());setEditing(undefined);}}}>
          <label className="field">Conversation name<input required maxLength={80} value={name} onChange={event => setName(event.target.value)}/></label>
          <div className="actions"><DialogClose asChild><Button>Cancel</Button></DialogClose><Button variant="primary" type="submit">Save name</Button></div>
        </form>
      </DialogContent>
    </Dialog>
    <AlertDialog open={!!removing} onOpenChange={open => {if(!open) setRemoving(undefined);}}>
      <AlertDialogContent className="dialog">
        <AlertDialogTitle>Delete this conversation?</AlertDialogTitle><AlertDialogDescription>This removes the saved conversation from this browser.</AlertDialogDescription>
        <div className="actions"><AlertDialogCancel>Cancel</AlertDialogCancel><AlertDialogAction variant="destructive" onClick={() => removing && modify(removing.id)}>Delete conversation</AlertDialogAction></div>
      </AlertDialogContent>
    </AlertDialog>
  </TooltipProvider>;
}
