import { BrowserRouter, useLocation, useNavigationType } from "react-router-dom";
import { lazy, Suspense, useEffect, useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createRoot } from "react-dom/client";
import "@fontsource-variable/geist/wght.css";
import "@fontsource-variable/newsreader/wght.css";
import "./tokens.css";
import { Button, Field, FilterPopover, InspectorSheet, Page, Panel, Status } from "./components/ui";
import { Skeleton } from "./components/ui/skeleton";
import { AppShell, destinations } from "./app/AppShell";

const views = [
  lazy(() => import("./features/Chat")), lazy(() => import("./features/Graph")),
  lazy(() => import("./features/Timeline")), lazy(() => import("./features/Sources")),
  lazy(() => import("./features/Jobs")), lazy(() => import("./features/Evaluation")),
  lazy(() => import("./features/Settings")),
];
function Showcase() {
  const [inspecting,setInspecting] = useState(false);
  return <Page title="Workbench components" description="Local preview of shared interface elements.">
    <Panel title="Controls and status">
      <div className="actions"><Button variant="primary">Primary action</Button><Button>Secondary action</Button><Button disabled>Unavailable</Button></div>
      <Status>Evidence is available.</Status><Status kind="loading">Loading records…</Status><Status kind="error">A request failed.</Status>
    </Panel>
    <Panel title="Scope and inspection"><div className="actions">
      <FilterPopover label="Time scope" trigger={<Button>Open filters</Button>}><Field label="Effective as of"><input type="date"/></Field></FilterPopover>
      <Button onClick={() => setInspecting(true)}>Open inspector</Button>
    </div>{inspecting && <InspectorSheet title="Evidence inspector" onClose={() => setInspecting(false)}><blockquote>Source excerpts retain their original wording.</blockquote></InspectorSheet>}</Panel>
  </Page>;
}
function App() {
  const route = useLocation();
  const navigationType = useNavigationType();
  const index = Math.max(0, destinations.findIndex(({path}) => route.pathname === path || route.pathname.startsWith(path + "/")));
  const current = destinations[index];
  const View = views[index];
  const Chat = views[0];
  const showcase = import.meta.env.DEV && route.pathname === "/components";
  const showChat = index === 0 && !showcase;
  const [visitedChat,setVisitedChat] = useState(showChat);
  useEffect(() => {
    if(showChat) setVisitedChat(true);
    document.title = `${showcase ? "Components" : current.label} · ProductBrain`;
    if(navigationType !== "POP") window.scrollTo(0,0);
  },[showChat,showcase,current.label,route.pathname,navigationType]);
  return <AppShell path={showcase ? "/components" : current.path}>
    <Suspense fallback={<div className="page"><Status kind="loading">Loading workspace…</Status><Skeleton className="mt-4 h-10 w-1/2"/></div>}>
      {(visitedChat || showChat) && <div className="v7-chat-host" hidden={!showChat}><Chat/></div>}
      {showcase ? <Showcase/> : !showChat ? <View/> : null}
    </Suspense>
  </AppShell>;
}
const root = document.getElementById("workspace-navigation");
const queryClient = new QueryClient({defaultOptions:{queries:{retry:false,refetchOnWindowFocus:false,staleTime:20_000},mutations:{retry:false}}});
if (root) createRoot(root).render(<QueryClientProvider client={queryClient}><BrowserRouter useTransitions={false}><App/></BrowserRouter></QueryClientProvider>);
