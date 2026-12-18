import React, { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { invoke } from '@tauri-apps/api/core';
import './start.css';

type Launch =
  | { state: 'ready'; app_version: string; engine_version: string; protocol_version: number }
  | { state: 'unavailable'; app_version: string; reason: string };
type Profile = 'blank' | 'example';

function FirstLaunch() {
  const [launch, setLaunch] = useState<Launch | null>(null);
  const [profile, setProfile] = useState<Profile>('blank');
  const [opened, setOpened] = useState(false);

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

  return (
    <main>
      <header><span aria-hidden="true" className="mark">P</span> ProductBrain</header>
      <section aria-labelledby="title">
        <p className="eyebrow">First launch</p>
        <h1 id="title">Pick a starting point.</h1>
        {launch?.state === 'unavailable'
          ? <p role="alert">{launch.reason}</p>
          : <p role="status">{launch ? 'The bundled engine is ready. Nothing has been imported.' : 'Checking the bundled engine…'}</p>}
        {!opened && <fieldset disabled={launch?.state !== 'ready'}>
          <legend>Profile</legend>
          <label><input type="radio" name="profile" checked={profile === 'blank'} onChange={() => setProfile('blank')} /> Blank workspace</label>
          <label><input type="radio" name="profile" checked={profile === 'example'} onChange={() => setProfile('example')} /> Read-only example</label>
        </fieldset>}
        {opened && (profile === 'example'
          ? <aside aria-label="Fictional example"><h2>Guest comments</h2><p>Guests can comment. Existing editors keep their access. A comment must not add a paid seat.</p><small>Fictional example. Nothing is saved.</small></aside>
          : <aside aria-label="Blank workspace"><h2>No decisions yet</h2><p>This preview doesn’t create or save a workspace.</p></aside>)}
        <footer>
          {opened
            ? <button onClick={() => { setProfile('blank'); setOpened(false); }}>Back</button>
            : <button disabled={launch?.state !== 'ready'} onClick={() => setOpened(true)}>Continue</button>}
          <button className="quiet" onClick={() => { void invoke('quit').catch(() => {}); }}>Quit</button>
        </footer>
        {launch?.state === 'ready' && <small>App {launch.app_version} · Engine {launch.engine_version} · Protocol {launch.protocol_version}</small>}
      </section>
    </main>
  );
}

createRoot(document.getElementById('root')!).render(<FirstLaunch />);
