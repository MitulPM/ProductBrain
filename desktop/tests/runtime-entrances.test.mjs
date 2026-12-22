import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { exactEvidenceRequest, parseWorkspacePath } from '../src/workspace-navigation.ts';

const source = path => readFileSync(new URL(path, import.meta.url), 'utf8');

test('the desktop package has one app entry and both layouts use the same editor', () => {
  const tauri = JSON.parse(source('../src-tauri/tauri.conf.json'));
  assert.equal(tauri.build.frontendDist, '../dist');
  assert.deepEqual(tauri.app.windows.map(row => row.label), ['main']);
  assert.match(source('../index.html'), /type="module" src="\/src\/main\.tsx"/);
  const main = source('../src/main.tsx');
  assert.match(main, /if \(opened\) return <main className="productbrain-app" aria-label="ProductBrain">\s*<NativeWorkspaceShell enabled=\{!new URLSearchParams\(location.search\).has\("classic"\)\} quit=\{quit\} \/>\s*<\/main>/);
  const shell = source('../src/native-workspace-shell.tsx');
  assert.match(shell, /import \{ DraftEditor \} from '\.\/draft'/);
  assert.match(shell, /if \(shouldUseCompatibilityWorkspace\(window.location.hash, enabled\)\) return <div className="welcome-shell">\s*<DraftEditor \/>\{quit&&<button[^>]+onClick=\{quit\}>Quit<\/button>\}\s*<\/div>/);
  assert.match(shell, /if \(surface.route.destination === 'home'\) return <LocalHome surface=\{surface\} \/>/);
  assert.match(shell, /<AttentionHome visible=\{surface.visible&&!inDraft\}/);
  assert.match(shell, /<DraftEditor evidenceLibrary visible=\{surface.visible&&inDraft\} enableAdoptionCandidate \/>/);
});

test('the exact classic and native probe fallback is retained, not mapped to a second editor', () => {
  const shell = source('../src/native-workspace-shell.tsx');
  const legacy = shell.match(/const legacySmoke = new Set\(\[([\s\S]*?)\]\);/)?.[1] ?? '';
  const hashes = [...legacy.matchAll(/'(#[a-z-]+)'/g)].map(match => match[1]);
  assert.deepEqual(hashes, ['#draft-focus-smoke', '#draft-investigation-smoke', '#draft-material-review-smoke', '#product-overview-smoke']);
  assert.match(shell, /return !enabled \|\| legacySmoke\.has\(hash\)/);
  for (const hash of hashes) assert.equal(parseWorkspacePath(hash, 'product'), null);
  assert.equal(new URLSearchParams('?classic=false').has('classic'), true, 'presence is the compatibility contract');
  assert.equal(new URLSearchParams('?notclassic').has('classic'), false);
});

test('legacy reader keeps the pinned revision and rejects unsupported native or in-app links', () => {
  const rev = '0'.repeat(32);
  const legacy = parseWorkspacePath('#/p/product/reader/' + rev + '?locator=L1-L2', 'product');
  assert.deepEqual(exactEvidenceRequest(legacy), { reference: rev + '#text', source: undefined, start: 1, end: 2 });
  assert.equal(exactEvidenceRequest(parseWorkspacePath('/p/product/reader/latest')), null);
  for (const hash of ['productbrain://product/reader/' + rev, '/setup', '#/lab/edit']) {
    assert.equal(parseWorkspacePath(hash, 'product'), null);
  }
});
