import React, { useLayoutEffect, useState } from 'react';
import type { Meta, StoryObj } from '@storybook/react-vite';
import { RecordMark, StartChoices, type StartProfile } from '../../src/start-choices';
import '../../src/start.css';

function LaunchStudy({ theme = 'light', width, enlarged = false, layout = 'ledger', long = false, disabled = false }: {
  theme?: 'light' | 'dark'; width?: number; enlarged?: boolean; layout?: 'ledger' | 'tiles'; long?: boolean; disabled?: boolean;
}) {
  const [value, setValue] = useState<StartProfile>('blank');
  useLayoutEffect(() => {
    if (!enlarged) return;
    const html = document.documentElement;
    const old = html.style.fontSize;
    html.style.fontSize = '200%';
    return () => { html.style.fontSize = old; };
  }, [enlarged]);
  const labels = long ? {
    title: 'Eine neue Produktentscheidung vorbereiten.',
    legend: 'Ausgangspunkt für Ihre nächste Entscheidung auswählen',
    blank: 'Einen leeren Entscheidungsarbeitsbereich öffnen',
    blankDetail: 'Es werden keine Beispieldaten oder Dateien Ihres Arbeitsbereichs automatisch importiert.',
    example: 'Ein schreibgeschütztes Beispiel ansehen',
    exampleDetail: 'Prüfen Sie, was sich für frühere Einladungen ändert und welche Bearbeitungsrechte bestehen bleiben.',
  } : undefined;
  return <div data-paper-theme={theme} style={{width:width ? `${width}px` : undefined, maxWidth:'100%', minHeight:'100vh',
    background:'var(--paper)', color:'var(--ink)'}}>
    <main className="welcome-shell">
      <header className="welcome-wordmark"><RecordMark /> ProductBrain</header>
      <section className="welcome-body" aria-labelledby="title">
        <StartChoices value={value} onChange={setValue} layout={layout} labels={labels} disabled={disabled} />
        <footer><button disabled={disabled}>Continue</button><button className="quiet">Quit</button></footer>
      </section>
    </main>
  </div>;
}

const meta = { title:'Paper and Iris / First launch', component:LaunchStudy, parameters:{ layout:'fullscreen' } } satisfies Meta;
export default meta;
type Story = StoryObj<typeof meta>;
export const Ledger: Story = {};
export const TilesAlternative: Story = { args:{ layout:'tiles' } };
export const Dark: Story = { args:{ theme:'dark' } };
export const NarrowTranslation: Story = { args:{ width:320, long:true } };
export const LoadingDisabled: Story = { args:{ disabled:true } };
// This story doubles the isolated preview's root text size.
export const LargerText: Story = { args:{ width:320, enlarged:true, long:true } };
