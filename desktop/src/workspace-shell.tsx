import React, { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import {
  accessibleSnapshot, allowedReturn, parseWorkspacePath, scopedPins, workspacePath,
  type ReturnFrame, type ScopedPin, type WorkspaceDestination, type WorkspaceRoute,
} from './workspace-navigation';
import { RecordMark } from './start-choices';
import { WorkspaceIcon } from './workspace-icons';
import './workspace-shell.css';

const destinations = [['home', 'Home'], ['product', 'Product'], ['evidence', 'Evidence']] as const;
type Product = { id: string; pickerLabel: string };
type ScrollPosition = {scroll:number; scrollMode?:'page'|'outlet'};
// Keep this breakpoint aligned with workspace-shell.css: narrow views use
// the document, never an independently scrolling workspace outlet.
const pageScroll = () => window.matchMedia('(max-width: 45rem)').matches;
function captureWorkspaceScroll(container:HTMLElement|null):ScrollPosition {
  return pageScroll() ? {scroll:window.scrollY,scrollMode:'page'}
    : {scroll:container?.scrollTop ?? 0,scrollMode:'outlet'};
}
function restoreWorkspaceScroll(container:HTMLElement|null, position:ScrollPosition, target?:HTMLElement|null) {
  if (pageScroll()) {
    if (position.scrollMode === 'page') window.scrollTo({top:position.scroll,behavior:'instant'});
    else target?.scrollIntoView({block:'nearest',behavior:'instant'});
  } else if (container) {
    if (position.scrollMode !== 'page') container.scrollTop=position.scroll;
    else target?.scrollIntoView({block:'nearest',behavior:'instant'});
  }
}
export type WorkspaceSnapshot = { product: string; title: string; revision?: string };
export type WorkspaceSurface = {
  product: WorkspaceSnapshot;
  route: WorkspaceRoute;
  visible: boolean;
  restored?: ReturnFrame;
  remember: (patch: Pick<ReturnFrame, 'selectedCase' | 'revision' | 'evidenceAnchor' | 'filter'>) => void;
  navigate: (next: WorkspaceRoute, opener?:HTMLElement|null) => boolean;
  goBack: () => void;
};
type Props = {
  enabled?: boolean;
  fallback: ReactNode;
  products: readonly Product[];
  initialProduct: string;
  readProduct: (id: string, signal: AbortSignal) => Promise<WorkspaceSnapshot>;
  render: (surface: WorkspaceSurface) => ReactNode;
  search?: ReactNode | ((navigate: WorkspaceSurface['navigate']) => ReactNode);
  quit?: () => void;
  notice?: ReactNode;
  settings?: ReactNode | ((openEvidence: () => void) => ReactNode);
  fixture?: boolean;
  initialPins?: readonly ScopedPin[];
};

export function WorkspaceShell(props: Props) {
  return props.enabled ? <EnabledWorkspaceShell {...props} /> : props.fallback;
}

function EnabledWorkspaceShell({ products, initialProduct, readProduct, render, search, quit, notice, settings, fixture, initialPins = [] }: Props) {
  const permitted = new Set(products.map(item => item.id));
  const readRoute = (): WorkspaceRoute => {
    const route = parseWorkspacePath(window.location.hash, initialProduct);
    if (route) return route;
    return { product: permitted.has(initialProduct) ? initialProduct : products[0]?.id ?? '', destination: 'home' } as const;
  };
  const [active, setActive] = useState(() => ({ route: readRoute(), epoch: 0 }));
  const [snapshot, setSnapshot] = useState<(WorkspaceSnapshot & { epoch: number }) | null>(null);
  const [errorEpoch, setErrorEpoch] = useState<number | null>(null);
  const [pins, setPins] = useState<ScopedPin[]>(() => [...initialPins]);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [visited, setVisited] = useState<Partial<Record<WorkspaceDestination, WorkspaceRoute>>>(
    { [active.route.destination]: active.route },
  );
  const [restored, setRestored] = useState<ReturnFrame>();
  const heading = useRef<HTMLHeadingElement>(null);
  const outlet = useRef<HTMLDivElement>(null);
  const toolbar = useRef<HTMLDivElement>(null);
  const history = useRef<Map<string, ReturnFrame[]>>(new Map());
  const memory = useRef<Map<string, Partial<ReturnFrame>>>(new Map());
  const focusOwners = useRef<Map<string, HTMLElement>>(new Map());
  const settingsButton = useRef<HTMLButtonElement>(null);
  const settingsHeading = useRef<HTMLHeadingElement>(null);
  const settingsScroll = useRef<ScrollPosition>({scroll:0});
  useLayoutEffect(() => { if (settingsOpen) settingsHeading.current?.focus(); }, [settingsOpen]);
  function closeSettings() {
    setSettingsOpen(false);
    requestAnimationFrame(() => {
      settingsButton.current?.focus({preventScroll:true});
      restoreWorkspaceScroll(outlet.current, settingsScroll.current, settingsButton.current);
    });
  }
  const mountedProduct = accessibleSnapshot(snapshot, { product: active.route.product, epoch: active.epoch }, permitted);
  const allowed = permitted.has(active.route.product);
  const currentPath = workspacePath(active.route);
  useEffect(() => {
    for (const id of history.current.keys()) if (!permitted.has(id)) history.current.delete(id);
    for (const path of memory.current.keys()) {
      const route = parseWorkspacePath(path);
      if (!route || !permitted.has(route.product)) {
        memory.current.delete(path);
        focusOwners.current.delete(path);
      }
    }
  });
  const mayLoad = allowed && !!active.route.product;

  useEffect(() => {
    if (!mayLoad) { setSnapshot(null); return; }
    const controller = new AbortController();
    const { product } = active.route;
    const { epoch } = active;
    setErrorEpoch(null);
    readProduct(product, controller.signal).then(result => {
      if (controller.signal.aborted) return;
      if (result.product !== product) { setErrorEpoch(epoch); return; }
      setSnapshot({ ...result, epoch });
    }).catch(() => { if (!controller.signal.aborted) setErrorEpoch(epoch); });
    return () => controller.abort();
  }, [active.route.product, active.epoch, mayLoad, readProduct]);

  function activate(route: WorkspaceRoute, frame?: ReturnFrame) {
    if (!permitted.has(route.product)) return;
    const changeProduct = route.product !== active.route.product;
    setRestored(frame);
    if (changeProduct) {
      setVisited({ [route.destination]: route });
    } else setVisited(old => ({ ...old, [route.destination]: route }));
    setSettingsOpen(false);
    setActive(old => ({ route, epoch: old.epoch + Number(route.product !== old.route.product) }));
  }

  function saveReturn(opener?:HTMLElement|null) {
    const searchOpener=opener instanceof HTMLElement&&opener.isConnected&&toolbar.current?.contains(opener)&&
      opener.getAttribute('aria-label')==='Search'?opener:null;
    const owner = searchOpener??document.activeElement;
    const path = currentPath;
    const frame = { route: active.route, selectedCase: active.route.caseId,
      evidenceAnchor: active.route.locator, revision: mountedProduct?.revision, filter: active.route.filter,
      ...memory.current.get(path), ...captureWorkspaceScroll(outlet.current),
      focusOwner: owner instanceof HTMLElement && (outlet.current?.contains(owner)||owner===searchOpener) ? path : undefined };
    if (frame.focusOwner && owner instanceof HTMLElement) focusOwners.current.set(frame.focusOwner, owner);
    history.current.set(active.route.product, [...(history.current.get(active.route.product) ?? []).slice(-49), frame]);
  }

  function navigate(next: WorkspaceRoute,opener?:HTMLElement|null) {
    if (!permitted.has(next.product) || workspacePath(next) === currentPath) return false;
    if (next.product === active.route.product) saveReturn(opener);
    window.history.pushState(null, '', '#' + workspacePath(next));
    activate(next);
    return true;
  }

  function back() {
    const frames = history.current.get(active.route.product) ?? [];
    const frame = allowedReturn(frames, active.route.product, permitted);
    if (!frame) return;
    frames.pop();
    window.history.replaceState(null, '', '#' + workspacePath(frame.route));
    activate(frame.route, frame);
  }

  useEffect(() => {
    function followLocation() {
      const route = parseWorkspacePath(window.location.hash, initialProduct);
      if (!route || workspacePath(route) === currentPath) return;
      if (!permitted.has(route.product)) {
        setVisited({});
        setRestored(undefined);
        setActive(old => ({ route, epoch: old.epoch + 1 }));
        return;
      }
      const frames = history.current.get(route.product) ?? [];
      const frame = allowedReturn(frames, route.product, permitted);
      if (frame && workspacePath(frame.route) === workspacePath(route)) {
        frames.pop();
        activate(route, frame);
      } else activate(route);
    }
    window.addEventListener('popstate', followLocation);
    window.addEventListener('hashchange', followLocation);
    return () => {
      window.removeEventListener('popstate', followLocation);
      window.removeEventListener('hashchange', followLocation);
    };
  });

  useLayoutEffect(() => {
    const container = outlet.current;
    if (!container || !mountedProduct) return;
    if (restored) {
      const owner = restored.focusOwner ? focusOwners.current.get(restored.focusOwner) : undefined;
      if (owner?.isConnected && (container.contains(owner)||toolbar.current?.contains(owner)) && !owner.closest('[hidden]')) owner.focus({ preventScroll: true });
      if (!owner || document.activeElement !== owner) heading.current?.focus({ preventScroll: true });
      restoreWorkspaceScroll(container, restored, document.activeElement instanceof HTMLElement ? document.activeElement : heading.current);
    } else {
      heading.current?.focus({ preventScroll: true });
      if (pageScroll()) window.scrollTo({top:0,behavior:'instant'});
      else container.scrollTop = 0;
    }
  }, [currentPath, mountedProduct, restored]);

  const destination = active.route.destination;
  const pin = scopedPins(pins, active.route.product);
  const isPinned = pin.some(item => workspacePath(item.route) === currentPath);
  const showPicker = !allowed || products.length > 1;
  const title = destinations.find(([key]) => key === destination)?.[1] ?? 'Home';
  const currentTitle=destination==='home'&&active.route.filter==='draft'?'Draft':title;
  const titleText = showPicker && mountedProduct ? mountedProduct.title + ' / ' + currentTitle : currentTitle;
  const canReturn = allowedReturn(history.current.get(active.route.product) ?? [], active.route.product, permitted);
  return <div className="pb-workspace">
    <aside className="pb-workspace__rail" aria-label="Workspace controls">
      <div className="pb-workspace__brand"><RecordMark /> <span>ProductBrain</span></div>
      {fixture && <p className="pb-workspace__fixture">Navigation fixture · no live workspace data</p>}
      {showPicker && <label className="pb-workspace__product">Product<select aria-label="Product" value={active.route.product}
        onChange={event => navigate({ product: event.target.value, destination: 'home' })}>
        {!allowed && <option value={active.route.product}>Unavailable</option>}
        {products.map(item => <option key={item.id} value={item.id}>{item.pickerLabel}</option>)}
      </select></label>}
      <nav aria-label="Workspace destinations">
        {destinations.map(([key, label]) => <button type="button" className="pb-workspace__nav-item" key={key}
          aria-current={destination === key ? 'page' : undefined} disabled={!allowed} onClick={() => {
            if (destination === key && !active.route.object && !active.route.filter && settingsOpen) closeSettings();
            else navigate({ product: active.route.product, destination: key });
          }}><WorkspaceIcon name={key} size={16}/><span>{label}</span></button>)}
      </nav>
      {pin.length > 0 && mountedProduct && <nav className="pb-workspace__pinned" aria-label="Pinned places">
        <span className="pb-workspace__rail-label">Pinned</span>
        {pin.map(item => <button className="pb-workspace__nav-item" key={workspacePath(item.route)} type="button"
          onClick={() => navigate(item.route)}>{item.label}</button>)}
      </nav>}
      {(settings !== undefined || quit) && <div className="pb-workspace__utilities" aria-label="Workspace utilities">
        {settings !== undefined && <button className="pb-workspace__nav-item" type="button" ref={settingsButton} aria-expanded={settingsOpen}
          aria-controls={settingsOpen ? 'pb-workspace-settings' : undefined} onClick={() => {
            if (settingsOpen) closeSettings();
            else { settingsScroll.current=captureWorkspaceScroll(outlet.current); setSettingsOpen(true); }
          }}><WorkspaceIcon name="settings" size={16}/><span>Settings</span></button>}
        {quit && <button className="pb-workspace__nav-item" type="button" onClick={quit}><WorkspaceIcon name="quit" size={16}/><span>Quit</span></button>}
      </div>}
    </aside>
    <div className="pb-workspace__stage">
      <header className="pb-workspace__heading">
        {canReturn && <button type="button" className="pb-workspace__toolbar-action" onClick={back}>Back</button>}
        <h1 ref={heading} tabIndex={-1}>{titleText}</h1>
        <div className="pb-workspace__toolbar" ref={toolbar}>
          {mountedProduct && <button type="button" className="pb-workspace__toolbar-action" aria-pressed={isPinned} onClick={() => setPins(old => isPinned
            ? old.filter(item => workspacePath(item.route) !== currentPath)
            : [...old, { route: active.route, label: [currentTitle, active.route.object ? 'saved view' : undefined].filter(Boolean).join(' · ') }])}>{isPinned ? 'Unpin this view' : 'Pin this view'}</button>}
          {typeof search==='function' ? search(navigate) : search}
        </div>
      </header>
      <div className="pb-workspace__outlet" ref={outlet}>
      {notice}
      {settingsOpen && <section id="pb-workspace-settings" aria-label="Settings" onKeyDown={event => {
        if (event.key === 'Escape') { event.stopPropagation(); closeSettings(); }
      }}>
        <h2 ref={settingsHeading} tabIndex={-1}>Workspace settings</h2>
        <button className="quiet" type="button" onClick={closeSettings}>Close settings</button>
        {typeof settings === 'function' ? settings(() => {
          if (destination === 'evidence') closeSettings();
          else {
            restoreWorkspaceScroll(outlet.current,settingsScroll.current,settingsButton.current);
            navigate({product:active.route.product,destination:'evidence'});
          }
        }) : settings}
      </section>}
      <div hidden={settingsOpen}>{!allowed ? <p role="status">Product unavailable.</p> : !mountedProduct ? <>
        <p role="status">{errorEpoch === active.epoch ? 'Couldn’t open this product.' : 'Opening product…'}</p>
        {errorEpoch === active.epoch && <button type="button" onClick={() => setActive(old => ({
          ...old, epoch: old.epoch + 1,
        }))}>Try again</button>}
      </> : <div key={mountedProduct.product}>
        {Object.values(visited).map(route => {
          const key = route.destination;
          const path = workspacePath(route);
          const activeFrame = key === destination ? restored : undefined;
          return <div key={key} hidden={key !== destination} aria-label={destinations.find(([name]) => name === key)?.[1]}>
            {render({ product: mountedProduct, route, visible:key===destination&&!settingsOpen, restored: activeFrame, navigate, goBack: () => {
                if (allowedReturn(history.current.get(active.route.product) ?? [], active.route.product, permitted)) back();
                else navigate({ product: active.route.product, destination: 'home' });
              },
              remember: patch => { memory.current.set(path, patch); } })}
          </div>;
        })}
      </div>}</div>
      </div>
    </div>
  </div>;
}
