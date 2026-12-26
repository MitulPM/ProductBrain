import React, { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { invoke } from '@tauri-apps/api/core';
import './start.css';
import { NativeWorkspaceShell } from './native-workspace-shell';
import { CommandSearchFixture } from './command-search-fixture';
import { verifyFixtureNavigation } from './workspace-navigation-smoke';
import { installInvestigationSmoke } from './investigation-smoke';
import { MaterialReviewFixture } from './material-review';
import { RecordMark } from './start-choices';
import { OnboardingFlow } from './onboarding-flow';
import {WorkspaceProfileChoice} from './workspace-profile-choice';
import {defaultProfile,type WorkspaceProfile} from './workspace-profile-model';
import type { RelationshipFixturePacket } from './relationships-native-fixture';
const RelationshipNativeFixture = React.lazy(() => import('./relationships-native-fixture')
  .then(module => ({default:module.RelationshipNativeFixture})));
import type { SignatureFixturePacket } from './signature-review-native-fixture';
import type { ConflictFixturePacket } from './claim-conflict-native-fixture';
const ClaimConflictNativeFixture = React.lazy(() => import('./claim-conflict-native-fixture')
  .then(module => ({default:module.ClaimConflictNativeFixture})));
const ReviewLifecycleFixture = React.lazy(() => import('./review-lifecycle-fixture')
  .then(module => ({default:module.ReviewLifecycleFixture})));
const SignatureReviewNativeFixture = React.lazy(() => import('./signature-review-native-fixture')
  .then(module => ({default:module.SignatureReviewNativeFixture})));
const WorkspaceNavigationFixture = React.lazy(() => import('./workspace-navigation-fixture')
  .then(module => ({ default: module.WorkspaceNavigationFixture })));

const ProductExplorerFixture = React.lazy(() => import('./product-explorer-fixture')
  .then(module => ({ default: module.ProductExplorerFixture })));

const FeatureDetailFixture = React.lazy(() => import('./feature-detail-fixture')
  .then(module => ({ default: module.FeatureDetailFixture })));

const WorkspaceSettingsFixture = React.lazy(() => import('./workspace-settings-fixture')
  .then(module => ({ default: module.WorkspaceSettingsFixture })));

const FixedComparisonNativeFixture = React.lazy(() => import('./fixed-comparison-native-fixture')
  .then(module => ({default:module.FixedComparisonNativeFixture})));
const OpportunityComparisonNativeFixture = React.lazy(() => import('./opportunity-comparison-native-fixture')
  .then(module => ({default:module.OpportunityComparisonNativeFixture})));
const HistoryLensFixture = React.lazy(() => import('./history-lens-fixture')
  .then(module => ({default:module.HistoryLensFixture})));

const ArtifactStudioNativeFixture = React.lazy(() => import('./artifact-studio-native-fixture')
  .then(module => ({default:module.ArtifactStudioNativeFixture})));

const ArtifactReleaseNativeFixture = React.lazy(() => import('./artifact-release-native-fixture')
  .then(module => ({default:module.ArtifactReleaseNativeFixture})));

const AdaptiveCatalogNativeFixture = React.lazy(() => import('./adaptive-catalog-native-fixture')
  .then(module => ({default:module.AdaptiveCatalogNativeFixture})));

type Launch =
  | { state: 'ready'; app_version: string; engine_version: string; protocol_version: number }
  | { state: 'unavailable'; app_version: string; reason: string };
type Workspace = { phase: 'owned' | 'joined' | 'unavailable'; message: string };

function FirstLaunch() {
  const [launch, setLaunch] = useState<Launch | null>(null);
  useEffect(installInvestigationSmoke, []);
  const [relationshipFixture,setRelationshipFixture] = useState<RelationshipFixturePacket|null>(null);
  const [materialFixture, setMaterialFixture] = useState(false);
  const [fixedComparisonFixture,setFixedComparisonFixture]=useState(false);
  const [adaptiveCatalogFixture,setAdaptiveCatalogFixture] = useState(false);
  const [opportunityFixture,setOpportunityFixture] = useState(false);
  const [historyLensFixture,setHistoryLensFixture] = useState(false);
  const [navigationFixture, setNavigationFixture] = useState(false);
  const [searchFixture, setSearchFixture] = useState(false);
  const [featureFixture, setFeatureFixture] = useState(false);
  const [productFixture, setProductFixture] = useState(false);
  const [settingsFixture,setSettingsFixture] = useState(false);
  const [lifecycleFixture,setLifecycleFixture] = useState(false);
  const [signatureFixture,setSignatureFixture] = useState<SignatureFixturePacket>();
  const [claimConflictFixture,setClaimConflictFixture] = useState<ConflictFixturePacket>();
  const [artifactStudioFixture,setArtifactStudioFixture] = useState(false);
  const [artifactReleaseFixture,setArtifactReleaseFixture] = useState(false);
  useEffect(() => {
    let active = true;
    const open = async () => {
      if (location.hash === '#draft-adaptive-catalog-smoke') {
        const allowed=await invoke<boolean>('adaptive_catalog_probe').catch(() => false);
        if (active && allowed && location.hash === '#draft-adaptive-catalog-smoke') setAdaptiveCatalogFixture(true);
        return;
      }
      if (location.hash === '#draft-artifact-release-smoke') {
        const allowed = await invoke<boolean>('artifact_release_probe').catch(() => false);
        if (active && location.hash === '#draft-artifact-release-smoke' && allowed) setArtifactReleaseFixture(true);
        return;
      }
      setArtifactReleaseFixture(false);
      if (location.hash === '#draft-artifact-studio-smoke') {
        const allowed = await invoke<boolean>('artifact_studio_probe').catch(() => false);
        if (active && location.hash === '#draft-artifact-studio-smoke' && allowed) setArtifactStudioFixture(true);
        return;
      }
      setArtifactStudioFixture(false);
      if (location.hash === '#draft-relationship-graph-smoke') {
        const packet = await invoke<RelationshipFixturePacket>('relationship_graph_fixture').catch(() => null);
        if(active&&location.hash==='#draft-relationship-graph-smoke'&&packet?.state==='dependency_graph_replay')
          setRelationshipFixture(packet);
        return;
      }
      setFixedComparisonFixture(false);
      if (location.hash === '#draft-fixed-comparison-smoke') {
        const allowed = await invoke<boolean>('fixed_comparison_probe').catch(() => false);
        if(active && allowed && location.hash==='#draft-fixed-comparison-smoke') setFixedComparisonFixture(true);
        return;
      }
      if (location.hash === '#draft-opportunity-comparison-smoke') {
        const allowed = await invoke<boolean>('opportunity_comparison_probe').catch(() => false);
        if(active&&allowed&&location.hash==='#draft-opportunity-comparison-smoke') setOpportunityFixture(true);
        return;
      }
      if (location.hash === '#draft-history-lens-smoke') {
        const allowed = await invoke<boolean>('history_lens_probe').catch(() => false);
        if (active && allowed && location.hash === '#draft-history-lens-smoke') setHistoryLensFixture(true);
        return;
      }
      if (location.hash === '#draft-claim-conflict-smoke') {
        const packet = await invoke<ConflictFixturePacket>('claim_conflict_fixture').catch(() => undefined);
        if (active && location.hash === '#draft-claim-conflict-smoke' && packet?.state === 'claim_conflict_fixture')
          setClaimConflictFixture(packet);
        return;
      }
      setClaimConflictFixture(undefined);
      if (location.hash === '#draft-review-lifecycle-smoke') {
        const allowed = await invoke<boolean>('review_lifecycle_fixture').catch(() => false);
        if (active && allowed && location.hash === '#draft-review-lifecycle-smoke') setLifecycleFixture(true);
        return;
      }
      setLifecycleFixture(false);
      if (location.hash === '#draft-signature-review-smoke') {
        const packet = await invoke<SignatureFixturePacket>('signature_review_fixture').catch(() => undefined);
        if (active && location.hash === '#draft-signature-review-smoke' && packet?.state === 'signature_fixture')
          setSignatureFixture(packet);
        return;
      }
      setSignatureFixture(undefined);
      if (location.hash === '#draft-workspace-settings-smoke') {
        const allowed = await invoke<boolean>('workspace_settings_probe').catch(() => false);
        if (active && allowed) setSettingsFixture(true);
        return;
      }
      if (location.hash === '#draft-feature-detail-smoke') {
        const allowed = await invoke<boolean>('feature_detail_probe').catch(() => false);
        if (active && allowed) setFeatureFixture(true);
        return;
      }
      if (location.hash === '#draft-product-explorer-smoke') {
        const allowed = await invoke<boolean>('product_explorer_probe').catch(() => false);
        if (active && allowed) setProductFixture(true);
        return;
      }
      if (location.hash === '#draft-command-search-smoke') {
        const allowed = await invoke<boolean>('search_probe').catch(()=>false);
        if (active && allowed) setSearchFixture(true);
        return;
      }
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

  useEffect(() => {
    let started = false;
    const check = () => {
      if (started || location.hash !== '#draft-workspace-qualification') return;
      started = true;
      void import('./workspace-qualification-smoke').then(module => module.verifyWorkspaceQualification());
    };
    window.addEventListener('hashchange', check);
    check();
    return () => window.removeEventListener('hashchange', check);
  }, []);

  const [opened, setOpened] = useState(false);
  const [profile,setProfile]=useState<WorkspaceProfile>(defaultProfile);
  const [profileFrozen,setProfileFrozen]=useState(false),[profileBusy,setProfileBusy]=useState(false);

  function chooseProfile(next:WorkspaceProfile){
    // Explicitly entering another profile must not reuse a prior product
    // route. Unknown/deep links still fail closed in normal default opening.
    window.history.replaceState(null,'',window.location.pathname+window.location.search);
    setProfile(next);
  }
  async function prepareLocal() {
    setProfileFrozen(true);
    const workspace = await invoke<Workspace>('open_workspace');
    if (workspace.phase === 'unavailable') return false;
    const draft = await invoke<{ state: string }>('edit_draft', { operation: 'read_draft', value: null });
    return draft.state === 'draft';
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

  if (relationshipFixture) return <React.Suspense fallback={null}><RelationshipNativeFixture packet={relationshipFixture} /></React.Suspense>;
  if (fixedComparisonFixture) return <React.Suspense fallback={null}><FixedComparisonNativeFixture /></React.Suspense>;
  if (opportunityFixture) return <React.Suspense fallback={null}><OpportunityComparisonNativeFixture /></React.Suspense>;
  if (adaptiveCatalogFixture) return <React.Suspense fallback={null}><AdaptiveCatalogNativeFixture /></React.Suspense>;
  if (historyLensFixture) return <React.Suspense fallback={null}><HistoryLensFixture /></React.Suspense>;
  if (artifactReleaseFixture) return <React.Suspense fallback={null}><ArtifactReleaseNativeFixture /></React.Suspense>;
  if (artifactStudioFixture) return <React.Suspense fallback={null}><ArtifactStudioNativeFixture /></React.Suspense>;
  if (claimConflictFixture) return <React.Suspense fallback={null}><ClaimConflictNativeFixture packet={claimConflictFixture} /></React.Suspense>;
  if (lifecycleFixture) return <React.Suspense fallback={null}><ReviewLifecycleFixture /></React.Suspense>;
  if (signatureFixture) return <React.Suspense fallback={null}><SignatureReviewNativeFixture packet={signatureFixture} /></React.Suspense>;
  if (featureFixture) return <React.Suspense fallback={null}><FeatureDetailFixture /></React.Suspense>;
  if (settingsFixture) return <React.Suspense fallback={null}><WorkspaceSettingsFixture /></React.Suspense>;
  if (productFixture) return <React.Suspense fallback={null}><ProductExplorerFixture /></React.Suspense>;
  if (searchFixture) return <CommandSearchFixture />;
  if (navigationFixture) return <main className="welcome-shell welcome-shell--workspace"><React.Suspense fallback={null}><WorkspaceNavigationFixture /></React.Suspense></main>;
  if (materialFixture) return <main><MaterialReviewFixture /></main>;
  const quit = () => { void invoke('quit').catch(() => {}); };
  if (opened && profile.id!=='local-default') return <main className="productbrain-app" aria-label="ProductBrain">
    <NativeWorkspaceShell key={profile.id} enabled={!new URLSearchParams(location.search).has("classic")} quit={quit} allowAgentSetup={false} profileLabel={profile.label} />
  </main>;
  if (opened) return <main className="productbrain-app" aria-label="ProductBrain">
    <NativeWorkspaceShell enabled={!new URLSearchParams(location.search).has("classic")} quit={quit} />
  </main>;
  return (
    <main className="welcome-shell">
      <header className="welcome-wordmark"><RecordMark /> ProductBrain</header>
      <section className="welcome-body" aria-labelledby="title">
        {!profileFrozen&&launch?.state==='ready'&&<WorkspaceProfileChoice selected={profile} onSelect={chooseProfile} onBusy={setProfileBusy} disabled={profileFrozen}/>}
        <OnboardingFlow key={profile.id} profile={profile.id} localReady={launch?.state === 'ready'&&!profileBusy} prepareLocal={prepareLocal}
          onEnter={() => setOpened(true)} />
        {launch?.state === 'unavailable' && <p role="alert">{launch.reason}</p>}
        {!launch && <p className="welcome-status" role="status">Opening ProductBrain…</p>}
        <footer className="welcome-footer">
          <button className="quiet" onClick={quit}>Quit</button>
        </footer>
      </section>
    </main>
  );
}

createRoot(document.getElementById('root')!).render(<FirstLaunch />);
