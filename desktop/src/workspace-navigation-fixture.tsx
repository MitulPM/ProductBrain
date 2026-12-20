import {MeasurementAcceptanceFixture} from './measurement-fixture';
import React, { useState } from 'react';
import { WorkspaceShell, type WorkspaceSurface } from './workspace-shell';

const products = [
  { id: 'firline-sandbox-a', pickerLabel: 'Firline · billing workspace' },
  { id: 'firline-sandbox-b', pickerLabel: 'Firline · access workspace' },
];
const cases = [
  { id: 'guest-comment', label: 'Guest leaves a comment' },
  { id: 'annual-renewal', label: 'An annual plan renews' },
];
const readProduct = async (id: string, _signal: AbortSignal) => {
  // Deliberately emulate a source that ignores cancellation.
  await new Promise(resolve => setTimeout(resolve, id === products[0].id ? 250 : 15));
  return { product: id, title: 'Firline', revision: id === products[0].id ? '4' : '9' };
};

function FixtureHome({ product, route, navigate }: WorkspaceSurface) {
  const [draft, setDraft] = useState('');
  return <section aria-label="Fixture Home">
    <p>No live review is connected to this fixture.</p>
    <label>Draft reply<textarea value={draft} onChange={event => setDraft(event.target.value)} /></label>
    <button type="button" onClick={() => navigate({ ...route, destination: 'product', kind: 'decision',
      object: 'guest-billing', revision: product.revision })}>Inspect fixture decision</button>
  </section>;
}

function FixtureProduct({ product, route, restored, remember, navigate }: WorkspaceSurface) {
  const [caseId, setCaseId] = useState(restored?.selectedCase ?? route.caseId ?? cases[0].id);
  const productName = product.product === products[0].id ? 'Billing workspace' : 'Access workspace';
  return <section aria-label="Fixture Product">
    <p>{productName} · fixture revision {product.revision}</p>
    <h2>When does a guest become a paid seat?</h2>
    <p>A guest comment and a role upgrade are different events. Compare each case before answering.</p>
    <label>Case<select value={caseId} onChange={event => {
      const selectedCase = event.target.value;
      setCaseId(selectedCase);
      remember({ selectedCase, revision: product.revision });
    }}>
      {cases.map(item => <option key={item.id} value={item.id}>{item.label}</option>)}
    </select></label>
    <h3>Product constraints</h3>
    <ul>
      <li>Comments alone do not add a paid seat.</li>
      <li>Explicit role upgrades are assessed against the current plan.</li>
      <li>Annual pricing changes apply at the next scheduled renewal, not today.</li>
    </ul>
    <button type="button" onClick={() => {
      remember({ selectedCase: caseId, revision: product.revision, evidenceAnchor: 'policy-2' });
      navigate({ product: product.product, destination: 'evidence', object: 'policy-2', caseId, revision: product.revision });
    }}>Read exact evidence</button>
  </section>;
}

function fixtureSurface(surface: WorkspaceSurface) {
  if (surface.route.destination === 'home') return <FixtureHome {...surface} />;
  if (surface.route.destination === 'product') return <FixtureProduct {...surface} />;
  return <section aria-label="Fixture Evidence">
    <h2>Guest access notes</h2>
    <p>Fictional evidence · {surface.route.object ?? 'source catalog'} · revision {surface.product.revision}</p>
    <blockquote>Guest comments don’t add paid seats. An explicit upgrade may change the bill.</blockquote>
    <MeasurementAcceptanceFixture />
  </section>;
}

export function WorkspaceNavigationFixture() {
  return <WorkspaceShell enabled fixture fallback={null} products={products}
    initialProduct={products[0].id} readProduct={readProduct} render={fixtureSurface}
    settings={<section><h2>Workspace settings</h2><p>Fixture only. No changes are saved.</p></section>} />;
}
