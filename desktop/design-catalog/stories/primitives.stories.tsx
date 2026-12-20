import React from 'react';
import type { Meta, StoryObj } from '@storybook/react-vite';
import { RecordMark } from '../../src/start-choices';
import '../../src/start.css';

function PrimitiveInventory({ dark = false }: {dark?:boolean}) {
  const reading = 'The change applies only at the next scheduled renewal. Earlier invitations are not included.';
  return <div data-paper-theme={dark?'dark':'light'} style={{background:'var(--paper)',color:'var(--ink)',minHeight:'100vh'}}>
    <main>
      <header className="welcome-wordmark"><RecordMark /> ProductBrain</header>
      <section aria-labelledby="inventory-title">
        <h1 id="inventory-title">Reading and review</h1>
        <p>Existing paid editors keep their access. The proposed guest outcome is still open.</p>
        <div className="evidence-reader">
          <label>Evidence reference<input defaultValue="Renewal condition" /></label>
          <label>Expected outcome<textarea defaultValue={reading} rows={3} /></label>
          <p role="status"><span className="pb-state pb-state--caution">Needs evidence</span> The billing effect is not verified.</p>
          <p><span className="pb-state pb-state--confirmed">Unchanged</span> Existing editor permissions.</p>
        </div>
        <aside className="passage" aria-label="Exact wording"><pre><code>{reading}</code></pre></aside>
        <footer><button>Review the change</button><button className="quiet">Leave open</button><button disabled>Confirm</button></footer>
      </section>
    </main>
  </div>;
}

const meta = { title:'Paper and Iris / Primitives', component:PrimitiveInventory, parameters:{ layout:'fullscreen' } } satisfies Meta;
export default meta;
type Story = StoryObj<typeof meta>;
export const Reading: Story = {};
export const ReadingDark: Story = { args:{dark:true} };
