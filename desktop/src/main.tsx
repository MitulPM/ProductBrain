import React, { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { invoke } from '@tauri-apps/api/core';
import './start.css';
import { NativeWorkspaceShell } from './native-workspace-shell';
import { WorkspaceNavigationFixture } from './workspace-navigation-fixture';
import { verifyFixtureNavigation } from './workspace-navigation-smoke';
import { installInvestigationSmoke } from './investigation-smoke';
import { MaterialReviewFixture } from './material-review';
import { RecordMark, StartChoices, type StartProfile } from './start-choices';

type Launch =
  | { state: 'ready'; app_version: string; engine_version: string; protocol_version: number }
  | { state: 'unavailable'; app_version: string; reason: string };
type Workspace = { phase: 'owned' | 'joined' | 'unavailable'; message: string };

function FirstLaunch() {
  const [launch, setLaunch] = useState<Launch | null>(null);
  useEffect(installInvestigationSmoke, []);
  const [materialFixture, setMaterialFixture] = useState(false);
  const [navigationFixture, setNavigationFixture] = useState(false);
  useEffect(() => {
    let active = true;
    const open = async () => {
      if (location.hash === '#draft-workspace-nav-smoke') {
        const allowed = await invoke<boolean>('workspace_nav_probe').catch(() => false);
        if (active && allowed) setNavigationFixture(true);
        return;
      }
      if (location.hash !== '#draft-material-review-smoke') return;
      const reply = await invoke<{ state: string }>('material_review_probe', {
        value: { action: 'preview' },
      }).catch(() => null);
      if (active && reply?.state === 'review') setMaterialFixture(true);
    };
    const check = () => void open();
    window.addEventListener('hashchange', check);
    check();
    return () => { active = false; window.removeEventListener('hashchange', check); };
  }, []);

  const [profile, setProfile] = useState<StartProfile>('blank');
  const [opened, setOpened] = useState(false);
  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [opening, setOpening] = useState(false);

  async function continueToProfile() {
    if (opening) return;
    if (profile === 'example') {
      setOpened(true);
      return;
    }
    setOpening(true);
    setWorkspace(null);
    try {
      const reply = await invoke<Workspace>('open_workspace');
      setWorkspace(reply);
      setOpened(reply.phase !== 'unavailable');
    } catch {
      setWorkspace({ phase: 'unavailable', message: 'The local workspace couldn’t open. Try again or quit.' });
    } finally {
      setOpening(false);
    }
  }

  useEffect(() => {
    let active = true;
    invoke<Launch>('inspect_launch').then(
      reply => { if (active) setLaunch(reply); },
      () => { if (active) setLaunch({ state: 'unavailable', app_version: 'Unknown', reason: 'The native connection is unavailable. Open the installed ProductBrain app.' }); },
    );
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (!launch) return;
    // Let the webview paint the native result before the test-only smoke exit.
    const first = requestAnimationFrame(() => {
      second = requestAnimationFrame(() => {
        void invoke('first_launch_rendered').catch(() => {});
      });
    });
    let second = 0;
    return () => { cancelAnimationFrame(first); cancelAnimationFrame(second); };
  }, [launch]);

  useEffect(() => {
    if (navigationFixture) void verifyFixtureNavigation();
  }, [navigationFixture]);

  if (navigationFixture) return <main className="welcome-shell welcome-shell--workspace"><WorkspaceNavigationFixture /></main>;
  if (materialFixture) return <main><MaterialReviewFixture /></main>;
  return (
    <main className={opened && profile === 'blank' ? "welcome-shell welcome-shell--workspace" : "welcome-shell"}>
      <header className="welcome-wordmark"><RecordMark /> ProductBrain</header>
      <section className="welcome-body" aria-labelledby="title">
        {!opened ? <StartChoices value={profile} onChange={setProfile}
          disabled={launch?.state !== 'ready' || opening} />
          : <h1 id="title">{profile === 'example' ? 'See a decision in context.' : 'Decision workspace'}</h1>}
        {launch?.state === 'unavailable'
          ? <p role="alert">{launch.reason}</p>
          : !opened && <p className="welcome-status" role="status">{launch ? 'Nothing has been imported.' : 'Opening ProductBrain…'}</p>}
        {opened && (profile === 'example'
          ? <aside aria-label="Fictional example"><h2>Guest comments</h2><p>Guests can comment. Existing editors keep their access. A comment must not add a paid seat.</p><small>Fictional example. Nothing is saved.</small></aside>
          : <NativeWorkspaceShell enabled={!new URLSearchParams(location.search).has("classic")} />)}
        {workspace?.phase === 'unavailable' && <p role="alert">{workspace.message}</p>}
        <footer className="welcome-footer">
          {opened
            ? (profile === 'example' ? <button onClick={() => { setProfile('blank'); setOpened(false); setWorkspace(null); }}>Back</button> : null)
            : <button disabled={launch?.state !== 'ready' || opening} onClick={() => void continueToProfile()}>{opening ? 'Opening…' : 'Continue'}</button>}
          <button className="quiet" onClick={() => { void invoke('quit').catch(() => {}); }}>Quit</button>
        </footer>
        {launch?.state === 'ready' && <small>App {launch.app_version} · Engine {launch.engine_version} · Protocol {launch.protocol_version}</small>}
      </section>
    </main>
  );
}

createRoot(document.getElementById('root')!).render(<FirstLaunch />);
