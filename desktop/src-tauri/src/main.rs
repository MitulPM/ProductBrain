mod local_draft_copy;
mod workspace_profiles;
mod native_lifecycle;
use productbrain_engine_guard::{accept_linux_x64_handshake, verify_linux_x64, MAX_ENGINE_BYTES, MAX_HANDSHAKE_BYTES};
use serde::{Deserialize, Serialize};
use gtk::prelude::{DialogExt, FileChooserExt, GtkWindowExt, NativeDialogExt};
use std::{
    fs,
    mem,
    io::{BufRead, BufReader, Read, Write},
    os::{fd::AsRawFd, unix::{net::UnixStream, fs::{DirBuilderExt, MetadataExt, OpenOptionsExt, PermissionsExt}, process::CommandExt}},
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
    sync::{Mutex, mpsc},
    time::{Duration, Instant},
};
use tauri::{path::BaseDirectory, AppHandle, LogicalSize, Manager, State};

const ENGINE_VERSION: &str = "0.0.3-dev";
const RESOURCE: &str = "engine/productbrain-engine";
const ENGINE_DIGEST: &str = env!("PB_PACKAGED_ENGINE_SHA256");

#[derive(Clone, Serialize)]
#[serde(tag = "state", rename_all = "snake_case")]
enum Launch {
    Ready {
        app_version: String,
        engine_version: String,
        protocol_version: u32,
    },
    Unavailable {
        app_version: String,
        reason: &'static str,
    },
}

struct LaunchState {
    result: Launch,
    smoke: bool,
    workspace_smoke: bool,
    workspace_hold: bool,
    draft_smoke: &'static str,
    native_ready_ms: u128,
}

#[tauri::command]
fn inspect_launch(state: State<'_, LaunchState>) -> Launch {
    state.result.clone()
}

#[tauri::command]
fn quit(app: AppHandle) {
    if let Some(state)=app.try_state::<native_lifecycle::NativeLifecycle>(){state.terminate("quit");}
    stop_workspace(&app);
    app.exit(0);
}

#[tauri::command]
fn first_launch_rendered(app: AppHandle, state: State<'_, LaunchState>) {
    if state.smoke {
        let ok = matches!(state.result, Launch::Ready { .. });
        if let Ok(json) = serde_json::to_string(&state.result) {
            println!("PRODUCTBRAIN_FIRST_LAUNCH {json}");
        }
        app.exit(if ok { 0 } else { 1 });
    } else if !state.draft_smoke.is_empty() {
        if !draft_fixture_enabled(&app) {
            app.exit(2);
        } else if state.draft_smoke == "overview" {
            if let Some(window) = app.get_webview_window("main") {
                let script = r#"
                    location.hash = 'product-overview-smoke';
                    const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
                    const button = label => [...document.querySelectorAll('button')].find(
                      b => b.textContent.trim() === label && !b.disabled);
                    const cueA = 'One customer asked for free guest access.';
                    const cueB = 'Same-named files from two plans stayed separate.';
                    const body = () => document.querySelector('.product-overview')?.innerText ?? '';
                    async function confirm() {
                      for (let i=0; i<70 && !document.querySelector('[data-pb-onboarding="open"]:not(:disabled)'); i++) await wait(40);
                      document.querySelector('[data-pb-onboarding="open"]:not(:disabled)')?.click();
                      for (let i=0; i<100 && !body().includes(cueA); i++) await wait(40);
                      // Open the Evidence dimensions before checking actual visible text.
                      const hasA = body().includes(cueA) && body().includes('Not recorded') && !body().includes(cueB);
                      const select = document.querySelector('select[aria-label="Switch fictional product"]');
                      const set = value => {
                        const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set;
                        setter.call(select, value);
                        select.dispatchEvent(new Event('change', {bubbles:true}));
                      };
                      let scoped = false;
                      if (select) {
                        set('fixture-b');
                        for (let i=0; i<70 && !body().includes(cueB); i++) await wait(40);
                        const bOnly = body().includes(cueB) && !body().includes(cueA);
                        set('fixture-a');
                        await wait(65);
                        set('fixture-b');
                        await wait(600);
                        scoped = bOnly && body().includes(cueB) && !body().includes(cueA);
                      }
                      const until = async cond => {
                        for (let i=0; i<100 && !cond(); i++) await wait(30);
                        return !!cond();
                      };
                      const row = id => document.querySelector(`[data-identity="${id}"]`);
                      const exists = async id => until(() => row(id));
                      if (select) set('fixture-a');
                      await until(() => body().includes(cueA));
                      button('Browse all plans')?.click();
                      const pane = document.querySelector('.names-explorer');
                      let restored = false, cohortScoped = false, incomparable = false;
                      if (!pane) await until(() => document.querySelector('.names-explorer'));
                      const cohort = document.querySelector('.names-explorer select');
                      const aliases = document.querySelector('.names-explorer input[type="checkbox"]');
                      const choose = value => {
                        Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set.call(cohort, value);
                        cohort.dispatchEvent(new Event('change', {bubbles:true}));
                      };
                      if (cohort && aliases) {
                        aliases.click();
                        choose('general');
                        cohortScoped = await exists('general-only') && !row('plan-00000') && !row('other-only');
                        choose('pilot');
                        if (await until(() => row('plan-00000') && button('Next page'))) {
                          button('Next page').click();
                          if (await exists('plan-00006')) {
                            const onPageTwo = row('plan-00006').innerText.includes('Former name match')
                              && !row('plan-00000');
                            row('plan-00006').click();
                            incomparable = await until(() => document.querySelector('.names-explorer article')?.innerText
                              .includes('Separate revisions. None selected.'));
                            button('Back to results')?.click();
                            restored = await until(() => onPageTwo && document.activeElement === row('plan-00006')
                              && row('plan-00006').getAttribute('aria-current') === 'true'
                              && cohort.value === 'pilot' && aliases.checked
                              && document.querySelector('.names-explorer [role=status]')?.innerText
                                .includes('Page 2 · sorted by plan ID'));
                          }
                        }
                      }
                      window.__TAURI_INTERNALS__.invoke('overview_observed', {hasA, scoped, restored,
                        cohortScoped, incomparable});
                    }
                    void confirm();
                "#;
                if window.eval(script).is_err() { app.exit(2); }
            } else {
                app.exit(2);
            }
        } else if state.draft_smoke == "provenance" {
            if let Some(window) = app.get_webview_window("main") {
                let script = r#"
                    const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
                    const report = {openedOld:false, compare:false, compareFocus:false, restored:false};
                    let step = 'launch';
                    const rendered = el => el && el.isConnected && el.getClientRects().length > 0;
                    const btn = (label, root = document) => [...root.querySelectorAll('button')]
                      .find(el => el.textContent.trim() === label && !el.disabled && rendered(el));
                    async function need(phase, cond) {
                      step = phase;
                      for (let i=0; i<110; i++) {
                        const value = cond();
                        if (value) return value;
                        await pause(35);
                      }
                      throw Error('Fixture phase incomplete.');
                    }
                    async function click(phase, label, root = document) {
                      (await need(phase, () => btn(label, root))).click();
                    }
                    const set = (element,value,prototype) => {
                      Object.getOwnPropertyDescriptor(prototype,'value').set.call(element,value);
                      element.dispatchEvent(new Event('input',{bubbles:true}));
                    };
                    const oldWording = 'Authorized guest wording: 14';
                    const newWording = 'Corrected guest wording: 12';
                    const unsaved = 'Keep these exact exclusions in the draft';
                    async function verify() {
                      const start = await need('launch', () => document.querySelector('[data-pb-onboarding="open"]:not(:disabled)'));
                      start.click();
                      await click('draft-entry', 'Open decision draft');
                      const condition = await need('draft', () => {
                        const draft = document.querySelector('.draft');
                        const field = draft?.querySelector('textarea');
                        return draft?.querySelector(':focus') && rendered(field) ? field : null;
                      });
                      const draft = condition.closest('.draft');
                      condition.focus();
                      await need('draft-focus', () => document.activeElement === condition);
                      set(condition,unsaved,HTMLTextAreaElement.prototype);
                      await need('unsaved', () => document.activeElement === condition
                        && condition.value === unsaved && draft.querySelector('[role=status]')?.textContent === 'Unsaved changes');
                      await click('library', 'Inspect evidence', draft);
                      const library = await need('library', () => draft.querySelector('.evidence-library'));
                      await click('reader', 'Open a citation or attach a file', library);
                      const refBox = () => library.querySelector('.evidence-reader input[placeholder="version#text"]');
                      await need('reader', refBox);
                      const fileInput = await need('reader', () => library.querySelector('.evidence-reader input[type=file]'));
                      const attachDetails = fileInput.closest('details');
                      const priorLabel = [...library.querySelectorAll('.evidence-reader label')]
                        .filter(el => el.textContent.trim() === 'Previous citation, only if this is a revision');
                      const prior = priorLabel.length === 1 ? priorLabel[0].control : null;
                      if (!(prior instanceof HTMLInputElement) || !attachDetails?.contains(prior)
                        || prior.id !== priorLabel[0].htmlFor || prior.getAttribute('aria-labelledby') !== priorLabel[0].id)
                        throw Error('Missing exact associated provenance input.');
                      attachDetails.open = true;
                      await need('reader', () => rendered(prior));
                      async function attach(phase,text) {
                        step = phase;
                        const batch = new DataTransfer();
                        batch.items.add(new File([text],'Research.md',{type:'text/markdown'}));
                        fileInput.files = batch.files;
                        fileInput.dispatchEvent(new Event('change',{bubbles:true}));
                        await click(phase, 'Attach selected file', library);
                      }
                      await attach('attach-original',oldWording);
                      const oldRef = await need('attach-original', () => refBox()?.value || null);
                      set(prior,oldRef,HTMLInputElement.prototype);
                      await pause(35);
                      await attach('attach-correction',newWording);
                      const newRef = await need('attach-correction', () => {
                        const value = refBox()?.value;
                        return value && value !== oldRef ? value : null;
                      });
                      set(refBox(),oldRef,HTMLInputElement.prototype);
                      await pause(35);
                      await click('read-original','Open citation',library);
                      await need('read-original',() => library.querySelector('.passage pre')?.textContent === oldWording);
                      report.openedOld = true;

                      set(refBox(),newRef,HTMLInputElement.prototype);
                      await pause(35);
                      await click('read-correction','Open citation',library);
                      await need('read-correction',() => library.querySelector('.passage pre')?.textContent === newWording);
                      const compared = () => library.querySelector('[aria-label="Earlier wording"] pre')?.textContent === oldWording
                        && library.querySelector('[aria-label="Revised wording"] pre')?.textContent === newWording
                        && !!library.querySelector('.evidence-comparison del') && !!library.querySelector('.evidence-comparison ins');
                      const comparisonFocused = () => library.querySelector('[data-evidence-comparison]') === document.activeElement;
                      await click('compare-backward','Compare with previous revision',library);
                      await need('compare-backward',compared);
                      await need('compare-focus',comparisonFocused);
                      report.compareFocus = true;

                      await click('list','Return to evidence list',library);
                      const find = reference => [...library.querySelectorAll('.evidence-library__rows li')]
                        .find(row => row.querySelector('code')?.textContent === reference)?.querySelector('button');
                      await need('list',() => !library.querySelector('.evidence-reader') && rendered(find(oldRef)) && rendered(find(newRef)));
                      await click('stage-filters','Filter sources',library);
                      const query = await need('stage-filters',() => library.querySelector('.evidence-library__filters input'));
                      set(query,'no matching source',HTMLInputElement.prototype);
                      // A programmatic click dispatches the event; React paints/commits
                      // the controlled input and its surrounding controls asynchronously.
                      await pause(35);
                      if (!find(oldRef) || !find(newRef) || query.value !== 'no matching source') throw Error('Staged filters changed the list.');
                      await click('cancel-filters','Cancel',library);
                      await need('cancel-filters',() => !library.querySelector('.evidence-library__filters')
                        && document.activeElement === btn('Filter sources',library) && find(oldRef) && find(newRef));
                      const lastRefreshed = () => library.querySelector('[data-evidence-last-refreshed]')?.getAttribute('datetime');
                      const beforeRefresh = lastRefreshed();
                      await click('refresh','Refresh sources',library);
                      await need('refresh',() => {
                        const afterRefresh = lastRefreshed();
                        return !!afterRefresh && Number.isFinite(Date.parse(afterRefresh))
                          && (!beforeRefresh || Date.parse(afterRefresh) > Date.parse(beforeRefresh))
                          && library.querySelector('[data-evidence-refresh-status]')?.textContent?.trim() === ''
                          && find(oldRef) && find(newRef);
                      });
                      const oldRow = await need('read-row',() => rendered(find(oldRef)) && find(oldRef));
                      oldRow.click();
                      await need('read-row',() => library.querySelector('.passage pre')?.textContent === oldWording);
                      await click('compare-forward','Compare with corrected revision',library);
                      await need('compare-forward',compared);
                      await need('compare-focus',comparisonFocused);
                      await click('row-focus','Return to evidence list',library);
                      await need('row-focus',() => !library.querySelector('.evidence-reader') && document.activeElement === oldRow);
                      report.compare = true;

                      await click('draft-focus','Return to draft',library);
                      await need('draft-focus',() => !draft.querySelector('.evidence-library')
                        && document.activeElement === condition && condition.value === unsaved
                        && draft.querySelector('[role=status]')?.textContent === 'Unsaved changes');
                      report.restored = true;
                      step = 'done';
                    }
                    void verify().catch(() => {}).then(() => window.__TAURI_INTERNALS__.invoke('origins_observed',{
                      ...report, step
                    }));
                "#;
                if window.eval(script).is_err() { app.exit(2); }
            } else { app.exit(2); }
        } else if state.draft_smoke == "sample" {
            if let Some(window) = app.get_webview_window("main") {
                let script = r#"
                    const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
                    const button = action => document.querySelector(`[data-pb-onboarding="${action}"]:not(:disabled)`);
                    const until = async check => {
                      for (let i = 0; i < 100 && !check(); i++) await wait(35);
                      return check();
                    };
                    async function replay() {
                      const example = await until(() => button('sample'));
                      const startFocus = document.activeElement?.id === 'title';
                      example?.click();
                      const visible = !!await until(() => document.querySelector('aside[aria-label="Fictional example"]'));
                      const exampleFocus = await until(() => document.activeElement?.id === 'title');
                      button('back')?.click();
                      const returned = !!await until(() => button('open') && document.activeElement === button('sample'));
                      const faces = await Promise.all([
                        document.fonts.load('16px Geist'), document.fonts.load('24px Newsreader')
                      ]).catch(() => []);
                      return { visible, returned, focus: startFocus && exampleFocus && returned,
                        localFont: faces.length === 2 && faces.every(group => group.length > 0 && group.every(face => face.status === 'loaded')) };
                    }
                    void replay().catch(() => ({})).then(v => window.__TAURI_INTERNALS__.invoke('sample_observed', {
                      visible:!!v.visible, returned:!!v.returned, focus:!!v.focus, localFont:!!v.localFont
                    }));
                "#;
                if window.eval(script).is_err() { app.exit(2); }
            } else {
                app.exit(2);
            }
        } else if matches!(state.draft_smoke, "workspace-qualification" | "workspace-qualification-reopen") {
            if let Some(window) = app.get_webview_window("main") {
                if window.eval("location.hash = 'draft-workspace-qualification';").is_err() { app.exit(2); }
            } else { app.exit(2); }
        } else if state.draft_smoke == "history-lens-ui" {
            if let Some(window) = app.get_webview_window("main") {
                if window.eval("location.hash = 'draft-history-lens-smoke';").is_err() { app.exit(2); }
            } else { app.exit(2); }
        } else if state.draft_smoke == "what-if-ui" {
            let script = r#"
                location.hash = 'draft-what-if-smoke';
                let polls = 0;
                const open = setInterval(() => {
                    const button = document.querySelector('[data-pb-onboarding="open"]:not(:disabled)');
                    if (button) { clearInterval(open); button.click(); }
                    else if (++polls > 120) { clearInterval(open); }
                }, 35);
            "#;
            if let Some(window) = app.get_webview_window("main") {
                if window.eval(script).is_err() { app.exit(2); return; }
                let timeout_app = app.clone();
                tauri::async_runtime::spawn_blocking(move || {
                    std::thread::sleep(Duration::from_secs(18));
                    println!("PRODUCTBRAIN_DRAFT {{\"state\":\"what_if_ui\",\"verified\":false,\"step\":\"timeout\"}}");
                    let _ = std::io::stdout().flush();
                    stop_workspace(&timeout_app);
                    timeout_app.exit(2);
                });
            } else { app.exit(2); }
        } else if state.draft_smoke == "read-first-canvas-ui" {
            let script = r#"
                location.hash = 'draft-read-first-canvas-smoke';
                let entered = false;
                const trigger = setInterval(() => {
                    const button = [...document.querySelectorAll('button')].find(b => !b.disabled &&
                        (entered ? b.textContent.trim() === 'Open decision draft' :
                            (b.dataset.pbOnboarding === 'open' || b.textContent.trim() === 'Continue')));
                    if (!button) return;
                    button.click();
                    if (!entered) { entered = true; return; }
                    clearInterval(trigger);
                    // The launcher changes the route. Re-enter only the marker-gated
                    // canvas probe, without remounting the ordinary draft route.
                    location.hash = 'draft-read-first-canvas-smoke';
                }, 35);
            "#;
            if let Some(window) = app.get_webview_window("main") {
                if window.eval(script).is_err() { app.exit(2); return; }
                let timeout_app = app.clone();
                tauri::async_runtime::spawn_blocking(move || {
                    std::thread::sleep(Duration::from_secs(18));
                    println!("PRODUCTBRAIN_DRAFT {{\"state\":\"read_first_canvas_ui\",\"verified\":false,\"step\":\"callback-timeout\"}}");
                    let _ = std::io::stdout().flush();
                    stop_workspace(&timeout_app);
                    timeout_app.exit(2);
                });
            } else { app.exit(2); }
        } else if state.draft_smoke == "attention-home-ui" {
            let script = r#"
                location.hash = 'draft-attention-home-smoke';
                const open = setInterval(() => {
                    const button = [...document.querySelectorAll('button')].find(
                        b => !b.disabled && (b.dataset.pbOnboarding === 'open' || b.textContent.trim() === 'Continue'));
                    if (button) { clearInterval(open); button.click(); }
                }, 35);
            "#;
            if let Some(window) = app.get_webview_window("main") {
                if window.eval(script).is_err() { app.exit(2); return; }
                let timeout_app = app.clone();
                tauri::async_runtime::spawn_blocking(move || {
                    std::thread::sleep(Duration::from_secs(18));
                    println!("PRODUCTBRAIN_DRAFT {{\"state\":\"attention_home_ui\",\"verified\":false,\"step\":\"callback-timeout\"}}");
                    let _ = std::io::stdout().flush();
                    stop_workspace(&timeout_app);
                    timeout_app.exit(2);
                });
            } else { app.exit(2); }
        } else if state.draft_smoke == "fixed-comparison-ui" {
            if let Some(window) = app.get_webview_window("main") {
                if window.set_size(tauri::LogicalSize::new(1280.0, 700.0)).is_err()
                    || window.eval("location.hash = 'draft-fixed-comparison-smoke';").is_err() { app.exit(2); return; }
                let timeout_app = app.clone();
                tauri::async_runtime::spawn_blocking(move || {
                    std::thread::sleep(Duration::from_secs(15));
                    println!("PRODUCTBRAIN_DRAFT {{\"state\":\"fixed_comparison_ui\",\"verified\":false,\"step\":\"callback-timeout\"}}");
                    let _ = std::io::stdout().flush();
                    timeout_app.exit(2);
                });
            } else { app.exit(2); }
        } else if state.draft_smoke == "adaptive-catalog-ui" {
            if let Some(window) = app.get_webview_window("main") {
                if window.set_size(tauri::LogicalSize::new(390.0, 520.0)).is_err()
                    || window.eval("location.hash = 'draft-adaptive-catalog-smoke';").is_err() { app.exit(2); }
            } else { app.exit(2); }
        } else if state.draft_smoke == "opportunity-comparison-ui" {
            if let Some(window) = app.get_webview_window("main") {
                if window.set_size(tauri::LogicalSize::new(1280.0, 700.0)).is_err()
                    || window.eval("location.hash = 'draft-opportunity-comparison-smoke';").is_err() { app.exit(2); }
            } else { app.exit(2); }
        } else if state.draft_smoke == "relationship-graph-ui" {
            if let Some(window) = app.get_webview_window("main") {
                if window.eval("location.hash = 'draft-relationship-graph-smoke';").is_err() { app.exit(2); }
            } else { app.exit(2); }
        } else if state.draft_smoke == "artifact-release-ui" {
            if let Some(window) = app.get_webview_window("main") {
                if window.eval("location.hash = 'draft-artifact-release-smoke';").is_err() { app.exit(2); return; }
                let timeout_app = app.clone();
                tauri::async_runtime::spawn_blocking(move || {
                    std::thread::sleep(Duration::from_secs(18));
                    println!("PRODUCTBRAIN_DRAFT {{\"state\":\"artifact_release_ui\",\"verified\":false,\"step\":\"callback-timeout\"}}");
                    let _ = std::io::stdout().flush();
                    timeout_app.exit(2);
                });
            } else { app.exit(2); }
        } else if state.draft_smoke == "artifact-studio-ui" {
            if let Some(window) = app.get_webview_window("main") {
                if window.eval("location.hash = 'draft-artifact-studio-smoke';").is_err() { app.exit(2); return; }
                let timeout_app = app.clone();
                tauri::async_runtime::spawn_blocking(move || {
                    std::thread::sleep(Duration::from_secs(18));
                    println!("PRODUCTBRAIN_DRAFT {{\"state\":\"artifact_studio_ui\",\"verified\":false,\"step\":\"callback-timeout\"}}");
                    let _ = std::io::stdout().flush();
                    timeout_app.exit(2);
                });
            } else { app.exit(2); }
        } else if state.draft_smoke == "claim-conflict-ui" {
            if let Some(window) = app.get_webview_window("main") {
                if window.eval("location.hash = 'draft-claim-conflict-smoke';").is_err() { app.exit(2); return; }
                let timeout_app = app.clone();
                tauri::async_runtime::spawn_blocking(move || {
                    std::thread::sleep(Duration::from_secs(18));
                    println!("PRODUCTBRAIN_DRAFT {{\"state\":\"claim_conflict_ui\",\"verified\":false}}");
                    let _ = std::io::stdout().flush();
                    timeout_app.exit(2);
                });
            } else { app.exit(2); }
        } else if state.draft_smoke == "review-lifecycle-ui" {
            if let Some(window) = app.get_webview_window("main") {
                if window.eval("location.hash = 'draft-review-lifecycle-smoke';").is_err() { app.exit(2); return; }
                let timeout_app = app.clone();
                tauri::async_runtime::spawn_blocking(move || {
                    std::thread::sleep(Duration::from_secs(18));
                    println!("PRODUCTBRAIN_DRAFT {{\"state\":\"review_lifecycle_ui\",\"verified\":false,\"step\":\"timeout\"}}");
                    let _ = std::io::stdout().flush();
                    timeout_app.exit(2);
                });
            } else { app.exit(2); }
        } else if matches!(state.draft_smoke, "signature-review-ui" | "signature-review-compact-ui") {
            if let Some(window) = app.get_webview_window("main") {
                let width = if state.draft_smoke == "signature-review-compact-ui" { 320.0 } else { 1080.0 };
                if window.set_size(LogicalSize::new(width, 760.0)).is_err()
                    || window.eval("location.hash = 'draft-signature-review-smoke';").is_err() { app.exit(2); return; }
                let timeout_app = app.clone();
                tauri::async_runtime::spawn_blocking(move || {
                    std::thread::sleep(Duration::from_secs(18));
                    println!("PRODUCTBRAIN_DRAFT {{\"state\":\"signature_review_ui\",\"verified\":false}}");
                    let _ = std::io::stdout().flush();
                    timeout_app.exit(2);
                });
            } else { app.exit(2); }
        } else if state.draft_smoke == "workspace-settings-ui" {
            if let Some(window) = app.get_webview_window("main") {
                if window.eval("location.hash = 'draft-workspace-settings-smoke';").is_err() { app.exit(2); }
            } else { app.exit(2); }
        } else if state.draft_smoke == "feature-detail-ui" {
            if let Some(window) = app.get_webview_window("main") {
                if window.eval("location.hash = 'draft-feature-detail-smoke';").is_err() { app.exit(2); }
            } else { app.exit(2); }
        } else if state.draft_smoke == "product-explorer-ui" {
            if let Some(window) = app.get_webview_window("main") {
                if window.eval("location.hash = 'draft-product-explorer-smoke';").is_err() { app.exit(2); }
            } else { app.exit(2); }
        } else if state.draft_smoke == "command-search-ui" {
            if let Some(window) = app.get_webview_window("main") {
                if window.eval("location.hash = 'draft-command-search-smoke';").is_err() { app.exit(2); }
            } else { app.exit(2); }
        } else if state.draft_smoke == "workspace-nav-ui" {
            if let Some(window) = app.get_webview_window("main") {
                if window.eval("location.hash = 'draft-workspace-nav-smoke';").is_err() { app.exit(2); }
            } else { app.exit(2); }
        } else if state.draft_smoke == "material-review-ui" {
            let handle = app.clone();
            tauri::async_runtime::spawn_blocking(move || {
                if open_workspace_inner(&handle).phase != "owned" {
                    handle.exit(2);
                    return;
                }
                if let Some(window) = handle.get_webview_window("main") {
                    if window.eval("location.hash = 'draft-material-review-smoke';").is_err() {
                        handle.exit(2);
                    } else {
                        std::thread::sleep(Duration::from_secs(18));
                        println!("PRODUCTBRAIN_DRAFT {{\"state\":\"material_review_ui\",\"verified\":false,\"step\":\"callback-timeout\"}}");
                        let _ = std::io::stdout().flush();
                        stop_workspace(&handle);
                        handle.exit(2);
                    }
                } else { handle.exit(2); }
            });
        } else if state.draft_smoke == "investigation-ui" {
            if let Some(window) = app.get_webview_window("main") {
                let script = "location.hash = 'draft-investigation-smoke';";
                if window.eval(script).is_err() {
                    println!("PRODUCTBRAIN_DRAFT {{\"state\":\"investigation_ui\",\"verified\":false,\"step\":\"eval\"}}");
                    app.exit(2);
                } else {
                    let deadline = app.clone();
                    tauri::async_runtime::spawn_blocking(move || {
                        std::thread::sleep(Duration::from_secs(18));
                        println!("PRODUCTBRAIN_DRAFT {{\"state\":\"investigation_ui\",\"verified\":false,\"step\":\"callback-timeout\"}}");
                        let _ = std::io::stdout().flush();
                        stop_workspace(&deadline);
                        deadline.exit(2);
                    });
                }
            } else { app.exit(2); }
        } else if state.draft_smoke == "reopen" {
            if let Some(window) = app.get_webview_window("main") {
                let script = r#"
                    location.hash = 'draft-focus-smoke';
                    let count = 0;
                    const timer = setInterval(() => {
                      const next = document.querySelector('[data-pb-onboarding="open"]:not(:disabled)');
                      if (next) { clearInterval(timer); next.click(); }
                      if (++count > 100) clearInterval(timer);
                    }, 50);
                "#;
                if window.eval(script).is_err() { app.exit(2); }
            } else {
                app.exit(2);
            }
        } else {
            let handle = app.clone();
            let scenario = state.draft_smoke;
            tauri::async_runtime::spawn_blocking(move || {
                let result = run_draft_fixture(&handle, scenario);
                if let Ok(ref reply) = result {
                    println!("PRODUCTBRAIN_DRAFT {reply}");
                    let _ = std::io::stdout().flush();
                }
                // The disposable CI driver kills this real native process
                // after the flushed durability marker, not an ordinary user app.
                if !matches!(scenario, "continuity-cut" | "cli-hold" | "mcp-hold" | "mcp-host-hold") || result.is_err() {
                    stop_workspace(&handle);
                    handle.exit(if result.is_ok() { 0 } else { 1 });
                }
            });
        }
    } else if state.workspace_smoke {
        let handle = app.clone();
        let hold = state.workspace_hold;
        tauri::async_runtime::spawn_blocking(move || {
            let result = open_workspace_inner(&handle);
            if let Ok(json) = serde_json::to_string(&result) {
                println!("PRODUCTBRAIN_WORKSPACE {json}");
                let _ = std::io::stdout().flush();
            }
            if !hold || result.phase == "unavailable" {
                stop_workspace(&handle);
                handle.exit(if result.phase == "unavailable" { 1 } else { 0 });
            }
        });
    }
}

fn expected_digest() -> Result<[u8; 32], &'static str> {
    let mut digest = [0; 32];
    if ENGINE_DIGEST.len() != 64 {
        return Err("The packaged engine manifest is invalid.");
    }
    for (i, value) in digest.iter_mut().enumerate() {
        *value = u8::from_str_radix(&ENGINE_DIGEST[2*i..2*i+2], 16)
            .map_err(|_| "The packaged engine manifest is invalid.")?;
    }
    Ok(digest)
}

fn staging_write_error(error: std::io::Error) -> &'static str {
    match error.raw_os_error() {
        Some(libc::ENOSPC) => "There is not enough free space to start ProductBrain. Free some space and reopen the app. Your workspace was not changed.",
        _ => "ProductBrain could not prepare a private engine process.",
    }
}

fn storage_error_fixture() -> bool {
    let Ok(mut full) = fs::OpenOptions::new().write(true).open("/dev/full") else { return false; };
    full.write_all(&[0u8]).err().is_some_and(|error| {
        error.raw_os_error() == Some(libc::ENOSPC)
            && staging_write_error(error).contains("Free some space")
    })
}

fn stage_engine(resource: &Path) -> Result<(tempfile::TempDir, PathBuf), &'static str> {
    const INVALID: &str = "The bundled engine is missing or does not match this app. Reinstall the same build.";
    if std::env::consts::OS != "linux" || std::env::consts::ARCH != "x86_64" {
        return Err("This development build supports Linux x86-64 only.");
    }
    let info = fs::symlink_metadata(resource).map_err(|_| INVALID)?;
    if !info.is_file() || info.len() > MAX_ENGINE_BYTES as u64 {
        return Err(INVALID);
    }
    let source = fs::OpenOptions::new().read(true)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
        .open(resource).map_err(|_| INVALID)?;
    if !source.metadata().map_err(|_| INVALID)?.is_file() {
        return Err(INVALID);
    }
    let mut bytes = Vec::new();
    source.take(MAX_ENGINE_BYTES as u64 + 1).read_to_end(&mut bytes).map_err(|_| INVALID)?;
    let verified = verify_linux_x64(bytes, &expected_digest()?).map_err(|_| INVALID)?;

    // Execute the vetted bytes, not the movable source pathname.
    const PREPARE: &str = "ProductBrain could not prepare a private engine process.";
    let temp = tempfile::Builder::new().prefix("productbrain-engine-").tempdir().map_err(|_| PREPARE)?;
    fs::set_permissions(temp.path(), fs::Permissions::from_mode(0o700)).map_err(|_| PREPARE)?;
    let executable = temp.path().join("productbrain-engine");
    let mut target = fs::OpenOptions::new().write(true).create_new(true).open(&executable).map_err(|_| PREPARE)?;
    target.write_all(verified.bytes()).map_err(staging_write_error)?;
    drop(target);
    fs::set_permissions(&executable, fs::Permissions::from_mode(0o500)).map_err(|_| PREPARE)?;
    Ok((temp, executable))
}

fn probe(resource: &Path, app_version: &str) -> Result<Launch, &'static str> {
    let (temp, executable) = stage_engine(resource)?;
    let mut random = [0u8; 16];
    getrandom::fill(&mut random).map_err(|_| "Cannot generate an engine challenge.")?;
    let challenge = random.iter().map(|b| format!("{b:02x}")).collect::<String>();

    let mut child = Command::new(executable)
        .args(["--handshake", &challenge])
        .current_dir(temp.path())
        .process_group(0)
        .env_clear()
        .env("TMPDIR", temp.path())
        .stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null())
        .spawn().map_err(|_| "The bundled engine could not start. Reinstall the same build.")?;
    let deadline = Instant::now() + Duration::from_secs(12);
    loop {
        match child.try_wait() {
            Ok(Some(status)) if status.success() => break,
            Ok(Some(_)) => return Err("The bundled engine stopped before reporting its version."),
            Ok(None) if Instant::now() < deadline => std::thread::sleep(Duration::from_millis(25)),
            _ => {
                // The child was launched into its own process group; the PyInstaller
                // launcher can have an extraction child in that same group.
                unsafe { libc::kill(-(child.id() as libc::pid_t), libc::SIGKILL); }
                let _ = child.kill();
                let _ = child.wait();
                return Err("The bundled engine did not respond in time. Restart ProductBrain.");
            }
        }
    }
    let mut packet = Vec::new();
    child.stdout.take().ok_or("The bundled engine did not report a version.")?
        .take(MAX_HANDSHAKE_BYTES as u64 + 1).read_to_end(&mut packet)
        .map_err(|_| "The bundled engine returned an unreadable response.")?;
    let result = accept_linux_x64_handshake(&packet, &challenge, ENGINE_VERSION)
        .map_err(|_| "The bundled engine and app are incompatible. Reinstall the same build.")?;
    Ok(Launch::Ready {
        app_version: app_version.to_string(),
        engine_version: result.engine_version,
        protocol_version: result.protocol_version,
    })
}

#[derive(Deserialize)]
#[serde(tag = "state", rename_all = "snake_case", deny_unknown_fields)]
enum OwnerReply {
    Owned { workspace: String, incarnation: String, pid: u32, endpoint: String },
    Joined { workspace: String, incarnation: String, pid: u32 },
    Busy,
    Unavailable,
}

#[derive(Clone, Serialize)]
struct WorkspaceStatus {
    phase: &'static str,
    message: &'static str,
    incarnation: Option<String>,
    #[serde(skip)]
    binding: Option<BoundWorkspace>,
}

#[derive(Clone)]
struct BoundWorkspace { path: PathBuf, identity: String, incarnation: String, profile: String, product:Option<workspace_profiles::ProductBinding> }

struct WorkspaceChild {
    child: Child,
    _executable: tempfile::TempDir,
    status: WorkspaceStatus,
}

impl Drop for WorkspaceChild {
    fn drop(&mut self) {
        // The private stdin pipe is also the child's parent-liveness lease.
        drop(self.child.stdin.take());
        let end = Instant::now() + Duration::from_secs(3);
        while Instant::now() < end {
            if matches!(self.child.try_wait(), Ok(Some(_))) {
                return;
            }
            std::thread::sleep(Duration::from_millis(25));
        }
        unsafe { libc::kill(-(self.child.id() as libc::pid_t), libc::SIGKILL); }
        let _ = self.child.wait();
    }
}

#[derive(Default)]
struct WorkspaceSupervisor(Mutex<Option<WorkspaceChild>>);

#[derive(Default)]
struct DraftAccess(Mutex<Option<BoundWorkspace>>);
struct ProfileChoice { id: String, target:Option<workspace_profiles::Target>, frozen: bool, closed: bool }
struct ProfileSelection(Mutex<ProfileChoice>);
impl Default for ProfileSelection {
    fn default()->Self {Self(Mutex::new(ProfileChoice{id:workspace_profiles::DEFAULT.into(),target:None,frozen:false,closed:false}))}
}
fn profile_selection_allowed(app:&AppHandle)->bool {
    let state=app.state::<LaunchState>();
    !state.smoke && !state.workspace_smoke && state.draft_smoke.is_empty() && matches!(state.result,Launch::Ready{..})
}
fn native_window_state(app:&AppHandle)->&'static str{
    let Some(window)=app.get_webview_window("main") else{return "unknown";};
    native_lifecycle::window_state(window.is_visible().ok(),window.is_minimized().ok())
}
#[tauri::command]
fn inspect_local_lifecycle(app:AppHandle)->Result<native_lifecycle::Observation,String>{
    if !profile_selection_allowed(&app){return Err("Local activity status is unavailable.".into());}
    let state=app.state::<native_lifecycle::NativeLifecycle>();
    Ok(state.observe(native_window_state(&app)))
}
#[tauri::command]
fn minimize_product_window(app:AppHandle)->Result<(),String>{
    if !profile_selection_allowed(&app)||native_window_state(&app)!="visible"{return Err("Window minimization is unavailable.".into());}
    let window=app.get_webview_window("main").ok_or("The product window is unavailable.")?;
    window.minimize().map_err(|_|"Could not minimize the product window.")?;
    app.state::<native_lifecycle::NativeLifecycle>().minimized();
    Ok(())
}
#[tauri::command]
fn list_workspace_profiles(app:AppHandle)->Result<workspace_profiles::ProfileCatalog,String>{
    if !profile_selection_allowed(&app){return Err("Profile selection is unavailable.".into());}
    let state=app.state::<ProfileSelection>();let choice=state.0.lock().map_err(|_|"Profile selection unavailable.")?;
    if choice.frozen||choice.closed{return Err("Quit and reopen ProductBrain to choose a workspace.".into());}
    let data=app.path().app_data_dir().map_err(|_|"Profile selection unavailable.")?;
    workspace_profiles::list(&data).map_err(String::from)
}
#[tauri::command]
fn select_workspace_profile(app:AppHandle,id:String)->Result<String,String>{
    if !profile_selection_allowed(&app){return Err("Profile selection is unavailable.".into());}
    let state=app.state::<ProfileSelection>();let mut choice=state.0.lock().map_err(|_|"Profile selection unavailable.")?;
    if choice.frozen||choice.closed{return Err("Quit and reopen ProductBrain to choose a workspace.".into());}
    let target=if id!=workspace_profiles::DEFAULT {
        let data=app.path().app_data_dir().map_err(|_|"Profile selection unavailable.")?;
        Some(workspace_profiles::resolve(&data,&id).map_err(String::from)?)
    }else{None};
    choice.id=id.clone();choice.target=target;Ok(id)
}
#[tauri::command]
fn create_workspace_profile(app:AppHandle,label:String)->Result<workspace_profiles::ProfileInfo,String>{
    if !profile_selection_allowed(&app){return Err("Profile selection is unavailable.".into());}
    let state=app.state::<ProfileSelection>();let mut choice=state.0.lock().map_err(|_|"Profile selection unavailable.")?;
    if choice.frozen||choice.closed{return Err("Quit and reopen ProductBrain to choose a workspace.".into());}
    let data=app.path().app_data_dir().map_err(|_|"Profile selection unavailable.")?;
    let profile=workspace_profiles::create(&data,label.trim()).map_err(String::from)?;
    let target=workspace_profiles::resolve(&data,&profile.id).map_err(String::from)?;
    choice.id=profile.id.clone();choice.target=Some(target);Ok(profile)
}


fn ensure_private_dir(path: &Path) -> Result<(), &'static str> {
    let mut builder = fs::DirBuilder::new();
    builder.mode(0o700);
    if let Err(err) = builder.create(path) {
        if err.kind() != std::io::ErrorKind::AlreadyExists {
            return Err("Could not create a private workspace directory.");
        }
    }
    let meta = fs::symlink_metadata(path).map_err(|_| "The workspace directory cannot be opened.")?;
    if !meta.is_dir() || meta.uid() != unsafe { libc::geteuid() } || meta.mode() & 0o777 != 0o700 {
        return Err("ProductBrain needs a private directory for this workspace.");
    }
    Ok(())
}

fn start_workspace(app: &AppHandle, profile: &str, chosen:Option<&workspace_profiles::Target>) -> Result<WorkspaceStatus, &'static str> {
    let state = app.state::<LaunchState>();
    if !matches!(state.result, Launch::Ready { .. }) {
        return Err("The bundled engine must start before the workspace can open.");
    }
    let supervisor = app.state::<WorkspaceSupervisor>();
    let mut manager = supervisor.0.lock().map_err(|_| "Restart ProductBrain to reopen the workspace.")?;
    if let Some(entry) = manager.as_mut() {
        if matches!(entry.child.try_wait(), Ok(None)) {
            return Ok(entry.status.clone());
        }
    }
    drop(manager.take());

    let data = app.path().app_data_dir().map_err(|_| "The app data directory is unavailable.")?;
    { let mut builder=fs::DirBuilder::new(); builder.recursive(true).mode(0o700);
        builder.create(&data).map_err(|_| "Could not prepare the app data directory.")?; }
    let managed=if profile!=workspace_profiles::DEFAULT {
        let selected=chosen.ok_or("Selected workspace identity unavailable.")?;
        let live=workspace_profiles::resolve(&data,profile)?;
        if live.path!=selected.path||live.identity!=selected.identity||live.product!=selected.product{return Err("Selected workspace changed.");}
        Some(live)
    }else{None};
    let workspace=managed.as_ref().map(|target|target.path.clone()).unwrap_or_else(||data.join("workspace-v1"));
    if managed.is_none(){ensure_private_dir(&workspace)?;}
    let before_meta=fs::symlink_metadata(&workspace).map_err(|_|"The workspace directory cannot be opened.")?;
    let frozen_identity=format!("{:x}:{:x}",before_meta.dev(),before_meta.ino());
    if let Some(target)=managed.as_ref(){if target.identity!=frozen_identity{return Err("Selected workspace moved.");}}
    let runtime = std::env::var_os("XDG_RUNTIME_DIR").map(PathBuf::from)
        .filter(|path| path.is_absolute()).ok_or("The private desktop session directory is unavailable.")?
        .join("productbrain");
    ensure_private_dir(&runtime)?;
    let resource = app.path().resolve(RESOURCE, BaseDirectory::Resource)
        .map_err(|_| "The packaged engine location could not be resolved.")?;
    let (temp, executable) = stage_engine(&resource)?;
    let child = Command::new(executable)
        .arg("--workspace-owner").current_dir(temp.path()).process_group(0).env_clear()
        .env("TMPDIR", temp.path()).stdin(Stdio::piped()).stdout(Stdio::piped())
        .stderr(Stdio::null()).spawn().map_err(|_| "Could not start the workspace engine.")?;
    let mut worker = WorkspaceChild {
        child, _executable: temp,
        status: WorkspaceStatus { phase: "unavailable", message: "Workspace startup is incomplete.", incarnation: None, binding:None },
    };
    let body = serde_json::json!({"workspace": workspace, "runtime": runtime});
    let input = worker.child.stdin.as_mut().ok_or("Workspace startup input is unavailable.")?;
    writeln!(input, "{body}").map_err(|_| "Could not send the local workspace request.")?;
    let output = worker.child.stdout.take().ok_or("Workspace startup output is unavailable.")?;
    let (tx, rx) = mpsc::sync_channel(1);
    std::thread::spawn(move || {
        let mut frame = Vec::new();
        let read = BufReader::new(output.take(1025)).read_until(b'\n', &mut frame);
        let valid = read.is_ok() && frame.len() <= 1024 && frame.last() == Some(&b'\n');
        let _ = tx.send(if valid { serde_json::from_slice::<OwnerReply>(&frame).ok() } else { None });
    });
    let reply = rx.recv_timeout(Duration::from_secs(12)).ok().flatten()
        .ok_or("The workspace engine did not return a recognized reply.")?;
    let meta = fs::metadata(&workspace).map_err(|_| "The workspace moved during startup.")?;
    let expected = format!("{:x}:{:x}", meta.dev(), meta.ino());
    if expected!=frozen_identity{return Err("The selected workspace moved during startup.");}
    let check = |kind: &str, inc: &str, pid: u32| {
        kind == expected && pid > 0 && inc.len() == 32
            && inc.bytes().all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c))
    };
    match reply {
        OwnerReply::Owned { workspace:owner_workspace, incarnation, pid, endpoint }
            if check(&owner_workspace, &incarnation, pid) && Path::new(&endpoint) == runtime.join(format!("{incarnation}.sock")) =>
        {
            let mut binding=BoundWorkspace{path:workspace.clone(),identity:frozen_identity.clone(),incarnation:incarnation.clone(),profile:profile.into(),product:managed.as_ref().and_then(|target|target.product.clone())};
            if let Some(target)=managed.as_ref(){
                let reply=draft_request_bound(app,&binding,DraftOperation::ReadDraft, None)?;
                let record=reply.get("record").ok_or("Could not verify the selected workspace product.")?;
                if reply.get("state").and_then(|s|s.as_str())!=Some("draft"){return Err("Could not verify the selected workspace product.");}
                let observed=workspace_profiles::ProductBinding{
                    product:record.get("product").and_then(|v|v.as_str()).ok_or("Invalid product identity.")?.into(),
                    draft:record.get("draft").and_then(|v|v.as_str()).ok_or("Invalid draft identity.")?.into()};
                if target.product.is_none() && (record.get("revision").and_then(|v|v.as_u64())!=Some(0)
                    || record.get("receipt")!=Some(&serde_json::Value::Null)){return Err("A new workspace must be empty.");}
                workspace_profiles::bind_product(target,&observed)?;binding.product=Some(observed);
            }
            let status = WorkspaceStatus { phase: "owned", message: "This session is ready to use the local workspace.", incarnation: Some(incarnation), binding:Some(binding) };
            worker.status = status.clone();
            *manager = Some(worker);
            Ok(status)
        }
        OwnerReply::Joined { workspace:owner_workspace, incarnation, pid } if managed.is_none() && check(&owner_workspace, &incarnation, pid) => {
            let binding=BoundWorkspace{path:workspace.clone(),identity:frozen_identity.clone(),incarnation:incarnation.clone(),profile:profile.into(),product:None};
            Ok(WorkspaceStatus { phase: "joined", message: "Connected to the workspace already open in another session.", incarnation: Some(incarnation), binding:Some(binding) })
        }
        OwnerReply::Busy => Err("The workspace is in use but could not be reached. Try again or restart the other ProductBrain session."),
        _ => Err("The workspace engine could not prove its identity. No workspace was opened."),
    }
}

fn open_workspace_inner(app: &AppHandle) -> WorkspaceStatus {
    let state=app.state::<ProfileSelection>();
    let unavailable=|message|WorkspaceStatus{phase:"unavailable",message,incarnation:None,binding:None};
    let Ok(mut choice)=state.0.lock() else{return unavailable("Workspace selection unavailable.");};
    if choice.closed{return unavailable("Workspace session is closed.");}
    choice.frozen=true;
    let result=start_workspace(app,&choice.id,choice.target.as_ref()).unwrap_or_else(unavailable);
    if result.binding.is_some()&&choice.id!=workspace_profiles::DEFAULT {
        if let (Some(selected),Ok(data))=(choice.target.as_ref(),app.path().app_data_dir()) {
            if let Ok(target)=workspace_profiles::resolve(&data,&choice.id){
                if target.path==selected.path&&target.identity==selected.identity&&
                    result.binding.as_ref().and_then(|b|b.product.as_ref())==target.product.as_ref(){choice.target=Some(target);}
            }
        }
    }
    if let Ok(mut grant) = app.state::<DraftAccess>().0.lock() {
        *grant = result.binding.clone();
    }
    result
}

#[tauri::command]
async fn open_workspace(app: AppHandle) -> Result<WorkspaceStatus, String> {
    tauri::async_runtime::spawn_blocking(move || open_workspace_inner(&app))
        .await.map_err(|_| "Could not open the local workspace.".into())
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct DraftPeer {
    workspace: String,
    incarnation: String,
    pid: u32,
    desktop_key: String,
}

#[derive(Clone, Copy, Deserialize)]
#[serde(rename_all = "snake_case")]
enum DraftOperation {
    ReadLegacyArchiveRecord, RecheckLegacyArchive, CloseLegacyArchive,
    PublishHistoricalImport, CloseHistoricalImport, ReadHistoricalImportSource, ReadImportedHistory,
    #[serde(skip_deserializing)]
    SelectHistoricalImport,
    ReadLocalMeasurements, PrepareLocalMeasurement, RetainLocalMeasurement, ReadMeasurementCitation,
    ReadMeasurementWatch, ReviewMeasurementWatch, RetainMeasurementWatch, EvaluateMeasurementWatch, SuspendMeasurementWatch,
    #[serde(skip_deserializing)]
    SelectLegacyArchive,
    PrepareLocalArtifactDocument, CancelLocalArtifactDocument,
    #[serde(skip_deserializing)]
    SaveLocalArtifactDocument,
    InspectProjectSkill, ApplyProjectSkill, CloseProjectSkill, CloseLocalBackup,
    #[serde(skip_deserializing)]
    SelectLocalBackup,
    #[serde(skip_deserializing)]
    RestoreLocalBackup,
    #[serde(skip_deserializing)]
    SelectProjectSkillFolder,
    ReadDraft, SaveDraft, AddEvidence, ReadEvidence, ReadIngestionPolicy, ChangeIngestionPolicy, RecordHistoricalMemo, ReadHistoricalMemos, SearchEvidenceAttachments, ReadOverview, AttentionObservations, ReadAttention, ReadCurrentCorrectionDeferral, DeferCurrentCorrection, AttentionFixture, PrivateAlternativesFixture, LocalWhatIf, ExplorerFixture, DiscoverStep, DiscoverDiscard,
    InspectStagedSource, RetainStagedSource, ListRetainedSources,
    ListEvidenceLineage, ReadEvidenceLineage, RecordEvidenceLineage,
    ReadLocalConnector, AuthorizeLocalConnector, QueueLocalConnector, RunLocalConnector, RevokeLocalConnector,
    ReadProductStatements, ReadProductStatementHistory, ListProductStatementSources, PrepareProductStatement, ConfirmProductStatement, DeclineProductStatement,
    ListRelationshipContext, PrepareRelationship, ApproveRelationship, ReadRelationship, RecoverRelationshipReceipt, PrepareRelationshipView, ReadRelationshipPage, ReadRelationshipCitation,
    ListFeatures, PrepareFeature, ApproveFeature, ReadCurrentFeature, ReadFeature, RecoverFeatureReceipt, SearchFeatureApprovedPassages,
    PrepareBuildChecks, ApproveBuildChecks, ReadBuildChecks, ReadCurrentBuildChecks, ReadBuildVerificationHistory, PreviewImplementationPacket,
    PrepareBuildInvestigation, ReadBuildInvestigation, RunBuildInvestigation, CancelBuildInvestigation,
    StagePastedProposal, ReviewPastedProposal, AdoptPastedProposal,
    PrepareBaseline, ApproveBaseline, ReadBaseline, ReadLocalProductDiff, ReadProductImpact, ReadOtherSavedCases, ReadCaseAliases, ReviewCaseAlias, RecordCaseAlias, ReviewCaseAliasWithdrawal, WithdrawCaseAlias, PreviewDiffSourceCorrection, ReadCorrectionRoute, RecoverBaselineReceipt, ReadBaselineHistory, ReadHistoricalDecision,
    ReviewProtectedPassage,
    #[serde(skip_deserializing)]
    IssueEvidenceGrant,
    #[serde(skip_deserializing)]
    RevokeEvidenceGrant,
    #[serde(skip_deserializing)]
    FixtureGrantedRead,
    #[serde(skip_deserializing)]
    JobFixture,
    #[serde(skip_deserializing)]
    BehaviorFixture,
    #[serde(skip_deserializing)]
    HistoryFixture,
    HistoryLensFixture,
    #[serde(skip_deserializing)]
    RelationsFixture,
    #[serde(skip_deserializing)]
    ProvenanceFixture,
    #[serde(skip_deserializing)]
    RetrievalFixture,
    #[serde(skip_deserializing)]
    CoverageFixture,
    #[serde(skip_deserializing)]
    ContinuityFixture,
    #[serde(skip_deserializing)]
    OperationFixture,
    #[serde(skip_deserializing)]
    ContextPacketFixture,
    PrepareInvestigation,
    ReviewInvestigationDrain,
    ConfirmInvestigationDrain,
    #[serde(skip_deserializing)]
    InvestigationFixture,
    #[serde(skip_deserializing)]
    MaterialReviewFixture,
    #[serde(skip_deserializing)]
    AgentReplyFixture,
    #[serde(skip_deserializing)]
    PairedEntrancesFixture,
    #[serde(skip_deserializing)]
    BackgroundFixture,
    #[serde(skip_deserializing)]
    DiscoveryFixture,
    #[serde(skip_deserializing)]
    DiscoverPreview,
}

fn is_hex_id(s: &str) -> bool {
    s.len() == 32 && s.bytes().all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c))
}

// Foreground-only source requests. A preflight is not an in-flight worker
// cancellation receipt; check again immediately before authenticated dispatch.
// The four operations below enter only via edit_draft's spawn_blocking path.
// Other direct (including startup/main-thread) callers never rendezvous.
fn foreground_source_check(app:&AppHandle,operation:&DraftOperation)->Result<(),&'static str>{
    const REFUSED:&str="Local source checks are available only while the product window is visible.";
    if !profile_selection_allowed(app)||!matches!(operation,DraftOperation::ReadLocalConnector|
        DraftOperation::AuthorizeLocalConnector|DraftOperation::QueueLocalConnector|DraftOperation::RunLocalConnector) {
        return Ok(());
    }
    let lifecycle=app.state::<native_lifecycle::NativeLifecycle>();
    if !lifecycle.foreground_not_terminated(){return Err(REFUSED);}
    // Never block indefinitely on a window dispatcher while holding
    // DraftAccess: the main thread may be stopping this workspace. A bounded
    // observation is read-only; a late reply cannot admit a request.
    let (send,receive)=mpsc::sync_channel(1);
    let cancelled=std::sync::Arc::new(std::sync::atomic::AtomicBool::new(false));
    let expired=cancelled.clone();
    let handle=app.clone();
    app.run_on_main_thread(move || {
        if expired.load(std::sync::atomic::Ordering::Acquire){return;}
        let ready=handle.state::<native_lifecycle::NativeLifecycle>().foreground_not_terminated()
            && native_window_state(&handle)=="visible";
        let _=send.try_send(ready);
    }).map_err(|_|REFUSED)?;
    let ready=receive.recv_timeout(Duration::from_millis(250));
    cancelled.store(true,std::sync::atomic::Ordering::Release);
    if ready!=Ok(true)||!lifecycle.foreground_not_terminated(){return Err(REFUSED);}
    Ok(())
}

fn draft_request(
    app: &AppHandle, operation: DraftOperation, value: Option<serde_json::Value>,
) -> Result<serde_json::Value, &'static str> {
    const OFFLINE: &str = "The workspace is unavailable. Your unsaved edit has not been applied.";
    // There is no production owner-confirmation ceremony for these grants.
    // Only existing native, marker-gated fixture flows may reach the owner IPC.
    if matches!(operation, DraftOperation::IssueEvidenceGrant | DraftOperation::RevokeEvidenceGrant)
        && !draft_fixture_enabled(app) {
        return Err("Evidence grant management is unavailable.");
    }

    foreground_source_check(app,&operation)?;
    let state = app.state::<DraftAccess>();
    let guard = state.0.lock().map_err(|_| OFFLINE)?;
    let binding=guard.as_ref().ok_or("Open a local workspace before editing a draft.")?;
    draft_request_bound(app,binding,operation,value)
}

fn draft_request_bound(app:&AppHandle,binding:&BoundWorkspace,operation:DraftOperation,value:Option<serde_json::Value>)
    ->Result<serde_json::Value,&'static str>{
    const OFFLINE:&str="The workspace is unavailable. Your unsaved edit has not been applied.";
    const LIMIT:usize=274432;
    if binding.profile!=workspace_profiles::DEFAULT && matches!(operation,
        DraftOperation::IssueEvidenceGrant | DraftOperation::RevokeEvidenceGrant | DraftOperation::FixtureGrantedRead |
        DraftOperation::SelectProjectSkillFolder | DraftOperation::InspectProjectSkill | DraftOperation::ApplyProjectSkill | DraftOperation::CloseProjectSkill){
        return Err("Agent setup is available only in the default workspace.");
    }
    let incarnation=binding.incarnation.as_str();
    let workspace=&binding.path;
    if binding.profile!=workspace_profiles::DEFAULT && fs::canonicalize(workspace).map_err(|_|OFFLINE)?.as_path()!=workspace.as_path(){return Err(OFFLINE);}
    let ws = fs::symlink_metadata(workspace).map_err(|_| OFFLINE)?;
    let uid = unsafe { libc::geteuid() };
    if !ws.is_dir() || ws.uid() != uid || ws.mode() & 0o777 != 0o700 || format!("{:x}:{:x}",ws.dev(),ws.ino())!=binding.identity {
        return Err(OFFLINE);
    }
    let record = fs::OpenOptions::new().read(true).custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
        .open(workspace.join(".productbrain.owner.json")).map_err(|_| OFFLINE)?;
    let info = record.metadata().map_err(|_| OFFLINE)?;
    if !info.is_file() || info.uid() != uid || info.nlink() != 1 || info.mode() & 0o777 != 0o600 || info.len() > 512 {
        return Err(OFFLINE);
    }
    let mut raw = Vec::new();
    record.take(513).read_to_end(&mut raw).map_err(|_| OFFLINE)?;
    if raw.len() > 512 {
        return Err(OFFLINE);
    }
    let peer: DraftPeer = serde_json::from_slice(&raw).map_err(|_| OFFLINE)?;
    if peer.workspace != format!("{:x}:{:x}", ws.dev(), ws.ino())
        || peer.incarnation != incarnation || !is_hex_id(&peer.incarnation) || !is_hex_id(&peer.desktop_key)
    {
        return Err(OFFLINE);
    }
    let runtime = std::env::var_os("XDG_RUNTIME_DIR").map(PathBuf::from)
        .filter(|path| path.is_absolute()).ok_or(OFFLINE)?.join("productbrain");
    let run_meta = fs::symlink_metadata(&runtime).map_err(|_| OFFLINE)?;
    if !run_meta.is_dir() || run_meta.uid() != uid || run_meta.mode() & 0o777 != 0o700 {
        return Err(OFFLINE);
    }
    let mut socket = UnixStream::connect(runtime.join(format!("{}.sock", peer.incarnation))).map_err(|_| OFFLINE)?;
    let mut process: libc::ucred = unsafe { mem::zeroed() };
    let mut len = mem::size_of::<libc::ucred>() as libc::socklen_t;
    if unsafe { libc::getsockopt(
        socket.as_raw_fd(), libc::SOL_SOCKET, libc::SO_PEERCRED,
        (&mut process as *mut libc::ucred).cast(), &mut len,
    ) } != 0 || len as usize != mem::size_of::<libc::ucred>()
        || process.uid != uid || u32::try_from(process.pid).ok() != Some(peer.pid)
    {
        return Err(OFFLINE);
    }
    let limit = Some(Duration::from_secs(if matches!(operation,DraftOperation::SelectLocalBackup|DraftOperation::RestoreLocalBackup|DraftOperation::SelectHistoricalImport|DraftOperation::PublishHistoricalImport|DraftOperation::ReadHistoricalImportSource|DraftOperation::ReadImportedHistory) { 120 } else { 5 }));
    socket.set_read_timeout(limit).map_err(|_| OFFLINE)?;
    socket.set_write_timeout(limit).map_err(|_| OFFLINE)?;
    let mut random = [0u8; 16];
    getrandom::fill(&mut random).map_err(|_| OFFLINE)?;
    let nonce = random.iter().map(|b| format!("{b:02x}")).collect::<String>();
    let op = match operation {
        DraftOperation::SelectLegacyArchive => "select_legacy_archive",
        DraftOperation::SelectHistoricalImport => "select_historical_import",
        DraftOperation::PublishHistoricalImport => "publish_historical_import",
        DraftOperation::CloseHistoricalImport => "close_historical_import",
        DraftOperation::ReadHistoricalImportSource => "read_historical_import_source",
        DraftOperation::ReadImportedHistory => "read_imported_history",
        DraftOperation::PrepareLocalArtifactDocument => "prepare_local_artifact_document",
        DraftOperation::CancelLocalArtifactDocument => "cancel_local_artifact_document",
        DraftOperation::SaveLocalArtifactDocument => "save_local_artifact_document",
        DraftOperation::InspectProjectSkill => "inspect_project_skill",
        DraftOperation::ApplyProjectSkill => "apply_project_skill",
        DraftOperation::CloseProjectSkill => "close_project_skill",
        DraftOperation::SelectProjectSkillFolder => "select_project_skill_folder",
        DraftOperation::SelectLocalBackup => "select_local_backup",
        DraftOperation::RestoreLocalBackup => "restore_local_backup",
        DraftOperation::CloseLocalBackup => "close_local_backup",
        DraftOperation::ReadLegacyArchiveRecord => "read_legacy_archive_record",
        DraftOperation::RecheckLegacyArchive => "recheck_legacy_archive",
        DraftOperation::CloseLegacyArchive => "close_legacy_archive",
        DraftOperation::ReadDraft => "read_draft",
        DraftOperation::PrepareBuildChecks => "prepare_build_checks",
        DraftOperation::ApproveBuildChecks => "approve_build_checks",
        DraftOperation::ReadBuildChecks => "read_build_checks",
        DraftOperation::ReadCurrentBuildChecks => "read_current_build_checks",
        DraftOperation::ReadBuildVerificationHistory => "read_build_verification_history",
        DraftOperation::PrepareBuildInvestigation => "prepare_build_investigation",
        DraftOperation::ReadBuildInvestigation => "read_build_investigation",
        DraftOperation::RunBuildInvestigation => "run_build_investigation",
        DraftOperation::CancelBuildInvestigation => "cancel_build_investigation",
        DraftOperation::PreviewImplementationPacket => "preview_implementation_packet",
        DraftOperation::StagePastedProposal => "stage_pasted_proposal",
        DraftOperation::ReviewPastedProposal => "review_pasted_proposal",
        DraftOperation::AdoptPastedProposal => "adopt_pasted_proposal",
        DraftOperation::PrepareBaseline => "prepare_baseline",
        DraftOperation::ApproveBaseline => "approve_baseline",
        DraftOperation::ReadBaseline => "read_baseline",
        DraftOperation::ReadLocalProductDiff => "read_local_product_diff",
        DraftOperation::ReadProductImpact => "read_product_impact",
        DraftOperation::ReadOtherSavedCases => "read_other_saved_cases",
        DraftOperation::ReadProductStatements => "read_product_statements",
        DraftOperation::ReadProductStatementHistory => "read_product_statement_history",
        DraftOperation::ListProductStatementSources => "list_product_statement_sources",
        DraftOperation::PrepareProductStatement => "prepare_product_statement",
        DraftOperation::ConfirmProductStatement => "confirm_product_statement",
        DraftOperation::DeclineProductStatement => "decline_product_statement",
        DraftOperation::ListRelationshipContext => "list_relationship_context",
        DraftOperation::PrepareRelationship => "prepare_relationship",
        DraftOperation::ApproveRelationship => "approve_relationship",
        DraftOperation::ReadRelationship => "read_relationship",
        DraftOperation::RecoverRelationshipReceipt => "recover_relationship_receipt",
        DraftOperation::PrepareRelationshipView => "prepare_relationship_view",
        DraftOperation::ReadRelationshipPage => "read_relationship_page",
        DraftOperation::ReadRelationshipCitation => "read_relationship_citation",
        DraftOperation::ListFeatures => "list_features",
        DraftOperation::PrepareFeature => "prepare_feature",
        DraftOperation::ApproveFeature => "approve_feature",
        DraftOperation::ReadCurrentFeature => "read_current_feature",
        DraftOperation::SearchFeatureApprovedPassages => "search_feature_approved_passages",
        DraftOperation::ReadFeature => "read_feature",
        DraftOperation::RecoverFeatureReceipt => "recover_feature_receipt",
        DraftOperation::ReadCaseAliases => "read_case_aliases",
        DraftOperation::ReviewCaseAlias => "review_case_alias",
        DraftOperation::RecordCaseAlias => "record_case_alias",
        DraftOperation::ReviewCaseAliasWithdrawal => "review_case_alias_withdrawal",
        DraftOperation::WithdrawCaseAlias => "withdraw_case_alias",
        DraftOperation::PreviewDiffSourceCorrection => "preview_diff_source_correction",
        DraftOperation::ReadCorrectionRoute => "read_correction_route",
        DraftOperation::RecoverBaselineReceipt => "recover_baseline_receipt",
        DraftOperation::ReadBaselineHistory => "read_baseline_history",
        DraftOperation::ReadHistoricalDecision => "read_historical_decision",
        DraftOperation::SaveDraft => "save_draft",
        DraftOperation::AddEvidence => "add_evidence",
        DraftOperation::ReadEvidence => "read_evidence",
        DraftOperation::ReadIngestionPolicy => "read_ingestion_policy",
        DraftOperation::ChangeIngestionPolicy => "change_ingestion_policy",
        DraftOperation::RecordHistoricalMemo => "record_historical_memo",
        DraftOperation::ReadHistoricalMemos => "read_historical_memos",
        DraftOperation::ReadLocalMeasurements => "read_local_measurements",
        DraftOperation::PrepareLocalMeasurement => "prepare_local_measurement",
        DraftOperation::RetainLocalMeasurement => "retain_local_measurement",
        DraftOperation::ReadMeasurementCitation => "read_measurement_citation",
        DraftOperation::ReadMeasurementWatch => "read_measurement_watch",
        DraftOperation::ReviewMeasurementWatch => "review_measurement_watch",
        DraftOperation::RetainMeasurementWatch => "retain_measurement_watch",
        DraftOperation::EvaluateMeasurementWatch => "evaluate_measurement_watch",
        DraftOperation::SuspendMeasurementWatch => "suspend_measurement_watch",
        DraftOperation::SearchEvidenceAttachments => "search_evidence_attachments",
        DraftOperation::ReadOverview => "read_overview",
        DraftOperation::AttentionObservations => "attention_observations",
        DraftOperation::ReadAttention => "read_attention",
        DraftOperation::ReadCurrentCorrectionDeferral => "read_current_correction_deferral",
        DraftOperation::DeferCurrentCorrection => "defer_current_correction",
        DraftOperation::AttentionFixture => "attention_fixture",
        DraftOperation::PrivateAlternativesFixture => "private_alternatives_fixture",
        DraftOperation::LocalWhatIf => "local_what_if",
        DraftOperation::ExplorerFixture => "explorer_fixture",
        DraftOperation::ReviewProtectedPassage => "review_protected_passage",
        DraftOperation::IssueEvidenceGrant => "issue_evidence_grant",
        DraftOperation::RevokeEvidenceGrant => "revoke_evidence_grant",
        DraftOperation::FixtureGrantedRead => "granted_read",
        DraftOperation::JobFixture => "job_fixture",
        DraftOperation::BehaviorFixture => "behavior_fixture",
        DraftOperation::HistoryFixture | DraftOperation::HistoryLensFixture => "history_fixture",
        DraftOperation::RelationsFixture => "relations_fixture",
        DraftOperation::ProvenanceFixture => "provenance_fixture",
        DraftOperation::RetrievalFixture => "retrieval_fixture",
        DraftOperation::CoverageFixture => "coverage_fixture",
        DraftOperation::ContinuityFixture => "continuity_fixture",
        DraftOperation::OperationFixture => "operation_fixture",
        DraftOperation::ContextPacketFixture => "context_packet_fixture",
        DraftOperation::PrepareInvestigation => "prepare_investigation",
        DraftOperation::ReviewInvestigationDrain => "review_investigation_drain",
        DraftOperation::ConfirmInvestigationDrain => "confirm_investigation_drain",
        DraftOperation::InvestigationFixture => "investigation_fixture",
        DraftOperation::MaterialReviewFixture => "material_review_fixture",
        DraftOperation::AgentReplyFixture => "agent_reply_fixture",
        DraftOperation::PairedEntrancesFixture => "paired_entrances_fixture",
        DraftOperation::BackgroundFixture => "background_fixture",
        DraftOperation::DiscoveryFixture => "discovery_fixture",
        DraftOperation::DiscoverPreview => "discover_preview",
        DraftOperation::DiscoverStep => "discover_step",
        DraftOperation::DiscoverDiscard => "discover_discard",
        DraftOperation::InspectStagedSource => "inspect_staged_source",
        DraftOperation::RetainStagedSource => "retain_staged_source",
        DraftOperation::ListRetainedSources => "list_retained_sources",
        DraftOperation::ListEvidenceLineage => "list_evidence_lineage",
        DraftOperation::ReadEvidenceLineage => "read_evidence_lineage",
        DraftOperation::RecordEvidenceLineage => "record_evidence_lineage",
        DraftOperation::ReadLocalConnector => "read_local_connector",
        DraftOperation::AuthorizeLocalConnector => "authorize_local_connector",
        DraftOperation::QueueLocalConnector => "queue_local_connector",
        DraftOperation::RunLocalConnector => "run_local_connector",
        DraftOperation::RevokeLocalConnector => "revoke_local_connector",
    };
    let mut packet = serde_json::json!({"version":1, "workspace":peer.workspace, "incarnation":peer.incarnation,
        "operation":op, "nonce":nonce, "value":value});
    if !matches!(operation, DraftOperation::FixtureGrantedRead) {
        packet["key"] = serde_json::Value::String(peer.desktop_key);
    }
    let mut body = serde_json::to_vec(&packet).map_err(|_| OFFLINE)?;
    if body.len() >= LIMIT {
        return Err("The draft is too large to save in this workspace.");
    }
    body.push(b'\n');
    foreground_source_check(app,&operation)?;
    socket.write_all(&body).map_err(|_| OFFLINE)?;
    let mut body = Vec::new();
    BufReader::new(socket.take((LIMIT + 1) as u64)).read_until(b'\n', &mut body).map_err(|_| OFFLINE)?;
    if body.len() > LIMIT || body.last() != Some(&b'\n') {
        return Err(OFFLINE);
    }
    let reply: serde_json::Value = serde_json::from_slice(&body).map_err(|_| OFFLINE)?;
    if reply.get("version").and_then(|v| v.as_u64()) != Some(1)
        || reply.get("workspace").and_then(|v| v.as_str()) != Some(peer.workspace.as_str())
        || reply.get("incarnation").and_then(|v| v.as_str()) != Some(incarnation)
        || reply.get("nonce").and_then(|v| v.as_str()) != Some(nonce.as_str())
        || reply.get("operation").and_then(|v| v.as_str()) != Some(format!("{op}_result").as_str())
    {
        return Err(OFFLINE);
    }
    let current=fs::symlink_metadata(workspace).map_err(|_|OFFLINE)?;
    if !current.is_dir()||format!("{:x}:{:x}",current.dev(),current.ino())!=binding.identity{return Err(OFFLINE);}
    let value=reply.get("value").cloned().ok_or(OFFLINE)?;
    if matches!(operation,DraftOperation::ReadDraft)&&value.get("state").and_then(|v|v.as_str())==Some("draft"){
        if let Some(product)=binding.product.as_ref(){
            let record=value.get("record").ok_or(OFFLINE)?;
            if record.get("product").and_then(|v|v.as_str())!=Some(product.product.as_str())
                || record.get("draft").and_then(|v|v.as_str())!=Some(product.draft.as_str()){return Err(OFFLINE);}
        }
    }
    Ok(value)
}

#[tauri::command]
async fn edit_draft(
    app: AppHandle, operation: DraftOperation, value: Option<serde_json::Value>,
) -> Result<serde_json::Value, String> {
    if matches!(operation, DraftOperation::HistoryLensFixture)
        && (!history_lens_fixture_allowed(&app)
            || !value.as_ref().is_some_and(|payload| payload.is_object())) {
        return Ok(serde_json::json!({"state":"unavailable"}));
    }
    if matches!(operation, DraftOperation::PrivateAlternativesFixture) && !what_if_fixture_allowed(&app) {
        return Ok(serde_json::json!({"state":"unavailable"}));
    }
    if matches!(operation, DraftOperation::AttentionFixture) && !attention_home_fixture_allowed(&app) {
        return Ok(serde_json::json!({"state":"unavailable"}));
    }
    if matches!(operation, DraftOperation::ExplorerFixture)
        && (app.state::<LaunchState>().draft_smoke != "overview" || !draft_fixture_enabled(&app)
            || !matches!(value.as_ref().and_then(|v| v.get("kind")).and_then(|v| v.as_str()),
                Some("search" | "exact")))
    {
        return Ok(serde_json::json!({"state":"unavailable"}));
    }
    tauri::async_runtime::spawn_blocking(move || draft_request(&app, operation, value).map_err(String::from))
        .await.map_err(|_| "Draft operation could not finish.".to_string())?
}

fn history_lens_fixture_allowed(app: &AppHandle) -> bool {
    let state = app.state::<LaunchState>();
    state.draft_smoke == "history-lens-ui" && draft_fixture_enabled(app)
        && matches!(state.result, Launch::Ready { .. })
}

#[tauri::command]
async fn history_lens_probe(app: AppHandle) -> bool {
    if !history_lens_fixture_allowed(&app) { return false; }
    tauri::async_runtime::spawn_blocking(move || open_workspace_inner(&app).phase == "owned")
        .await.unwrap_or(false)
}

#[tauri::command]
fn history_lens_observed(app: AppHandle, result: serde_json::Value) {
    if !history_lens_fixture_allowed(&app) { return; }
    let flags = ["ownerScope","recipient","earlier","separate","exactBytes","restored","current",
                 "hidden","preserved","fallbackExact","back"];
    let verified = result.get("verified").and_then(|v|v.as_bool()) == Some(true)
        && flags.iter().all(|key| result.get(*key).and_then(|v|v.as_bool()) == Some(true));
    let step = match result.get("step").and_then(|v|v.as_str()) {
        Some(value @ ("scope-owner-read" | "scope-owner-shape" | "scope-lens-ready" | "scope-lens-error" | "scope-rail"
            | "scope-selection" | "previous" | "recorded-cutoff" | "exact-source-input" | "exact-source-revision" | "exact-source-panel" | "exact-source-focus"
            | "original-source-return" | "exact-source-return" | "exact-source-now" | "denied-revision" | "fallback-switch" | "fallback-owner-state" | "fallback-exact-input" | "fallback-exact-read" | "fallback-return-focus" | "fallback")) => value,
        _ => "unknown",
    };
    let assertions: serde_json::Map<String, serde_json::Value> = flags.iter()
        .map(|key| ((*key).to_owned(), serde_json::Value::Bool(result.get(*key).and_then(|v| v.as_bool()) == Some(true))))
        .collect();
    let marker = serde_json::json!({"state":"history_lens_ui","verified":verified,"step":step,"assertions":assertions});
    println!("PRODUCTBRAIN_DRAFT {marker}");
    let _ = std::io::stdout().flush();
    stop_workspace(&app);
    app.exit(if verified {0} else {1});
}

fn what_if_fixture_allowed(app: &AppHandle) -> bool {
    app.state::<LaunchState>().draft_smoke == "what-if-ui" && draft_fixture_enabled(app)
}

#[tauri::command]
fn what_if_observed(app: AppHandle, step: String, ok: bool) {
    if !what_if_fixture_allowed(&app) { return; }
    let phase = match step.as_str() {
        "initial" | "expiry" | "preview" | "export" | "discard" | "exception" => step.as_str(),
        _ => "unknown",
    };
    println!("PRODUCTBRAIN_DRAFT {}", serde_json::json!({"state":"what_if_ui","verified":ok,"step":phase}));
    let _ = std::io::stdout().flush();
    stop_workspace(&app);
    app.exit(if ok { 0 } else { 1 });
}

fn attention_home_fixture_allowed(app: &AppHandle) -> bool {
    app.state::<LaunchState>().draft_smoke == "attention-home-ui" && draft_fixture_enabled(app)
}

#[tauri::command]
fn attention_home_observed(app: AppHandle, ok: bool, step: String) {
    if !attention_home_fixture_allowed(&app) { return; }
    let stage = match step.as_str() {
        "groups" | "citation" | "defer" | "repeat" | "wake" | "deferral-history" | "fallback" | "exception" => step.as_str(),
        _ => "unknown",
    };
    println!("PRODUCTBRAIN_DRAFT {}", serde_json::json!({"state":"attention_home_ui","verified":ok,"step":stage}));
    let _ = std::io::stdout().flush();
    stop_workspace(&app);
    app.exit(if ok { 0 } else { 1 });
}

fn fixed_comparison_enabled(app: &AppHandle) -> bool {
    let launch = app.state::<LaunchState>();
    draft_fixture_enabled(app) && launch.draft_smoke == "fixed-comparison-ui"
        && matches!(launch.result, Launch::Ready { .. })
}

#[tauri::command]
fn fixed_comparison_probe(app: AppHandle) -> bool {
    fixed_comparison_enabled(&app)
}

#[tauri::command]
fn fixed_comparison_compact(app: AppHandle) -> bool {
    if !fixed_comparison_enabled(&app) { return false; }
    app.get_webview_window("main")
        .is_some_and(|window| window.set_size(tauri::LogicalSize::new(390.0, 560.0)).is_ok())
}

#[tauri::command]
fn fixed_comparison_observed(app: AppHandle, result: serde_json::Value) {
    if !fixed_comparison_enabled(&app) { return; }
    let mut report = serde_json::Map::new();
    for key in ["wide", "typed", "parity", "protections", "selection", "keyboard",
                "exactSource", "compact", "expiry", "readOnly"] {
        let flag = result.get(key).and_then(|value| value.as_bool()) == Some(true);
        report.insert(key.to_owned(), serde_json::Value::Bool(flag));
    }
    let verified = report.values().all(|flag| flag.as_bool() == Some(true));
    let marker = serde_json::json!({"state":"fixed_comparison_ui","verified":verified,"report":report});
    println!("PRODUCTBRAIN_DRAFT {marker}");
    let _ = std::io::stdout().flush();
    app.exit(if verified {0} else {1});
}

fn adaptive_catalog_enabled(app: &AppHandle) -> bool {
    let state = app.state::<LaunchState>();
    state.draft_smoke == "adaptive-catalog-ui" && draft_fixture_enabled(app)
        && matches!(state.result, Launch::Ready { .. })
}

#[tauri::command]
fn adaptive_catalog_probe(app: AppHandle) -> bool {
    adaptive_catalog_enabled(&app)
}

#[tauri::command]
fn adaptive_catalog_observed(app: AppHandle, result: serde_json::Value) {
    if !adaptive_catalog_enabled(&app) { return; }
    let flags = ["catalog","compact","allowed","escaped","fixedPosition","authored",
                 "denied","rejected","stale","fixedFallback","keyboard"];
    let report = flags.into_iter().map(|key| (key.to_owned(),
        serde_json::Value::Bool(result.get(key).and_then(|value| value.as_bool()) == Some(true))))
        .collect::<serde_json::Map<_,_>>();
    let step = match result.get("step").and_then(|value| value.as_str()) {
        Some(known @ ("compact-launch" | "allowed" | "unapproved" | "unsafe" | "stale" | "rollback" | "keyboard-return")) => known,
        _ => "unknown",
    };
    let verified = result.get("verified").and_then(|value| value.as_bool()) == Some(true)
        && report.values().all(|value| value.as_bool() == Some(true));
    println!("PRODUCTBRAIN_DRAFT {}", serde_json::json!({"state":"adaptive_catalog_ui","verified":verified,
        "step":step,"report":report}));
    let _ = std::io::stdout().flush();
    app.exit(if verified { 0 } else { 1 });
}

fn opportunity_comparison_enabled(app: &AppHandle) -> bool {
    let launch = app.state::<LaunchState>();
    draft_fixture_enabled(app) && launch.draft_smoke == "opportunity-comparison-ui"
        && matches!(launch.result, Launch::Ready { .. })
}

#[tauri::command]
fn opportunity_comparison_probe(app: AppHandle) -> bool {
    opportunity_comparison_enabled(&app)
}

#[tauri::command]
fn opportunity_comparison_compact(app: AppHandle) -> bool {
    if !opportunity_comparison_enabled(&app) { return false; }
    app.get_webview_window("main")
        .is_some_and(|window| window.set_size(tauri::LogicalSize::new(390.0, 560.0)).is_ok())
}

#[tauri::command]
fn opportunity_comparison_observed(app: AppHandle, result: serde_json::Value) {
    if !opportunity_comparison_enabled(&app) { return; }
    let mut report = serde_json::Map::new();
    for key in ["wide", "unknownEffort", "distinctBasis", "noPriority", "noFabrication", "citedBrief",
                "scope", "threshold", "missingThreshold", "focus", "mobile", "returnFocus"] {
        let flag = result.get(key).and_then(|value| value.as_bool()) == Some(true);
        report.insert(key.to_owned(), serde_json::Value::Bool(flag));
    }
    let verified = report.values().all(|flag| flag.as_bool() == Some(true));
    let marker = serde_json::json!({"state":"opportunity_comparison_ui","verified":verified,"report":report});
    println!("PRODUCTBRAIN_DRAFT {marker}");
    let _ = std::io::stdout().flush();
    app.exit(if verified {0} else {1});
}

fn relationship_graph_enabled(app: &AppHandle) -> bool {
    let launch = app.state::<LaunchState>();
    draft_fixture_enabled(app) && launch.draft_smoke == "relationship-graph-ui"
        && matches!(launch.result, Launch::Ready { .. })
}

#[tauri::command]
async fn relationship_graph_fixture(app: AppHandle) -> Result<serde_json::Value, &'static str> {
    const FAIL: &str = "The relationship graph fixture is unavailable.";
    if !relationship_graph_enabled(&app) { return Err(FAIL); }
    let resource = app.path().resolve(RESOURCE, BaseDirectory::Resource).map_err(|_| FAIL)?;
    tauri::async_runtime::spawn_blocking(move || {
        const LIMIT: u64 = 16 * 1024;
        let (private, executable) = stage_engine(&resource)?;
        let mut child = Command::new(executable).arg("--dependency-graph-fixture")
            .current_dir(private.path()).process_group(0)
            .env_clear().env("TMPDIR", private.path()).env("PB_DEPENDENCY_GRAPH_FIXTURE", "1")
            .stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null())
            .spawn().map_err(|_| FAIL)?;
        let output = child.stdout.take().ok_or(FAIL)?;
        let (tx, rx) = mpsc::sync_channel(1);
        std::thread::spawn(move || {
            let mut bytes = Vec::new();
            let read = output.take(LIMIT + 1).read_to_end(&mut bytes);
            let _ = tx.send((read, bytes));
        });
        let deadline = Instant::now() + Duration::from_secs(10);
        loop {
            match child.try_wait() {
                Ok(Some(status)) if status.success() => break,
                Ok(Some(_)) => return Err(FAIL),
                Ok(None) if Instant::now() < deadline => std::thread::sleep(Duration::from_millis(25)),
                _ => {
                    unsafe { libc::kill(-(child.id() as libc::pid_t), libc::SIGKILL); }
                    let _ = child.kill();
                    let _ = child.wait();
                    return Err(FAIL);
                }
            }
        }
        let (read, bytes) = rx.recv_timeout(Duration::from_secs(1)).map_err(|_| FAIL)?;
        if read.is_err() || bytes.len() as u64 > LIMIT { return Err(FAIL); }
        let result: serde_json::Value = serde_json::from_slice(&bytes).map_err(|_| FAIL)?;
        if result.get("state").and_then(|value| value.as_str()) != Some("dependency_graph_replay") {
            return Err(FAIL);
        }
        Ok(result)
    }).await.map_err(|_| FAIL)?
}

#[tauri::command]
fn relationship_graph_resize(app: AppHandle, compact: bool) -> bool {
    if !relationship_graph_enabled(&app) { return false; }
    let (width, height) = if compact { (390.0, 560.0) } else { (1280.0, 700.0) };
    app.get_webview_window("main")
        .is_some_and(|window| window.set_size(tauri::LogicalSize::new(width, height)).is_ok())
}

#[tauri::command]
fn relationship_graph_observed(app: AppHandle, result: serde_json::Value) {
    if !relationship_graph_enabled(&app) { return; }
    let mut report = serde_json::Map::new();
    for key in ["engine", "ordered", "exactSource", "focus", "expanded", "graphParity", "compact", "fallback", "returnFocus"] {
        let flag = result.get(key).and_then(|value| value.as_bool()) == Some(true);
        report.insert(key.to_owned(), serde_json::Value::Bool(flag));
    }
    let verified = report.values().all(|flag| flag.as_bool() == Some(true));
    let marker = serde_json::json!({"state":"relationship_graph_ui","verified":verified,"report":report});
    println!("PRODUCTBRAIN_DRAFT {marker}");
    let _ = std::io::stdout().flush();
    app.exit(if verified {0} else {1});
}

#[tauri::command]
fn artifact_release_probe(app: AppHandle) -> bool {
    let state = app.state::<LaunchState>();
    state.draft_smoke == "artifact-release-ui" && matches!(state.result, Launch::Ready { .. })
        && draft_fixture_enabled(&app)
}

#[tauri::command]
fn artifact_release_observed(app: AppHandle, result: serde_json::Value, step: String) {
    if !artifact_release_probe(app.clone()) { return; }
    let mut report = serde_json::Map::new();
    for key in ["review", "localOnly", "noTransport", "receipt", "recipient", "digest", "uncertain", "focus"] {
        report.insert(key.to_owned(), serde_json::Value::Bool(result.get(key).and_then(|v|v.as_bool()) == Some(true)));
    }
    let verified = report.values().all(|flag| flag.as_bool() == Some(true));
    let phase = match step.as_str() {
        "fixture-preparation" | "open" | "review" | "local-preparation" | "synthetic-receipt" |
        "changed-recipient" | "changed-digest" | "uncertain" | "return-focus" | "done" => step.as_str(),
        _ => "unknown",
    };
    let marker = serde_json::json!({"state":"artifact_release_ui","verified":verified,"step":phase,"report":report});
    println!("PRODUCTBRAIN_DRAFT {marker}");
    let _ = std::io::stdout().flush();
    app.exit(if verified {0} else {1});
}

#[tauri::command]
fn artifact_studio_probe(app: AppHandle) -> bool {
    let state = app.state::<LaunchState>();
    state.draft_smoke == "artifact-studio-ui" && matches!(state.result, Launch::Ready { .. })
        && draft_fixture_enabled(&app)
}

#[tauri::command]
fn artifact_studio_observed(app: AppHandle, result: serde_json::Value, step: String) {
    if !artifact_studio_probe(app.clone()) { return; }
    let mut report = serde_json::Map::new();
    for key in ["qaExact", "selectText", "invalidated", "redacted", "protected", "noEffect", "blocked", "returnFocus"] {
        report.insert(key.to_owned(), serde_json::Value::Bool(result.get(key).and_then(|v|v.as_bool()) == Some(true)));
    }
    let verified = report.values().all(|flag| flag.as_bool() == Some(true));
    let phase = match step.as_str() {
        "setup" | "qa-preview" | "qa-focus" | "select-text" | "invalidate" | "investor-preview" |
        "recipient-denied" | "return-focus" | "done" => step.as_str(),
        _ => "unknown",
    };
    let marker = serde_json::json!({"state":"artifact_studio_ui","verified":verified,"step":phase,"report":report});
    println!("PRODUCTBRAIN_DRAFT {marker}");
    let _ = std::io::stdout().flush();
    app.exit(if verified {0} else {1});
}

#[tauri::command]
async fn claim_conflict_fixture(app: AppHandle) -> Result<serde_json::Value, &'static str> {
    let state = app.state::<LaunchState>();
    if !draft_fixture_enabled(&app) || !matches!(state.result, Launch::Ready { .. }) ||
        state.draft_smoke != "claim-conflict-ui" {
        return Err("This comparison fixture is unavailable.");
    }
    let resource = app.path().resolve(RESOURCE, BaseDirectory::Resource)
        .map_err(|_| "The comparison fixture is unavailable.")?;
    tauri::async_runtime::spawn_blocking(move || {
        const LIMIT: u64 = 64 * 1024;
        let (private, executable) = stage_engine(&resource)?;
        const FAIL: &str = "The comparison fixture is unavailable.";
        let mut child = Command::new(executable).arg("--claim-conflict-fixture")
            .current_dir(private.path()).process_group(0)
            .env_clear().env("TMPDIR", private.path()).env("PB_CLAIM_CONFLICT_FIXTURE", "1")
            .stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null())
            .spawn().map_err(|_| FAIL)?;
        let output = child.stdout.take().ok_or(FAIL)?;
        let (tx, rx) = mpsc::sync_channel(1);
        std::thread::spawn(move || {
            let mut bytes = Vec::new();
            let read = output.take(LIMIT + 1).read_to_end(&mut bytes);
            let _ = tx.send((read, bytes));
        });
        let deadline = Instant::now() + Duration::from_secs(10);
        loop {
            match child.try_wait() {
                Ok(Some(status)) if status.success() => break,
                Ok(Some(_)) => return Err(FAIL),
                Ok(None) if Instant::now() < deadline => std::thread::sleep(Duration::from_millis(25)),
                _ => {
                    unsafe { libc::kill(-(child.id() as libc::pid_t), libc::SIGKILL); }
                    let _ = child.kill();
                    let _ = child.wait();
                    return Err(FAIL);
                }
            }
        }
        let (read, bytes) = rx.recv_timeout(Duration::from_secs(1)).map_err(|_| FAIL)?;
        if read.is_err() || bytes.len() as u64 > LIMIT { return Err(FAIL); }
        let payload: serde_json::Value = serde_json::from_slice(&bytes)
            .map_err(|_| "The comparison fixture is unavailable.")?;
        if payload.get("state").and_then(|value| value.as_str()) != Some("claim_conflict_fixture") {
            return Err("The comparison fixture is unavailable.");
        }
        Ok(payload)
    }).await.map_err(|_| "The comparison fixture is unavailable.")?
}

#[tauri::command]
fn claim_conflict_observed(app: AppHandle, result: serde_json::Value) {
    if !draft_fixture_enabled(&app) || app.state::<LaunchState>().draft_smoke != "claim-conflict-ui" { return; }
    let mut report = serde_json::Map::new();
    for key in ["originals", "sharedOrigin", "previewOnly", "focus", "disjoint", "unresolved", "same", "fallback", "denied"] {
        report.insert(key.to_owned(), serde_json::Value::Bool(result.get(key).and_then(|v|v.as_bool()) == Some(true)));
    }
    let verified = report.values().all(|flag| flag.as_bool() == Some(true));
    let marker = serde_json::json!({"state":"claim_conflict_ui","verified":verified,"report":report});
    println!("PRODUCTBRAIN_DRAFT {marker}");
    let _ = std::io::stdout().flush();
    app.exit(if verified {0} else {1});
}

#[tauri::command]
fn review_lifecycle_fixture(app: AppHandle) -> bool {
    let state = app.state::<LaunchState>();
    state.draft_smoke == "review-lifecycle-ui" && matches!(state.result, Launch::Ready { .. }) && draft_fixture_enabled(&app)
}

#[tauri::command]
fn review_lifecycle_observed(app: AppHandle, step: String, ok: bool) {
    if !review_lifecycle_fixture(app.clone()) { return; }
    let step = match step.as_str() {
        "choice" | "interrupt" | "stale" | "submit" | "loss" | "rehydration" | "lookup" | "exception" => step.as_str(),
        _ => "unknown",
    };
    println!("PRODUCTBRAIN_DRAFT {}", serde_json::json!({"state":"review_lifecycle_ui","verified":ok,"step":step}));
    let _ = std::io::stdout().flush();
    app.exit(if ok { 0 } else { 1 });
}

#[tauri::command]
async fn signature_review_fixture(app: AppHandle) -> Result<serde_json::Value, &'static str> {
    let state = app.state::<LaunchState>();
    if !draft_fixture_enabled(&app) || !matches!(state.result, Launch::Ready { .. }) ||
        !matches!(state.draft_smoke, "signature-review-ui" | "signature-review-compact-ui") {
        return Err("This comparison fixture is unavailable.");
    }
    let compact = state.draft_smoke == "signature-review-compact-ui";
    let resource = app.path().resolve(RESOURCE, BaseDirectory::Resource)
        .map_err(|_| "The comparison fixture is unavailable.")?;
    tauri::async_runtime::spawn_blocking(move || {
        const LIMIT: u64 = 64 * 1024;
        let (private, executable) = stage_engine(&resource)?;
        let mut child = Command::new(executable).arg("--signature-review-fixture")
            .current_dir(private.path()).env_clear().env("TMPDIR", private.path())
            .env("PB_SIGNATURE_FIXTURE", "1")
            .stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null())
            .spawn().map_err(|_| "The comparison fixture is unavailable.")?;
        let mut bytes = Vec::new();
        let read = child.stdout.take()
            .map(|out| out.take(LIMIT + 1).read_to_end(&mut bytes));
        if !matches!(read, Some(Ok(_))) || bytes.len() as u64 > LIMIT {
            let _ = child.kill();
            let _ = child.wait();
            return Err("The comparison fixture is unavailable.");
        }
        if !child.wait().ok().is_some_and(|status| status.success()) {
            return Err("The comparison fixture is unavailable.");
        }
        let mut payload: serde_json::Value = serde_json::from_slice(&bytes)
            .map_err(|_| "The comparison fixture is unavailable.")?;
        if payload.get("state").and_then(|value| value.as_str()) != Some("signature_fixture") {
            return Err("The comparison fixture is unavailable.");
        }
        payload["compact"] = serde_json::Value::Bool(compact);
        Ok(payload)
    }).await.map_err(|_| "The comparison fixture is unavailable.")?
}

#[tauri::command]
fn signature_review_observed(app: AppHandle, result: serde_json::Value) {
    if !draft_fixture_enabled(&app) || !matches!(app.state::<LaunchState>().draft_smoke,
        "signature-review-ui" | "signature-review-compact-ui") { return; }
    let compact = app.state::<LaunchState>().draft_smoke == "signature-review-compact-ui";
    let mut report = serde_json::Map::new();
    for key in ["fourCases", "layout", "protections", "exactOriginal", "evidenceFocus", "stalePreview",
        "selectionUnapproved", "fixedFallback", "callerFocus"] {
        report.insert(key.to_owned(), serde_json::Value::Bool(result.get(key).and_then(|v|v.as_bool()) == Some(true)));
    }
    let verified = report.values().all(|flag| flag.as_bool() == Some(true));
    let marker = serde_json::json!({"state":"signature_review_ui","compact":compact,"verified":verified,"report":report});
    println!("PRODUCTBRAIN_DRAFT {marker}");
    let _ = std::io::stdout().flush();
    app.exit(if verified {0} else {1});
}

#[tauri::command]
fn workspace_settings_probe(app: AppHandle) -> bool {
    app.state::<LaunchState>().draft_smoke == "workspace-settings-ui" && draft_fixture_enabled(&app)
}

#[tauri::command]
fn workspace_settings_observed(app: AppHandle, result: serde_json::Value) {
    if !workspace_settings_probe(app.clone()) { return; }
    let mut report = serde_json::Map::new();
    for key in ["verified", "expired", "revoked", "backgroundOff", "denialSafe", "retrySafe", "redacted", "focus", "localDraft"] {
        let flag = result.get(key).and_then(|value| value.as_bool()) == Some(true);
        report.insert(key.to_owned(), serde_json::Value::Bool(flag));
    }
    let passed = report.values().all(|value| value.as_bool() == Some(true));
    let marker = serde_json::json!({"state":"workspace_settings_ui","report":report});
    println!("PRODUCTBRAIN_DRAFT {marker}");
    let _ = std::io::stdout().flush();
    app.exit(if passed {0} else {1});
}

#[tauri::command]
fn feature_detail_probe(app: AppHandle) -> bool {
    app.state::<LaunchState>().draft_smoke == "feature-detail-ui" && draft_fixture_enabled(&app)
}

#[tauri::command]
fn feature_detail_observed(app: AppHandle, result: serde_json::Value) {
    if !feature_detail_probe(app.clone()) { return; }
    let mut report = serde_json::Map::new();
    for key in ["verified", "unchangedGuard", "originals", "deniedHidden", "missingSafe", "readOnly"] {
        let flag = result.get(key).and_then(|value| value.as_bool()) == Some(true);
        report.insert(key.to_owned(), serde_json::Value::Bool(flag));
    }
    let passed = report.values().all(|value| value.as_bool() == Some(true));
    let marker = serde_json::json!({"state":"feature_detail_ui","report":report});
    println!("PRODUCTBRAIN_DRAFT {marker}");
    let _ = std::io::stdout().flush();
    app.exit(if passed {0} else {1});
}

#[tauri::command]
fn product_explorer_probe(app: AppHandle) -> bool {
    app.state::<LaunchState>().draft_smoke == "product-explorer-ui" && draft_fixture_enabled(&app)
}

#[tauri::command]
fn product_explorer_observed(app: AppHandle, result: serde_json::Value) {
    if !product_explorer_probe(app.clone()) { return; }
    let passed = ["verified", "sparseSafe", "scoped", "focus", "rebase"].iter().all(|key|
        result.get(*key).and_then(|value| value.as_bool()) == Some(true));
    let marker = serde_json::json!({"state":"product_explorer_ui","report":result});
    println!("PRODUCTBRAIN_DRAFT {marker}");
    let _ = std::io::stdout().flush();
    app.exit(if passed {0} else {1});
}

#[tauri::command]
fn search_probe(app: AppHandle) -> bool {
    app.state::<LaunchState>().draft_smoke == "command-search-ui" && draft_fixture_enabled(&app)
}

#[tauri::command]
fn search_observed(app: AppHandle, ok: bool, step: String) {
    if !search_probe(app.clone()) { return; }
    let stage = match step.as_str() {
        "shortcut" | "ambiguous" | "return" | "fallback" | "revoke" => step.as_str(),
        _ => "unknown",
    };
    println!("PRODUCTBRAIN_DRAFT {}", serde_json::json!({"state":"command_search_ui","verified":ok,"step":stage}));
    let _ = std::io::stdout().flush();
    app.exit(if ok {0} else {1});
}

fn qualification_phase(app: &AppHandle) -> Option<&'static str> {
    if !draft_fixture_enabled(app) { return None; }
    match app.state::<LaunchState>().draft_smoke {
        "workspace-qualification" => Some("first"),
        "workspace-qualification-reopen" => Some("reopen"),
        _ => None,
    }
}

#[tauri::command]
fn workspace_qualification_probe(app: AppHandle) -> serde_json::Value {
    let phase = qualification_phase(&app);
    let millis = phase.map(|_| app.state::<LaunchState>().native_ready_ms).unwrap_or(0);
    serde_json::json!({"phase":phase,"nativeReadyMs":millis})
}

#[tauri::command]
fn workspace_qualification_compact(app: AppHandle) -> bool {
    if qualification_phase(&app) != Some("first") { return false; }
    app.get_webview_window("main").is_some_and(|window|
        window.set_size(tauri::LogicalSize::new(390.0, 520.0)).is_ok())
}

#[tauri::command]
fn workspace_qualification_observed(app: AppHandle, result: serde_json::Value) {
    let Some(phase) = qualification_phase(&app) else { return; };
    let keys: &[&str] = if phase == "first" {
        &["home", "newProduct", "undecided", "unsaved", "product", "settings", "evidence",
            "exactSource", "returned", "compactReachable", "saved"]
    } else { &["home", "reopened"] };
    let verified = result.get("verified").and_then(|v| v.as_bool()) == Some(true)
        && keys.iter().all(|key| result.pointer(&format!("/observations/{key}")).and_then(|v| v.as_bool()) == Some(true))
        && ["nativeReadyMs", "rendererReadyMs", "draftReadyMs"].iter()
            .all(|key| result.pointer(&format!("/times/{key}")).and_then(|v| v.as_u64()).is_some());
    let marker = serde_json::json!({"state":"workspace_qualification","phase":phase,"result":result,"verified":verified});
    println!("PRODUCTBRAIN_DRAFT {marker}");
    let _ = std::io::stdout().flush();
    stop_workspace(&app);
    app.exit(if verified {0} else {1});
}

#[tauri::command]
fn read_first_canvas_probe(app: AppHandle) -> bool {
    app.state::<LaunchState>().draft_smoke == "read-first-canvas-ui" && draft_fixture_enabled(&app)
}

#[tauri::command]
fn read_first_canvas_observed(app: AppHandle, ok: bool, step: String) {
    if !read_first_canvas_probe(app.clone()) { return; }
    let stage = match step.as_str() {
        "read-first" | "focus" | "blur" | "recovery" | "save" | "cancel" | "reopen" | "exception" => step.as_str(),
        _ => "unknown",
    };
    println!("PRODUCTBRAIN_DRAFT {}", serde_json::json!({"state":"read_first_canvas_ui","verified":ok,"step":stage}));
    let _ = std::io::stdout().flush();
    stop_workspace(&app);
    app.exit(if ok { 0 } else { 1 });
}

#[tauri::command]
fn workspace_nav_probe(app: AppHandle) -> bool {
    app.state::<LaunchState>().draft_smoke == "workspace-nav-ui" && draft_fixture_enabled(&app)
}

#[tauri::command]
fn workspace_nav_observed(app: AppHandle, ok: bool, step: String) {
    if !workspace_nav_probe(app.clone()) { return; }
    let stage = match step.as_str() {
        "fixture" | "buffer" | "scope" | "return" | "measurement" => step.as_str(),
        _ => "unknown",
    };
    println!("PRODUCTBRAIN_DRAFT {}", serde_json::json!({"state":"workspace_nav_ui", "verified":ok, "step":stage}));
    let _ = std::io::stdout().flush();
    stop_workspace(&app);
    app.exit(if ok { 0 } else { 1 });
}

#[tauri::command]
async fn material_review_probe(app: AppHandle, value: serde_json::Value) -> Result<serde_json::Value, String> {
    if app.state::<LaunchState>().draft_smoke != "material-review-ui" || !draft_fixture_enabled(&app) {
        return Ok(serde_json::json!({"state":"unavailable"}));
    }
    tauri::async_runtime::spawn_blocking(move || draft_request(&app, DraftOperation::MaterialReviewFixture, Some(value)).map_err(String::from))
        .await.map_err(|_| "Fixture could not finish.".to_string())?
}

#[tauri::command]
fn material_review_observed(app: AppHandle, ok: bool, step: String) {
    if app.state::<LaunchState>().draft_smoke != "material-review-ui" || !draft_fixture_enabled(&app) {
        return;
    }
    let stage = match step.as_str() {
        "initial" | "leave-open" | "stale" | "approve" | "recover" => step.as_str(),
        _ => "unknown",
    };
    println!("PRODUCTBRAIN_DRAFT {}", serde_json::json!({"state":"material_review_ui", "verified":ok, "step":stage}));
    let _ = std::io::stdout().flush();
    stop_workspace(&app);
    app.exit(if ok {0} else {1});
}

#[tauri::command]
fn investigation_observed(app: AppHandle, ok: Option<bool>, step: String, case_id: Option<String>) -> bool {
    if app.state::<LaunchState>().draft_smoke != "investigation-ui" || !draft_fixture_enabled(&app) {
        return false;
    }
    let Some(ok) = ok else {
        if step == "start" {
            println!("PRODUCTBRAIN_INVESTIGATION test-started");
            let _ = std::io::stdout().flush();
            return true;
        }
        return false;
    };
    let stage = match step.as_str() {
        "open-workspace" | "prepare" | "preview" | "select" | "restore-focus" | "reopen-identical" => step.as_str(),
        _ => "unknown",
    };
    let case = case_id.filter(|id| is_hex_id(id));
    println!("PRODUCTBRAIN_DRAFT {}", serde_json::json!({"state":"investigation_ui", "verified":ok, "step":stage, "case":case}));
    let _ = std::io::stdout().flush();
    stop_workspace(&app);
    app.exit(if ok {0} else {1});
    true
}

fn external_profile_folder(app:&AppHandle,path:&Path,include_ancestors:bool)->bool {
    let Ok(data)=app.path().app_data_dir() else{return false;};
    let Ok(data)=fs::canonicalize(data) else{return false;};
    let Ok(candidate)=fs::canonicalize(path) else{return false;};
    !candidate.starts_with(&data)&&(!include_ancestors||!data.starts_with(&candidate))
}

#[tauri::command]
async fn choose_discovery_folder(app: AppHandle) -> Result<serde_json::Value, String> {
    let (send, receive) = mpsc::sync_channel(1);
    let chooser_app = app.clone();
    app.run_on_main_thread(move || {
        // Use an in-process GTK file chooser with actual dialog action widgets
        // and a transient owner. Native wrappers may replace or omit custom
        // action buttons from the accessibility tree. Renderer input still
        // cannot supply a path, and only explicit Accept can authorize preview.
        let Some(parent) = chooser_app.get_webview_window("main")
            .and_then(|window| window.gtk_window().ok()) else {
            let _ = send.send(None);
            return;
        };
        let dialog = gtk::FileChooserDialog::with_buttons(
            Some("Choose a folder with product notes"), Some(&parent),
            gtk::FileChooserAction::SelectFolder,
            &[("Cancel", gtk::ResponseType::Cancel), ("Preview folder", gtk::ResponseType::Accept)]
        );
        dialog.set_modal(true);
        dialog.set_local_only(true);
        dialog.set_select_multiple(false);
        dialog.set_create_folders(false);
        let chosen = if dialog.run() == gtk::ResponseType::Accept { dialog.filename() } else { None };
        GtkWindowExt::close(&dialog);
        let _ = send.send(chosen);
    }).map_err(|_| "Could not open the folder picker.".to_string())?;
    tauri::async_runtime::spawn_blocking(move || {
        let choice = receive.recv().map_err(|_| "The folder picker closed.".to_string())?;
        let Some(path) = choice else { return Ok(serde_json::json!({"state":"cancelled"})); };
        if !external_profile_folder(&app,&path,true){return Ok(serde_json::json!({"state":"unavailable"}));}
        let path = path.to_str().ok_or_else(|| "That folder has an unsupported name.".to_string())?;
        draft_request(&app, DraftOperation::DiscoverPreview, Some(serde_json::json!({"path":path})))
            .map_err(String::from)
    }).await.map_err(|_| "Could not preview the folder.".to_string())?
}

#[tauri::command]
async fn choose_legacy_archive(app: AppHandle) -> Result<serde_json::Value, String> {
    let (send, receive) = mpsc::sync_channel(1);
    let handle = app.clone();
    app.run_on_main_thread(move || {
        // Parent the modal chooser to the actual main application window.
        // An unparented native dialog may leave keyboard focus on the root
        // desktop after cancellation or selection. Fail closed if unavailable.
        let Some(parent) = handle.get_webview_window("main").and_then(|window| window.gtk_window().ok()) else {
            let _ = send.send(Err("The backup picker has no application window."));
            return;
        };
        let dialog = gtk::FileChooserNative::new(
            Some("Choose a sealed ProductBrain backup"), Some(&parent),
            gtk::FileChooserAction::Open, Some("Inspect read-only"), Some("Cancel")
        );
        dialog.set_modal(true);
        dialog.set_local_only(true);
        dialog.set_select_multiple(false);
        let chosen = if dialog.run() == gtk::ResponseType::Accept { dialog.filename() } else { None };
        let _ = send.send(Ok(chosen));
    }).map_err(|_| "Could not open the backup picker.".to_string())?;
    tauri::async_runtime::spawn_blocking(move || {
        let chosen = receive.recv().map_err(|_| "The backup picker closed.".to_string())?.map_err(String::from)?;
        if chosen.as_ref().is_some_and(|path|!external_profile_folder(&app,path,false)){
            let _=draft_request(&app,DraftOperation::SelectLegacyArchive,None);
            return Ok(serde_json::json!({"state":"unavailable"}));
        }
        let value = chosen.as_ref().and_then(|path| path.to_str())
            .map(|path| serde_json::json!({"path":path}));
        // Cancellation also revokes any earlier selection. The renderer can
        // never supply a path through edit_draft.
        draft_request(&app, DraftOperation::SelectLegacyArchive, value).map_err(String::from)
    }).await.map_err(|_| "Could not inspect the backup.".to_string())?
}

#[tauri::command]
async fn choose_historical_import(app: AppHandle) -> Result<serde_json::Value, String> {
    let (send, receive) = mpsc::sync_channel(1);
    let handle = app.clone();
    app.run_on_main_thread(move || {
        // Parent the modal chooser to the actual main application window.
        // An unparented native dialog may leave keyboard focus on the root
        // desktop after cancellation or selection. Fail closed if unavailable.
        let Some(parent) = handle.get_webview_window("main").and_then(|window| window.gtk_window().ok()) else {
            let _ = send.send(Err("The backup picker has no application window."));
            return;
        };
        let dialog = gtk::FileChooserNative::new(
            Some("Choose a historical ProductBrain archive or Lab export"), Some(&parent),
            gtk::FileChooserAction::Open, Some("Review archive"), Some("Cancel")
        );
        dialog.set_modal(true);
        dialog.set_local_only(true);
        dialog.set_select_multiple(false);
        let chosen = if dialog.run() == gtk::ResponseType::Accept { dialog.filename() } else { None };
        let _ = send.send(Ok(chosen));
    }).map_err(|_| "Could not open the backup picker.".to_string())?;
    tauri::async_runtime::spawn_blocking(move || {
        let chosen = receive.recv().map_err(|_| "The backup picker closed.".to_string())?.map_err(String::from)?;
        if chosen.as_ref().is_some_and(|path|!external_profile_folder(&app,path,false)){
            let _=draft_request(&app,DraftOperation::SelectHistoricalImport,None);
            return Ok(serde_json::json!({"state":"unavailable"}));
        }
        let value = chosen.as_ref().and_then(|path| path.to_str())
            .map(|path| serde_json::json!({"path":path}));
        // Cancellation also revokes any earlier selection. The renderer can
        // never supply a path through edit_draft.
        draft_request(&app, DraftOperation::SelectHistoricalImport, value).map_err(String::from)
    }).await.map_err(|_| "Could not inspect the backup.".to_string())?
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct LocalArtifactReview {
    ticket: String,
    digest: String,
    format: String,
}

#[tauri::command]
async fn choose_local_artifact_destination(app: AppHandle, review: LocalArtifactReview)
    -> Result<serde_json::Value, String> {
    if !is_hex_id(&review.ticket) || review.digest.len()!=64
        || !review.digest.bytes().all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c))
        || !matches!(review.format.as_str(), "html" | "markdown" | "engineering-markdown" | "coding-agent-json" | "qa-csv" | "investigation-markdown") {
        return Ok(serde_json::json!({"state":"unavailable"}));
    }
    let (send, receive) = mpsc::sync_channel(1);
    let handle = app.clone();
    let format_name = match review.format.as_str() {
        "html" => "HTML",
        "markdown" | "engineering-markdown" | "investigation-markdown" => "Markdown",
        "coding-agent-json" => "JSON",
        "qa-csv" => "CSV",
        _ => unreachable!("format validated above"),
    };
    app.run_on_main_thread(move || {
        let Some(parent) = handle.get_webview_window("main").and_then(|window| window.gtk_window().ok()) else {
            let _ = send.send(None);
            return;
        };
        let title = format!("Save private {format_name} document");
        let dialog=gtk::FileChooserDialog::with_buttons(Some(&title),Some(&parent),
            gtk::FileChooserAction::SelectFolder,
            &[("Cancel",gtk::ResponseType::Cancel),("Save private copy",gtk::ResponseType::Accept)]);
        dialog.set_modal(true);
        dialog.set_local_only(true);
        dialog.set_select_multiple(false);
        dialog.set_create_folders(false);
        let chosen=if dialog.run()==gtk::ResponseType::Accept { dialog.filename() } else { None };
        GtkWindowExt::close(&dialog);
        let _=send.send(chosen);
    }).map_err(|_| "Could not open the private document folder picker.".to_string())?;
    tauri::async_runtime::spawn_blocking(move || {
        let cancel=|| draft_request(&app,DraftOperation::CancelLocalArtifactDocument,
            Some(serde_json::json!({"ticket":review.ticket}))).map_err(String::from);
        let chosen=receive.recv().map_err(|_| "The document folder picker closed.".to_string())?;
        let Some(path)=chosen else { return cancel(); };
        let Ok(metadata)=fs::symlink_metadata(&path) else { let _=cancel(); return Ok(serde_json::json!({"state":"unavailable"})); };
        let Some(path_text)=path.to_str() else { let _=cancel(); return Ok(serde_json::json!({"state":"unavailable"})); };
        if !external_profile_folder(&app,&path,false) || !metadata.is_dir() || metadata.file_type().is_symlink() || fs::canonicalize(&path).ok().as_ref()!=Some(&path)
            || metadata.permissions().mode() & 0o777 != 0o700 {
            let _=cancel();
            return Ok(serde_json::json!({"state":"unavailable"}));
        }
        draft_request(&app,DraftOperation::SaveLocalArtifactDocument,Some(serde_json::json!({
            "confirmation":{"ticket":review.ticket,"digest":review.digest,"format":review.format,"choice":"save_reviewed_copy"},
            "destination":{"path":path_text,"device":metadata.dev(),"inode":metadata.ino()}
        }))).map_err(String::from)
    }).await.map_err(|_| "Could not save the private document.".to_string())?
}

#[tauri::command]
async fn choose_project_skill_folder(app: AppHandle) -> Result<serde_json::Value, String> {
    {
        let state=app.state::<DraftAccess>();
        let grant=state.0.lock().map_err(|_|"Agent setup is unavailable.")?;
        if !grant.as_ref().is_some_and(|binding|binding.profile==workspace_profiles::DEFAULT){
            return Ok(serde_json::json!({"state":"unavailable"}));
        }
    }

    let (send,receive)=mpsc::sync_channel(1);
    let handle=app.clone();
    app.run_on_main_thread(move || {
        let Some(parent)=handle.get_webview_window("main").and_then(|window|window.gtk_window().ok()) else {
            let _=send.send(None);return;
        };
        let dialog=gtk::FileChooserDialog::with_buttons(Some("Choose Codex project folder"),Some(&parent),
            gtk::FileChooserAction::SelectFolder,
            &[("Cancel",gtk::ResponseType::Cancel),("Preview skill setup",gtk::ResponseType::Accept)]);
        dialog.set_modal(true);dialog.set_local_only(true);dialog.set_select_multiple(false);dialog.set_create_folders(false);
        let chosen=if dialog.run()==gtk::ResponseType::Accept {dialog.filename()} else {None};
        GtkWindowExt::close(&dialog);
        let _=send.send(chosen);
    }).map_err(|_| "Could not open the project folder picker.".to_string())?;
    tauri::async_runtime::spawn_blocking(move || {
        let chosen=receive.recv().map_err(|_| "The project folder picker closed.".to_string())?;
        let Some(path)=chosen else {
            return draft_request(&app,DraftOperation::SelectProjectSkillFolder,None).map_err(String::from);
        };
        if !external_profile_folder(&app,&path,true){
            let _=draft_request(&app,DraftOperation::SelectProjectSkillFolder,None);
            return Ok(serde_json::json!({"state":"unavailable"}));
        }
        let metadata=fs::symlink_metadata(&path).ok();
        let value=metadata.as_ref().and_then(|info|{
            if !info.is_dir()||info.file_type().is_symlink()||fs::canonicalize(&path).ok().as_ref()!=Some(&path){return None;}
            path.to_str().map(|name|serde_json::json!({"path":name,"device":info.dev(),"inode":info.ino(),
                "uid":info.uid(),"mode":info.permissions().mode() & 0o7777}))
        });
        if value.is_none(){
            let _=draft_request(&app,DraftOperation::SelectProjectSkillFolder,None);
            return Ok(serde_json::json!({"state":"unavailable"}));
        }
        draft_request(&app,DraftOperation::SelectProjectSkillFolder,value).map_err(String::from)
    }).await.map_err(|_| "Could not preview the selected project skill.".to_string())?
}


fn private_backup_folder(app: &AppHandle, title: &'static str, accept: &'static str)
    -> Result<mpsc::Receiver<Option<PathBuf>>, String> {
    let (send, receive) = mpsc::sync_channel(1);
    let handle = app.clone();
    app.run_on_main_thread(move || {
        let Some(parent) = handle.get_webview_window("main").and_then(|window| window.gtk_window().ok()) else {
            let _ = send.send(None); return;
        };
        let dialog = gtk::FileChooserDialog::with_buttons(Some(title), Some(&parent),
            gtk::FileChooserAction::SelectFolder, &[("Cancel",gtk::ResponseType::Cancel),(accept,gtk::ResponseType::Accept)]);
        dialog.set_modal(true); dialog.set_local_only(true); dialog.set_select_multiple(false); dialog.set_create_folders(false);
        let chosen = if dialog.run() == gtk::ResponseType::Accept { dialog.filename() } else { None };
        GtkWindowExt::close(&dialog);
        let _ = send.send(chosen);
    }).map_err(|_| "Could not open the local recovery folder picker.".to_string())?;
    Ok(receive)
}

fn backup_folder_identity(path: &Path) -> Option<serde_json::Value> {
    let info = fs::symlink_metadata(path).ok()?;
    if !info.is_dir() || info.file_type().is_symlink() || info.permissions().mode() & 0o7777 != 0o700
        || fs::canonicalize(path).ok().as_deref() != Some(path) { return None; }
    path.to_str().map(|name| serde_json::json!({"path":name,"device":info.dev(),"inode":info.ino(),
        "uid":info.uid(),"mode":info.permissions().mode() & 0o7777}))
}
fn valid_backup_fingerprint(fingerprint: &str) -> bool {
    fingerprint.len()==64 && fingerprint.bytes().all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c))
}

#[tauri::command]
async fn choose_local_backup(app: AppHandle, fingerprint: String) -> Result<serde_json::Value,String> {
    if !valid_backup_fingerprint(&fingerprint) {
        let _=draft_request(&app,DraftOperation::CloseLocalBackup,None);
        return Ok(serde_json::json!({"state":"unavailable"}));
    }
    let receive = private_backup_folder(&app,"Choose sealed product backup","Check backup integrity")?;
    tauri::async_runtime::spawn_blocking(move || {
        let chosen=receive.recv().map_err(|_| "The backup picker closed.".to_string())?;
        let Some(path)=chosen else {return draft_request(&app,DraftOperation::CloseLocalBackup,None).map_err(String::from);};
        if !external_profile_folder(&app,&path,true){
            let _=draft_request(&app,DraftOperation::CloseLocalBackup,None);
            return Ok(serde_json::json!({"state":"unavailable"}));
        }
        let Some(selection)=backup_folder_identity(&path) else {
            let _=draft_request(&app,DraftOperation::CloseLocalBackup,None);
            return Ok(serde_json::json!({"state":"unavailable"}));
        };
        draft_request(&app,DraftOperation::SelectLocalBackup,Some(serde_json::json!({"selection":selection,"fingerprint":fingerprint}))).map_err(String::from)
    }).await.map_err(|_| "Could not inspect the selected backup.".to_string())?
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct LocalBackupReview { ticket: String, fingerprint: String }
#[tauri::command]
async fn choose_backup_recovery_destination(app: AppHandle, review: LocalBackupReview) -> Result<serde_json::Value,String> {
    if !is_hex_id(&review.ticket) || !valid_backup_fingerprint(&review.fingerprint) {
        let _=draft_request(&app,DraftOperation::CloseLocalBackup,None);
        return Ok(serde_json::json!({"state":"unavailable"}));
    }
    let receive=private_backup_folder(&app,"Choose recovery parent folder","Restore new private copy")?;
    tauri::async_runtime::spawn_blocking(move || {
        let chosen=receive.recv().map_err(|_| "The recovery picker closed.".to_string())?;
        let Some(path)=chosen else {return draft_request(&app,DraftOperation::CloseLocalBackup,None).map_err(String::from);};
        if !external_profile_folder(&app,&path,false){
            let _=draft_request(&app,DraftOperation::CloseLocalBackup,None);
            return Ok(serde_json::json!({"state":"unavailable"}));
        }
        let Some(destination)=backup_folder_identity(&path) else {
            let _=draft_request(&app,DraftOperation::CloseLocalBackup,None);
            return Ok(serde_json::json!({"state":"unavailable"}));
        };
        draft_request(&app,DraftOperation::RestoreLocalBackup,Some(serde_json::json!({"ticket":review.ticket,
            "fingerprint":review.fingerprint,"choice":"restore_private_copy","destination":destination}))).map_err(String::from)
    }).await.map_err(|_| "Could not confirm the recovery copy.".to_string())?
}

#[tauri::command]
async fn save_unsaved_draft_copy(app: AppHandle, buffer: String) -> Result<serde_json::Value,String> {
    // An ordinary editable buffer may be unsavable to SQLite. This explicitly
    // requested private copy is not an approval, saved revision or workspace write.
    if !local_draft_copy::validate(&buffer){return Ok(serde_json::json!({"state":"unavailable"}));}
    let app_data=app.path().app_data_dir().ok().and_then(|path|fs::canonicalize(path).ok());
    let Some(app_data)=app_data else{return Ok(serde_json::json!({"state":"unavailable"}));};
    let receive=private_backup_folder(&app,"Save unsaved draft copy","Save private draft copy")?;
    tauri::async_runtime::spawn_blocking(move || {
        let chosen=receive.recv().map_err(|_|"The draft copy picker closed.".to_string())?;
        let Some(path)=chosen else{return Ok(serde_json::json!({"state":"cancelled"}));};
        let Ok(metadata)=fs::symlink_metadata(&path) else{return Ok(serde_json::json!({"state":"unavailable"}));};
        if local_draft_copy::save(&buffer,&path,&metadata,&app_data).is_err(){
            return Ok(serde_json::json!({"state":"unavailable"}));
        }
        Ok(serde_json::json!({"state":"saved_private_copy","filename":local_draft_copy::FILENAME}))
    }).await.map_err(|_|"Could not confirm the private draft copy.".to_string())?
}

fn draft_fixture_enabled(app: &AppHandle) -> bool {
    // Deliberately require a marker in the isolated data root. Merely passing a
    // smoke flag must not seed the user's ordinary workspace.
    let Ok(root) = app.path().app_data_dir() else { return false };
    let Some(parent) = root.parent() else { return false };
    let marker = parent.join(".productbrain-draft-smoke");
    fs::symlink_metadata(&marker).ok().is_some_and(|m| m.is_file() && m.len() == 9)
        && fs::read(marker).ok().as_deref() == Some(b"fixture!\n")
}

fn run_evidence_fixture(app: &AppHandle) -> Result<serde_json::Value, &'static str> {
    let first = draft_request(app, DraftOperation::AddEvidence, Some(serde_json::json!({
        "caption":"Policy.md", "bytes":"R3Vlc3QgcG9saWN5DQpPbmx5IHBhaWQgZWRpdG9ycyByZXRhaW4gcmlnaHRzLiDigrkNCg==", "replaces":null
    })))?;
    let old_ref = first.get("reference").and_then(|value| value.as_str()).ok_or("No fixture citation.")?;
    let changed = draft_request(app, DraftOperation::AddEvidence, Some(serde_json::json!({
        "caption":"Policy.md", "bytes":"R3Vlc3QgcG9saWN5DQpOZXcgZ3Vlc3RzIG1heSBjb21tZW50LiDigrkNCg==", "replaces":old_ref
    })))?;
    let new_ref = changed.get("reference").and_then(|value| value.as_str()).ok_or("No replacement citation.")?;
    let original = draft_request(app, DraftOperation::ReadEvidence, Some(serde_json::json!({
        "reference":old_ref, "start_line":2, "end_line":2
    })))?;
    let invalid = draft_request(app, DraftOperation::ReadEvidence, Some(serde_json::json!({
        "reference":old_ref, "start_line":2, "end_line":3
    })))?;
    let missing = draft_request(app, DraftOperation::ReadEvidence, Some(serde_json::json!({
        "reference":"not-the-revision#text", "start_line":2, "end_line":2
    })))?;
    if old_ref == new_ref || original.get("state").and_then(|value| value.as_str()) != Some("passage")
        || original.pointer("/passage/bytes").and_then(|value| value.as_str()) != Some("T25seSBwYWlkIGVkaXRvcnMgcmV0YWluIHJpZ2h0cy4g4oK5DQo=")
        || invalid.get("state").and_then(|value| value.as_str()) != Some("invalid_locator")
        || missing.get("state").and_then(|value| value.as_str()) != Some("missing")
    {
        return Err("The installed evidence fixture did not preserve the exact citation.");
    }
    Ok(serde_json::json!({"state":"evidence_verified","original_bytes":true,
        "missing_distinct":true,"invalid_locator_distinct":true}))
}

fn run_grant_fixture(app: &AppHandle) -> Result<serde_json::Value, &'static str> {
    let _ = draft_request(app, DraftOperation::ReadDraft, None)?;
    let bytes = "R3Vlc3QgcG9saWN5DQo=";
    let source = draft_request(app, DraftOperation::AddEvidence, Some(serde_json::json!({
        "caption":"private title fixture.md", "bytes":bytes, "replaces":null
    })))?;
    let reference = source.get("reference").and_then(|v| v.as_str()).ok_or("No grant fixture citation.")?;
    let make_grant = |principal| -> Result<serde_json::Value, &'static str> {
        let grant = draft_request(app, DraftOperation::IssueEvidenceGrant, Some(serde_json::json!({
            "principal":principal, "reference":reference
        })))?;
        if grant.get("state").and_then(|v| v.as_str()) != Some("issued") {
            return Err("The owner could not issue scoped fixture access.");
        }
        Ok(grant)
    };
    let first = make_grant("fixture-a")?;
    let second = make_grant("fixture-b")?;
    let request = |grant: &serde_json::Value, principal| serde_json::json!({
        "token":grant["token"], "product":grant["product"], "principal":principal,
        "reference":reference, "operation":"read_evidence", "fields":["bytes","reference"]
    });
    let read = |value| draft_request(app, DraftOperation::FixtureGrantedRead, Some(value));
    let allowed = serde_json::json!({"state":"evidence","fields":{"bytes":bytes,"reference":reference}});
    let denied = serde_json::json!({"state":"unavailable"});
    let original = request(&first, "fixture-a");
    if read(original.clone())? != allowed { return Err("The scoped read was not exact."); }
    let mut wrong = original.clone();
    wrong["product"] = serde_json::json!("different-product");
    let mut forbidden = original.clone();
    forbidden["fields"] = serde_json::json!(["caption"]);
    let mut self_grant = original.clone();
    self_grant["operation"] = serde_json::json!("issue_evidence_grant");
    if read(wrong)? != denied || read(forbidden)? != denied || read(self_grant)? != denied {
        return Err("A denied fixture read disclosed information.");
    }
    let revoke = |grant: &serde_json::Value| draft_request(app, DraftOperation::RevokeEvidenceGrant,
        Some(serde_json::json!({"id":grant["id"]})));
    if revoke(&first)?.get("state").and_then(|v| v.as_str()) != Some("revoked")
        || read(original)? != denied || read(request(&second, "fixture-b"))? != allowed
        || revoke(&second)?.get("state").and_then(|v| v.as_str()) != Some("revoked")
    {
        return Err("A revoked grant or unrelated fixture read was not isolated.");
    }
    Ok(serde_json::json!({"state":"grants_verified", "exact":true, "private_denial":true,
        "revocation":true, "unrelated_read":true}))
}

struct SealedReplay {
    scenario: &'static str,
    engine_arg: &'static str,
    engine_guard: &'static str,
    state: &'static str,
    required_flags: &'static [&'static str],
}

const GROUPED_APPROVAL_REPLAY: SealedReplay = SealedReplay {
    scenario: "grouped-approval",
    engine_arg: "--grouped-approval-fixture",
    engine_guard: "PB_GROUPED_APPROVAL_FIXTURE",
    state: "grouped_approval_replay",
    required_flags: &["fixture_only", "stale_bytes", "stale_generation", "crossed_scope",
        "extra_or_missing_case", "denied_no_effect", "single_winner", "rollback",
        "exact_read_only_lookup", "original_unchanged"],
};

const PORTABLE_CONTRACT_REPLAY: SealedReplay = SealedReplay {
    scenario: "portable-contract",
    engine_arg: "--portable-contract-fixture",
    engine_guard: "PB_PORTABLE_CONTRACT_FIXTURE",
    state: "portable_contract_replay",
    required_flags: &["fixture_only", "reopened_exact", "payload_mutation_denied", "qualifier_change_stale",
        "crossed_scope", "expired_reply", "required_coverage", "scope_and_check_parity", "seat_protection",
        "open_stays_blocked", "literal_markdown", "formula_neutralized", "audience_redacted", "gherkin_disabled",
        "transfer_disabled"],
};

const STAKEHOLDER_DOCUMENT_REPLAY: SealedReplay = SealedReplay {
    scenario: "stakeholder-document",
    engine_arg: "--stakeholder-document-fixture",
    engine_guard: "PB_STAKEHOLDER_DOCUMENT_FIXTURE",
    state: "stakeholder_document_replay",
    required_flags: &["fixture_only", "deterministic", "accessible_headings", "eight_citations", "rtl_preserved",
        "figure_alt_caption", "no_remote_or_active", "protected_exact", "reviewed_public_redaction",
        "audience_binding_removed", "manifest_required", "markdown_fallback"],
};

const BUILD_VERIFICATION_REPLAY: SealedReplay = SealedReplay {
    scenario: "build-verification",
    engine_arg: "--build-verification-fixture",
    engine_guard: "PB_BUILD_VERIFICATION_FIXTURE",
    state: "build_verification_replay",
    required_flags: &["fixture_only", "build12_mismatch", "build13_pass", "older_receipt_preserved",
        "crossed_build_denied", "inadmissible_proof_denied", "self_verification_denied", "correction_preview_only",
        "expired_and_replay_denied", "single_completion_recovered"],
};

const GITHUB_EVIDENCE_REPLAY: SealedReplay = SealedReplay {
    scenario: "github-evidence",
    engine_arg: "--github-evidence-fixture",
    engine_guard: "PB_GITHUB_EVIDENCE_FIXTURE",
    state: "github_evidence_replay",
    required_flags: &["fixture_only", "recorded_consent", "exact_build12", "exact_build13",
        "ci_not_behavior_proof", "crossed_repository", "crossed_sha", "crossed_attempt", "crossed_cursor",
        "unsafe_link_refused", "inert_excerpt", "revoked", "portable_fallback"],
};

const COMPLETION_COUNTER_REPLAY: SealedReplay = SealedReplay {
    scenario: "completion-counter",
    engine_arg: "--completion-counter-fixture",
    engine_guard: "PB_COMPLETION_COUNTER_FIXTURE",
    state: "completion_counter_replay",
    required_flags: &["fixture_only", "default_off", "explicit_consent", "agent_and_ui_once", "repeat_excluded",
        "missing_partial_internal_excluded", "diagnostics_separate", "opt_out_stops", "study_rows_purged",
        "product_bytes_preserved"],
};

const SELECTED_FILE_WATCH_REPLAY: SealedReplay = SealedReplay {
    scenario: "selected-file-watch",
    engine_arg: "--selected-file-watch-fixture",
    engine_guard: "PB_SELECTED_FILE_WATCH_FIXTURE",
    state: "selected_file_watch_replay",
    required_flags: &["fixture_only", "coalesced", "unstable_denied", "exact_history", "missed_reconciled",
        "symlink_denied", "revoked_no_effect", "unrelated_unread", "no_daemon"],
};

const CONNECTOR_CONTRACT_REPLAY: SealedReplay = SealedReplay {
    scenario: "connector-contract",
    engine_arg: "--connector-contract-fixture",
    engine_guard: "PB_CONNECTOR_CONTRACT_FIXTURE",
    state: "connector_contract_replay",
    required_flags: &["fixture_only", "misbound_identity", "mismatched_grant", "queued_cancelled",
        "cancelled_not_checkpointed", "revoked_inflight", "retained_typed", "unrelated_available",
        "redacted", "explicit_tombstone"],
};

const NOTION_REFERENCES_REPLAY: SealedReplay = SealedReplay {
    scenario: "notion-references",
    engine_arg: "--notion-references-fixture",
    engine_guard: "PB_NOTION_REFERENCES_FIXTURE",
    state: "notion_references_replay",
    required_flags: &["fixture_only", "exact_original", "exact_revised", "stable_reference",
        "ordered_selected_segments", "nested_withheld", "moved_page_denied", "paused_local_exact",
        "wrong_revision_denied", "revoked_denied"],
};

const DURABLE_CONNECTOR_SYNC_REPLAY: SealedReplay = SealedReplay {
    scenario: "durable-connector-sync",
    engine_arg: "--durable-connector-sync-fixture",
    engine_guard: "PB_DURABLE_CONNECTOR_SYNC_FIXTURE",
    state: "durable_connector_sync_replay",
    required_flags: &["fixture_only", "atomic_restart", "last_good_retained", "expired_fence_refused",
        "one_revision", "reply_loss_replay", "account_isolated"],
};

const AGGREGATE_RECONSIDERATION_REPLAY: SealedReplay = SealedReplay {
    scenario: "aggregate-reconsideration",
    engine_arg: "--aggregate-reconsideration-fixture",
    engine_guard: "PB_AGGREGATE_RECONSIDERATION_FIXTURE",
    state: "aggregate_reconsideration_replay",
    required_flags: &["fixture_only", "delta_exact", "comparison_suppressed", "threshold_question_once",
        "two_episodes", "reasoning_linked", "partial_reset_blocked", "wrong_and_expired_denied",
        "suspended_history_retained", "no_policy_change"],
};

const LINEAR_INTENT_REPLAY: SealedReplay = SealedReplay {
    scenario: "linear-intent",
    engine_arg: "--linear-intent-fixture",
    engine_guard: "PB_LINEAR_INTENT_FIXTURE",
    state: "linear_intent_replay",
    required_flags: &["fixture_only", "exact_original", "edited_attribution", "selected_backlink",
        "closed_not_deployment", "unauthorized_selection", "inert_prose", "unbound_fallback"],
};

const CHANGED_EVIDENCE_REPLAY: SealedReplay = SealedReplay {
    scenario: "changed-evidence",
    engine_arg: "--changed-evidence-fixture",
    engine_guard: "PB_CHANGED_EVIDENCE_FIXTURE",
    state: "changed_evidence_replay",
    required_flags: &["fixture_only", "one_material_question", "exact_old_and_new",
        "format_only_and_unrelated_unchanged", "relocation_not_remapped", "repeat_stable", "revoked_fail_closed",
        "dated_fallback", "decision_packet_receipt_unchanged"],
};

const PORTABLE_HOST_REPLAY: SealedReplay = SealedReplay {
    scenario: "portable-host",
    engine_arg: "--portable-host-fixture",
    engine_guard: "PB_PORTABLE_HOST_FIXTURE",
    state: "portable_host_replay",
    required_flags: &["fixture_only", "cloud_file_exchange", "cloud_redacted_minimum", "cloud_exact_protection",
        "cloud_stale_historical", "cloud_forged_action_refused", "cloud_intake_off_text", "cloud_no_apply",
        "host_text_parity", "host_escaped", "host_passive", "host_network_denied", "host_unsupported_text_only",
        "host_exact_local_open", "host_foreign_open_denied", "host_expired_scope_generic", "host_resource_reauthorizes",
        "host_no_policy_effect"],
};

const CONNECTOR_CONTAINMENT_REPLAY: SealedReplay = SealedReplay {
    scenario: "connector-containment",
    engine_arg: "--connector-containment-fixture",
    engine_guard: "PB_CONNECTOR_CONTAINMENT_FIXTURE",
    state: "connector_containment_replay",
    required_flags: &["fixture_only", "private_quiet", "approved_hosts_fields_only", "read_only",
        "quarantined_after_revoke", "scoped_dated_retention", "unrelated_available",
        "global_off", "deletion_separate", "manifest_live_unverified"],
};

fn run_sealed_replay(app: &AppHandle, replay: &SealedReplay) -> Result<serde_json::Value, &'static str> {
    const FAIL: &str = "The disposable packaged replay is unavailable.";
    const LIMIT: u64 = 2048;
    if app.state::<LaunchState>().draft_smoke != replay.scenario || !draft_fixture_enabled(app) {
        return Err(FAIL);
    }
    let resource = app.path().resolve(RESOURCE, BaseDirectory::Resource).map_err(|_| FAIL)?;
    let (private, executable) = stage_engine(&resource)?;
    let mut child = Command::new(executable).arg(replay.engine_arg)
        .current_dir(private.path()).process_group(0)
        .env_clear().env("TMPDIR", private.path()).env(replay.engine_guard, "1")
        .stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null())
        .spawn().map_err(|_| FAIL)?;
    let output = child.stdout.take().ok_or(FAIL)?;
    let (tx, rx) = mpsc::sync_channel(1);
    std::thread::spawn(move || {
        let mut bytes = Vec::new();
        let result = output.take(LIMIT + 1).read_to_end(&mut bytes);
        let _ = tx.send((result, bytes));
    });
    let deadline = Instant::now() + Duration::from_secs(10);
    loop {
        match child.try_wait() {
            Ok(Some(status)) if status.success() => break,
            Ok(Some(_)) => return Err(FAIL),
            Ok(None) if Instant::now() < deadline => std::thread::sleep(Duration::from_millis(25)),
            _ => {
                unsafe { libc::kill(-(child.id() as libc::pid_t), libc::SIGKILL); }
                let _ = child.kill();
                let _ = child.wait();
                return Err(FAIL);
            }
        }
    }
    let (read, bytes) = rx.recv_timeout(Duration::from_secs(1)).map_err(|_| FAIL)?;
    if read.is_err() || bytes.len() as u64 > LIMIT { return Err(FAIL); }
    let result: serde_json::Value = serde_json::from_slice(&bytes).map_err(|_| FAIL)?;
    let fields = result.as_object().ok_or(FAIL)?;
    if fields.len() != replay.required_flags.len() + 1 ||
        fields.get("state").and_then(|value| value.as_str()) != Some(replay.state) ||
        !replay.required_flags.iter().all(|key| fields.get(*key).and_then(|value| value.as_bool()) == Some(true)) {
        return Err(FAIL);
    }
    Ok(result)
}

fn run_draft_fixture(app: &AppHandle, scenario: &str) -> Result<serde_json::Value, &'static str> {
    if scenario == GROUPED_APPROVAL_REPLAY.scenario {
        return run_sealed_replay(app, &GROUPED_APPROVAL_REPLAY);
    }
    if scenario == PORTABLE_CONTRACT_REPLAY.scenario {
        return run_sealed_replay(app, &PORTABLE_CONTRACT_REPLAY);
    }
    if scenario == STAKEHOLDER_DOCUMENT_REPLAY.scenario {
        return run_sealed_replay(app, &STAKEHOLDER_DOCUMENT_REPLAY);
    }
    if scenario == CONNECTOR_CONTAINMENT_REPLAY.scenario {
        return run_sealed_replay(app, &CONNECTOR_CONTAINMENT_REPLAY);
    }
    if scenario == CONNECTOR_CONTRACT_REPLAY.scenario {
        return run_sealed_replay(app, &CONNECTOR_CONTRACT_REPLAY);
    }
    if scenario == BUILD_VERIFICATION_REPLAY.scenario {
        return run_sealed_replay(app, &BUILD_VERIFICATION_REPLAY);
    }
    if scenario == LINEAR_INTENT_REPLAY.scenario {
        return run_sealed_replay(app, &LINEAR_INTENT_REPLAY);
    }
    if scenario == GITHUB_EVIDENCE_REPLAY.scenario {
        return run_sealed_replay(app, &GITHUB_EVIDENCE_REPLAY);
    }
    if scenario == COMPLETION_COUNTER_REPLAY.scenario {
        return run_sealed_replay(app, &COMPLETION_COUNTER_REPLAY);
    }
    if scenario == DURABLE_CONNECTOR_SYNC_REPLAY.scenario {
        return run_sealed_replay(app, &DURABLE_CONNECTOR_SYNC_REPLAY);
    }
    if scenario == SELECTED_FILE_WATCH_REPLAY.scenario {
        return run_sealed_replay(app, &SELECTED_FILE_WATCH_REPLAY);
    }
    if scenario == NOTION_REFERENCES_REPLAY.scenario {
        return run_sealed_replay(app, &NOTION_REFERENCES_REPLAY);
    }
    if scenario == AGGREGATE_RECONSIDERATION_REPLAY.scenario {
        return run_sealed_replay(app, &AGGREGATE_RECONSIDERATION_REPLAY);
    }
    if scenario == CHANGED_EVIDENCE_REPLAY.scenario {
        return run_sealed_replay(app, &CHANGED_EVIDENCE_REPLAY);
    }
    if scenario == PORTABLE_HOST_REPLAY.scenario {
        return run_sealed_replay(app, &PORTABLE_HOST_REPLAY);
    }
    let phase = open_workspace_inner(app);
    if phase.phase != "owned" {
        return Err("The fixture needs its own workspace.");
    }
    if scenario == "what-if-reopen" {
        let result = draft_request(app, DraftOperation::PrivateAlternativesFixture,
                                   Some(serde_json::json!({"action":"reopen"})))?;
        if result.get("state").and_then(|v| v.as_str()) != Some("what_if_reopened") {
            return Err("The what-if fixture did not preserve its original.");
        }
        return Ok(result);
    }
    if matches!(scenario, "cli-hold" | "mcp-hold" | "mcp-host-hold") {
        let principal = if scenario == "cli-hold" { "productbrain-cli-v1" } else { "productbrain-mcp-v1" };
        let source = draft_request(app, DraftOperation::AddEvidence, Some(serde_json::json!({
            "caption":"CLI policy.md","replaces":null,
            "bytes":"RXhpc3RpbmcgcGFpZCBlZGl0b3JzIHJldGFpbiBlZGl0IHJpZ2h0cy4NCg=="
        })))?;
        let reference = source.get("reference").and_then(|s|s.as_str()).ok_or("No CLI fixture reference.")?;
        let grant = draft_request(app,DraftOperation::IssueEvidenceGrant,Some(serde_json::json!({
            "principal":principal,"reference":reference
        })))?;
        if grant.get("state").and_then(|s|s.as_str()) != Some("issued") {
            return Err("The disposable CLI grant was not issued.");
        }
        // The CI driver consumes this through a private pipe and never logs it.
        if scenario == "mcp-host-hold" {
            let second = draft_request(app, DraftOperation::AddEvidence, Some(serde_json::json!({
                "caption":"Second host control.md","replaces":null,
                "bytes":"R3Vlc3QgY29tbWVudHMgbXVzdCBub3QgY3JlYXRlIGEgcGFpZCBzZWF0Lg0K"
            })))?;
            let second_ref = second.get("reference").and_then(|s|s.as_str()).ok_or("No second host fixture reference.")?;
            let second_grant = draft_request(app, DraftOperation::IssueEvidenceGrant, Some(serde_json::json!({
                "principal":principal,"reference":second_ref,
            })))?;
            let expires = draft_request(app, DraftOperation::IssueEvidenceGrant, Some(serde_json::json!({
                "principal":principal,"reference":reference,"fixture_expiry":true,
            })))?;
            if [&second_grant, &expires].iter().any(|lease| lease.get("state").and_then(|value| value.as_str()) != Some("issued")) {
                return Err("The additional disposable host leases were not issued.");
            }
            let draft = draft_request(app, DraftOperation::ReadDraft, None)?;
            let case = draft["record"]["body"]["active_case"].as_str().filter(|id| is_hex_id(id))
                .ok_or("No scoped host fixture case.")?;
            return Ok(serde_json::json!({"state":"mcp_host_ready",
                "reference":reference,"token":grant.get("token"),"case":case,
                "second_reference":second_ref,"second_token":second_grant.get("token"),
                "expired_token":expires.get("token"),"expires":expires.get("expires"),
            }));
        }
        let state = if scenario == "mcp-hold" { "mcp_ready" } else { "cli_ready" };
        return Ok(serde_json::json!({"state":state,"reference":reference,"token":grant.get("token")}));
    }
    if scenario == "paired-entrances" {
        let result = draft_request(app, DraftOperation::PairedEntrancesFixture, None)?;
        if result.get("state").and_then(|s| s.as_str()) != Some("paired_entrances_fixture") {
            return Err("The shared synthetic scenario did not reconcile.");
        }
        return Ok(result);
    }
    if scenario == "agent-reply" {
        let result = draft_request(app, DraftOperation::AgentReplyFixture, None)?;
        if result.get("state").and_then(|s| s.as_str()) != Some("agent_reply_fixture") {
            return Err("The reply correlation fixture could not complete.");
        }
        return Ok(result);
    }
    if scenario == "investigation-replay" {
        let result = draft_request(app, DraftOperation::InvestigationFixture, None)?;
        if result.get("state").and_then(|s| s.as_str()) != Some("investigation_fixture") {
            return Err("The investigation fixture could not reopen the saved question.");
        }
        return Ok(result);
    }
    if scenario == "context-packet" {
        let result = draft_request(app, DraftOperation::ContextPacketFixture, None)?;
        if result.get("state").and_then(|s| s.as_str()) != Some("context_packet_fixture") {
            return Err("The context packet fixture could not render its local preview.");
        }
        return Ok(result);
    }
    if scenario == "operations" {
        let result = draft_request(app, DraftOperation::OperationFixture, None)?;
        if result.get("state").and_then(|s| s.as_str()) != Some("operation_fixture") {
            return Err("The operation registry fixture did not produce its evidence.");
        }
        return Ok(result);
    }
    if matches!(scenario, "continuity-cut" | "continuity-reopen") {
        let phase = if scenario == "continuity-cut" { "prepare" } else { "restore" };
        let result = draft_request(app, DraftOperation::ContinuityFixture, Some(serde_json::json!(phase)))?;
        let expected = if scenario == "continuity-cut" { "continuity_ready" } else { "continuity_reopened" };
        if result.get("state").and_then(|s| s.as_str()) != Some(expected) {
            return Err("The restart continuity fixture did not produce its evidence.");
        }
        return Ok(result);
    }
    if scenario == "coverage" {
        let result = draft_request(app, DraftOperation::CoverageFixture, None)?;
        if result.get("state").and_then(|s| s.as_str()) != Some("coverage_fixture") {
            return Err("The coverage fixture did not produce its evidence.");
        }
        return Ok(result);
    }
    if scenario == "retrieval" {
        let result = draft_request(app, DraftOperation::RetrievalFixture, None)?;
        if result.get("state").and_then(|s| s.as_str()) != Some("retrieval_fixture") {
            return Err("The retrieval fixture did not produce its evidence.");
        }
        return Ok(result);
    }
    if matches!(scenario, "relations" | "relations-reopen") {
        let phase = if scenario == "relations" { "trace" } else { "reopen" };
        let result = draft_request(app, DraftOperation::RelationsFixture, Some(serde_json::json!(phase)))?;
        if result.get("state").and_then(|s| s.as_str()) != Some("relations_fixture") {
            return Err("The relationships fixture did not produce its evidence.");
        }
        return Ok(result);
    }
    if matches!(scenario, "history" | "history-reopen") {
        let phase = if scenario == "history" { "import" } else { "reopen" };
        let result = draft_request(app, DraftOperation::HistoryFixture, Some(serde_json::json!(phase)))?;
        if result.get("state").and_then(|s| s.as_str()) != Some("history_fixture") {
            return Err("The temporal fixture did not produce its evidence.");
        }
        return Ok(result);
    }
    if matches!(scenario, "behavior" | "behavior-raw") {
        let mode = if scenario == "behavior" { "explicit" } else { "raw" };
        let result = draft_request(app, DraftOperation::BehaviorFixture, Some(serde_json::json!(mode)))?;
        if result.get("state").and_then(|s| s.as_str()) != Some("behavior_fixture") {
            return Err("The behavior fixture did not produce its evidence.");
        }
        return Ok(result);
    }
    if scenario == "evidence" {
        return run_evidence_fixture(app);
    }
    if scenario == "discovery" {
        let mut result = draft_request(app, DraftOperation::DiscoveryFixture, None)?;
        if result.get("state").and_then(|v| v.as_str()) != Some("discovery_fixture") {
            return Err("The installed discovery backend fixture failed.");
        }
        // Substitute only the native chooser's return value. Exercise the
        // actual bridge operations an ordinary selected folder would use.
        let fixture = tempfile::tempdir().map_err(|_| "Could not create the disposable folder.")?;
        fs::write(fixture.path().join("interview.md"), b"# Founder notes")
            .map_err(|_| "Could not create the disposable source.")?;
        let canonical = fixture.path().canonicalize().map_err(|_| "No exact fixture path.")?;
        let folder = canonical.to_str().ok_or("The fixture path has an unsupported name.")?;
        let before = draft_request(app, DraftOperation::ReadDraft, None)?;
        let rejected = draft_request(app, DraftOperation::DiscoverPreview,
            Some(serde_json::json!({"path":"/"})))?;
        if rejected.get("state").and_then(|v| v.as_str()) != Some("unavailable") {
            return Err("An overbroad onboarding root was not rejected.");
        }
        let preview = draft_request(app, DraftOperation::DiscoverPreview, Some(serde_json::json!({"path":folder})))?;
        let selection = preview.get("selection").and_then(|v| v.as_str()).ok_or("No preview selection.")?;
        let selection_arg = || Some(serde_json::json!({"selection":selection}));
        let stage = draft_request(app, DraftOperation::DiscoverStep, selection_arg())?;
        let discard = draft_request(app, DraftOperation::DiscoverDiscard, selection_arg())?;
        let after = draft_request(app, DraftOperation::ReadDraft, None)?;
        if before != after
            || preview.get("files").and_then(|v| v.as_array()).map(Vec::len) != Some(1)
            || stage.get("files").and_then(|v| v.as_array()).map(Vec::len) != Some(1)
            || stage.get("done").and_then(|v| v.as_bool()) != Some(true)
            || preview.pointer("/files/0/file").and_then(|v| v.as_str()) != Some("interview.md")
            || stage.pointer("/files/0/suggestions/0").and_then(|v| v.as_str()) != Some("Founder notes")
            || discard.get("state").and_then(|v| v.as_str()) != Some("discarded")
        {
            return Err("The production discovery bridge did not respect the approved preview.");
        }
        result["bridge"] = serde_json::Value::Bool(true);
        result["rejected_root_recovered"] = serde_json::Value::Bool(true);
        result["draft_unchanged"] = serde_json::Value::Bool(true);
        return Ok(result);
    }
    if scenario == "background" {
        let window = app.get_webview_window("main").ok_or("No main fixture window.")?;
        window.hide().map_err(|_| "The fixture window could not hide.")?;
        if window.is_visible().map_err(|_| "Cannot read fixture visibility.")? {
            return Err("The fixture window did not hide.");
        }
        let mut result = draft_request(app, DraftOperation::BackgroundFixture, None)?;
        window.show().map_err(|_| "The fixture window could not reopen.")?;
        if !window.is_visible().map_err(|_| "Cannot read fixture visibility.")? {
            return Err("The fixture window did not reopen.");
        }
        if result.get("state").and_then(|v| v.as_str()) != Some("background_fixture") {
            return Err("The local foreground and background fixture failed.");
        }
        result["window_restored"] = serde_json::Value::Bool(true);
        return Ok(result);
    }
    if scenario == "grants" {
        return run_grant_fixture(app);
    }
    if let Some(step) = scenario.strip_prefix("jobs-") {
        return draft_request(app, DraftOperation::JobFixture, Some(serde_json::json!(step)));
    }
    let read = draft_request(app, DraftOperation::ReadDraft, None)?;
    let record = read.get("record").ok_or("The fixture did not reopen a draft.")?;
    let mut body = record.get("body").cloned().ok_or("The fixture has no draft body.")?;
    if scenario == "seed" {
        if record.get("revision").and_then(|r| r.as_u64()) != Some(0) {
            return Err("The seed fixture is not empty.");
        }
        let active = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
        body["title"] = serde_json::json!("Guest access review");
        body["active_case"] = serde_json::json!(active);
        body["cases"].as_array_mut().ok_or("The draft cases could not be initialized.")?
            .push(serde_json::json!({"id":active, "name":"Paid editor control",
                "condition":"Existing paid editors only", "outcome":"Keep editing rights"}));
    } else if scenario != "conflict" {
        return Err("Unknown draft fixture.");
    } else {
        body["title"] = serde_json::json!("Stale change must not replace the saved draft");
    }
    draft_request(app, DraftOperation::SaveDraft, Some(serde_json::json!({"revision":0,"body":body})))
}

#[tauri::command]
fn overview_observed(app: AppHandle, has_a: bool, scoped: bool, restored: bool,
                     cohort_scoped: bool, incomparable: bool) {
    if app.state::<LaunchState>().draft_smoke != "overview" || !draft_fixture_enabled(&app) { return; }
    let evidence = draft_request(&app, DraftOperation::ExplorerFixture, Some(serde_json::json!({
        "kind":"exercise", "product":"fixture-a", "cohort":"pilot"
    }))).unwrap_or(serde_json::Value::Null);
    let links = ["preserved", "recovery", "incomparable", "scoped"].iter()
        .all(|key| evidence.get(*key).and_then(|v| v.as_bool()) == Some(true));
    let result = serde_json::json!({"state":"overview", "sparse":has_a, "scoped":scoped,
        "restored":restored, "cohort_scoped":cohort_scoped, "incomparable":incomparable,
        "links":links, "original":evidence.get("original"), "withdrawal":evidence.get("withdrawal")});
    println!("PRODUCTBRAIN_DRAFT {result}");
    let _ = std::io::stdout().flush();
    stop_workspace(&app);
    app.exit(if has_a && scoped && restored && cohort_scoped && incomparable && links { 0 } else { 1 });
}

#[tauri::command]
fn origins_observed(app: AppHandle, opened_old: bool, compare: bool, compare_focus: bool, restored: bool, step: String) {
    if app.state::<LaunchState>().draft_smoke != "provenance" || !draft_fixture_enabled(&app) { return; }
    if !(opened_old && compare && compare_focus && restored) {
        let phase = match step.as_str() {
            "launch" | "draft" | "unsaved" | "library" | "reader" | "attach-original" |
            "attach-correction" | "read-original" | "read-correction" | "compare-backward" |
            "compare-focus" | "list" | "stage-filters" | "cancel-filters" | "refresh" |
            "read-row" | "compare-forward" | "row-focus" | "draft-focus" => step.as_str(),
            _ => "unknown",
        };
        eprintln!("ProductBrain provenance fixture stopped at {phase}.");
    }
    let data = draft_request(&app, DraftOperation::ProvenanceFixture, None).unwrap_or(serde_json::Value::Null);
    let result = serde_json::json!({"state":"provenance", "opened_old":opened_old,"compare":compare,
        "compare_focus":compare_focus,"restored":restored,"data":data});
    println!("PRODUCTBRAIN_DRAFT {result}");
    let _ = std::io::stdout().flush();
    stop_workspace(&app);
    app.exit(if opened_old && compare && compare_focus && restored
        && data.get("state").and_then(|s|s.as_str()) == Some("origins_fixture") { 0 } else { 1 });
}

#[tauri::command]
fn sample_observed(app: AppHandle, visible: bool, returned: bool, focus: bool, local_font: bool) {
    if app.state::<LaunchState>().draft_smoke != "sample" || !draft_fixture_enabled(&app) { return; }
    let storage_recovery = storage_error_fixture();
    let result = serde_json::json!({"state":"sample", "visible":visible, "returned":returned,
        "focus":focus, "local_font":local_font, "storage_recovery":storage_recovery});
    println!("PRODUCTBRAIN_DRAFT {result}");
    let _ = std::io::stdout().flush();
    app.exit(if visible && returned && focus && local_font && storage_recovery { 0 } else { 1 });
}

#[tauri::command]
fn draft_focus_observed(
    app: AppHandle, case_id: String, case_name: String, outcome: String, revision: u64, focused: bool,
) {
    if app.state::<LaunchState>().draft_smoke != "reopen" || !draft_fixture_enabled(&app) { return; }
    let result = serde_json::json!({"state":"focus", "case_id":case_id, "case_name":case_name,
        "outcome":outcome, "revision":revision, "focused":focused});
    println!("PRODUCTBRAIN_DRAFT {result}");
    let _ = std::io::stdout().flush();
    stop_workspace(&app);
    app.exit(if focused { 0 } else { 1 });
}

fn stop_workspace(app: &AppHandle) {
    let profile=app.try_state::<ProfileSelection>();
    let _choice=profile.as_ref().and_then(|state|state.0.lock().ok()).map(|mut choice|{choice.closed=true;choice});
    if let Some(state)=app.try_state::<DraftAccess>(){if let Ok(mut grant)=state.0.lock(){*grant=None;}}
    if let Some(state) = app.try_state::<WorkspaceSupervisor>() {
        if let Ok(mut guard) = state.0.lock() {
            drop(guard.take());
        }
    }
}

fn headless_engine(mcp: bool) -> Result<i32, &'static str> {
    let absolute_env = |name| std::env::var_os(name).map(PathBuf::from).filter(|p| p.is_absolute());
    let data = absolute_env("XDG_DATA_HOME").or_else(|| absolute_env("HOME").map(|p|p.join(".local/share")))
        .ok_or("No private local data directory.")?;
    let runtime = absolute_env("XDG_RUNTIME_DIR").ok_or("No private local runtime directory.")?;
    let context: tauri::Context<tauri::Wry> = tauri::generate_context!();
    let base = tauri::utils::platform::resource_dir(context.package_info(), &tauri::Env::default())
        .map_err(|_| "The local engine is unavailable.")?;
    let (private, executable) = stage_engine(&base.join(RESOURCE))?;
    let mut launch = Command::new(executable);
    launch.arg(if mcp { "--mcp-stdio" } else { "--context-stdio" })
        .current_dir(private.path()).env_clear().env("TMPDIR", private.path())
        .env("PB_CONTEXT_WORKSPACE", data.join("org.productbrain.desktop/workspace-v1"))
        .env("PB_CONTEXT_RUNTIME", runtime.join("productbrain"))
        .stdin(Stdio::inherit()).stdout(Stdio::inherit()).stderr(Stdio::inherit());
    if mcp {
        if let Some(path) = absolute_env("PB_MCP_LEASE_FILE") {
            launch.env("PB_MCP_LEASE_FILE",path);
        }
    }
    let status = launch.status().map_err(|_| "The local engine could not start.")?;
    Ok(status.code().unwrap_or(5))
}

fn run_skill(args: &[std::ffi::OsString]) -> Result<i32, &'static str> {
    let context: tauri::Context<tauri::Wry> = tauri::generate_context!();
    let base = tauri::utils::platform::resource_dir(context.package_info(), &tauri::Env::default())
        .map_err(|_| "The local engine is unavailable.")?;
    let (private, executable) = stage_engine(&base.join(RESOURCE))?;
    let status = Command::new(executable).arg("--skill").args(args)
        .current_dir(private.path()).env_clear().env("TMPDIR", private.path())
        .stdin(Stdio::null()).stdout(Stdio::inherit()).stderr(Stdio::inherit())
        .status().map_err(|_| "The local engine could not start.")?;
    Ok(status.code().unwrap_or(5))
}

fn main() {
    let args = std::env::args_os().skip(1).collect::<Vec<_>>();
    if args.len() != 1 && args.iter().any(|arg|
        arg == "--draft-smoke-stakeholder-document" || arg == "--draft-smoke-selected-file-watch" || arg == "--draft-smoke-connector-contract" || arg == "--draft-smoke-durable-connector-sync" || arg == "--draft-smoke-linear-intent" || arg == "--draft-smoke-portable-host" || arg == "--draft-smoke-connector-containment" || arg == "--draft-smoke-adaptive-catalog-ui") {
        std::process::exit(2);
    }
    if args.first().is_some_and(|arg| arg == "skill") {
        if args.len() == 2 && args[1] == "--help" {
            println!("Usage: productbrain skill preview|install|uninstall HOST ABSOLUTE_PROJECT [CONFIRMATION]");
            return;
        }
        let code = run_skill(&args[1..]).unwrap_or_else(|_| {
            eprintln!("ProductBrain skill: temporarily unavailable.");
            5
        });
        std::process::exit(code);
    }
    if args.first().is_some_and(|arg| arg == "context") {
        if args.len() == 2 && args[1] == "--help" {
            println!("Usage: productbrain context read < request.json");
            return;
        }
        if args.len() != 2 || args[1] != "read" {
            println!(r#"{{"ok":false,"error":{{"code":"invalid","retryable":false}}}}"#);
            eprintln!("ProductBrain context: use context --help.");
            std::process::exit(2);
        }
        let code = headless_engine(false).unwrap_or_else(|_| {
            println!(r#"{{"ok":false,"error":{{"code":"temporary","retryable":true}}}}"#);
            eprintln!("ProductBrain context read: temporarily unavailable.");
            5
        });
        std::process::exit(code);
    }
    if args.first().is_some_and(|arg| arg == "mcp") {
        if args.len() != 2 || args[1] != "serve" {
            eprintln!("Usage: productbrain mcp serve");
            std::process::exit(2);
        }
        let code = headless_engine(true).unwrap_or_else(|_| {
            eprintln!("ProductBrain MCP: temporarily unavailable.");
            5
        });
        std::process::exit(code);
    }
    let qualification_boot_started = Instant::now();
    let smoke = std::env::args_os().any(|arg| arg == "--first-launch-smoke");
    let workspace_smoke = std::env::args_os().any(|arg| arg == "--workspace-lifecycle-smoke");
    let workspace_hold = std::env::args_os().any(|arg| arg == "--hold-workspace-smoke");
    let draft_smoke = std::env::args_os().find_map(|arg| match arg.to_str()? {
        "--draft-smoke-seed" => Some("seed"),
        "--draft-smoke-conflict" => Some("conflict"),
        "--draft-smoke-reopen" => Some("reopen"),
        "--draft-smoke-sample" => Some("sample"),
        "--draft-smoke-overview" => Some("overview"),
        "--draft-smoke-discovery" => Some("discovery"),
        "--draft-smoke-behavior" => Some("behavior"),
        "--draft-smoke-behavior-raw" => Some("behavior-raw"),
        "--draft-smoke-history" => Some("history"),
        "--draft-smoke-history-reopen" => Some("history-reopen"),
        "--draft-smoke-history-lens-ui" => Some("history-lens-ui"),
        "--draft-smoke-provenance" => Some("provenance"),
        "--draft-smoke-retrieval" => Some("retrieval"),
        "--draft-smoke-coverage" => Some("coverage"),
        "--draft-smoke-operations" => Some("operations"),
        "--draft-smoke-context-packet" => Some("context-packet"),
        "--draft-smoke-investigation-ui" => Some("investigation-ui"),
        "--draft-smoke-material-review-ui" => Some("material-review-ui"),
        "--draft-smoke-workspace-nav-ui" => Some("workspace-nav-ui"),
        "--draft-smoke-workspace-settings-ui" => Some("workspace-settings-ui"),
        "--draft-smoke-fixed-comparison-ui" => Some("fixed-comparison-ui"),
        "--draft-smoke-opportunity-comparison-ui" => Some("opportunity-comparison-ui"),
        "--draft-smoke-adaptive-catalog-ui" => Some("adaptive-catalog-ui"),
        "--draft-smoke-relationship-graph-ui" => Some("relationship-graph-ui"),
        "--draft-smoke-artifact-release-ui" => Some("artifact-release-ui"),
        "--draft-smoke-artifact-studio-ui" => Some("artifact-studio-ui"),
        "--draft-smoke-claim-conflict-ui" => Some("claim-conflict-ui"),
        "--draft-smoke-review-lifecycle-ui" => Some("review-lifecycle-ui"),
        "--draft-smoke-grouped-approval" => Some("grouped-approval"),
        "--draft-smoke-portable-contract" => Some("portable-contract"),
        "--draft-smoke-stakeholder-document" => Some("stakeholder-document"),
        "--draft-smoke-selected-file-watch" => Some("selected-file-watch"),
        "--draft-smoke-durable-connector-sync" => Some("durable-connector-sync"),
        "--draft-smoke-build-verification" => Some("build-verification"),
        "--draft-smoke-github-evidence" => Some("github-evidence"),
        "--draft-smoke-notion-references" => Some("notion-references"),
        "--draft-smoke-linear-intent" => Some("linear-intent"),
        "--draft-smoke-portable-host" => Some("portable-host"),
        "--draft-smoke-completion-counter" => Some("completion-counter"),
        "--draft-smoke-aggregate-reconsideration" => Some("aggregate-reconsideration"),
        "--draft-smoke-changed-evidence" => Some("changed-evidence"),
        "--draft-smoke-connector-contract" => Some("connector-contract"),
        "--draft-smoke-connector-containment" => Some("connector-containment"),
        "--draft-smoke-signature-review-ui" => Some("signature-review-ui"),
        "--draft-smoke-signature-review-compact-ui" => Some("signature-review-compact-ui"),
        "--draft-smoke-workspace-qualification" => Some("workspace-qualification"),
        "--draft-smoke-workspace-qualification-reopen" => Some("workspace-qualification-reopen"),
        "--draft-smoke-feature-detail-ui" => Some("feature-detail-ui"),
        "--draft-smoke-product-explorer-ui" => Some("product-explorer-ui"),
        "--draft-smoke-attention-home-ui" => Some("attention-home-ui"),
        "--draft-smoke-what-if-ui" => Some("what-if-ui"),
        "--draft-smoke-what-if-reopen" => Some("what-if-reopen"),
        "--draft-smoke-read-first-canvas-ui" => Some("read-first-canvas-ui"),
        "--draft-smoke-command-search-ui" => Some("command-search-ui"),
        "--draft-smoke-agent-reply" => Some("agent-reply"),
        "--draft-smoke-paired-entrances" => Some("paired-entrances"),
        "--draft-smoke-investigation-replay" => Some("investigation-replay"),
        "--draft-smoke-cli-hold" => Some("cli-hold"),
        "--draft-smoke-mcp-hold" => Some("mcp-hold"),
        "--draft-smoke-mcp-host-hold" => Some("mcp-host-hold"),
        "--draft-smoke-continuity-cut" => Some("continuity-cut"),
        "--draft-smoke-continuity-reopen" => Some("continuity-reopen"),
        "--draft-smoke-relations" => Some("relations"),
        "--draft-smoke-relations-reopen" => Some("relations-reopen"),
        "--evidence-smoke" => Some("evidence"),
        "--grants-smoke" => Some("grants"),
        "--draft-smoke-background" => Some("background"),
        "--draft-smoke-jobs-commit" => Some("jobs-commit"),
        "--draft-smoke-jobs-reopen" => Some("jobs-reopen"),
        _ => None,
    }).unwrap_or("");
    // Prepare the exact app data root before Tauri/WebKit can auto-create
    // it under the inherited desktop-session umask. An existing damaged
    // private root remains refused by the catalog; ordinary default startup
    // retains its prior compatibility rather than chmod-ing the directory.
    let _ = workspace_profiles::prepare_gui_data_before_webview();
    tauri::Builder::default()
        .manage(WorkspaceSupervisor::default())
        .manage(DraftAccess::default())
        .manage(ProfileSelection::default())
        .manage(native_lifecycle::NativeLifecycle::default())
        .setup(move |app| {
            let app_version = app.package_info().version.to_string();
            let result = app.path().resolve(RESOURCE, BaseDirectory::Resource)
                .map_err(|_| "The packaged engine location could not be resolved.")
                .and_then(|path| probe(&path, &app_version))
                .unwrap_or_else(|reason| Launch::Unavailable { app_version, reason });
            app.manage(LaunchState { result, smoke, workspace_smoke, workspace_hold, draft_smoke, native_ready_ms: qualification_boot_started.elapsed().as_millis() });
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![inspect_launch, first_launch_rendered, open_workspace, inspect_local_lifecycle, minimize_product_window, list_workspace_profiles, select_workspace_profile, create_workspace_profile, edit_draft, draft_focus_observed, sample_observed, overview_observed, origins_observed, investigation_observed, material_review_probe, material_review_observed, workspace_nav_probe, workspace_nav_observed, attention_home_observed, search_probe, search_observed, product_explorer_probe, product_explorer_observed, signature_review_fixture, signature_review_observed, relationship_graph_fixture, relationship_graph_resize, relationship_graph_observed, fixed_comparison_probe, fixed_comparison_compact, fixed_comparison_observed, opportunity_comparison_probe, opportunity_comparison_compact, opportunity_comparison_observed, adaptive_catalog_probe, adaptive_catalog_observed, history_lens_probe, history_lens_observed, artifact_release_probe, artifact_release_observed, artifact_studio_probe, artifact_studio_observed, claim_conflict_fixture, claim_conflict_observed, review_lifecycle_fixture, review_lifecycle_observed, feature_detail_probe, feature_detail_observed, workspace_settings_probe, workspace_settings_observed, read_first_canvas_probe, read_first_canvas_observed, workspace_qualification_probe, workspace_qualification_compact, workspace_qualification_observed, what_if_observed, choose_discovery_folder, choose_legacy_archive, choose_historical_import, choose_local_artifact_destination, choose_project_skill_folder, choose_local_backup, choose_backup_recovery_destination, save_unsaved_draft_copy, quit])
        .build(tauri::generate_context!())
        .expect("ProductBrain could not start")
        .run(|app, event| {
            if let tauri::RunEvent::WindowEvent{label,event,..}=&event {
                if label=="main" {
                    if let Some(state)=app.try_state::<native_lifecycle::NativeLifecycle>(){
                        match event{
                            tauri::WindowEvent::CloseRequested{..}=>state.terminate("close"),
                            tauri::WindowEvent::Focused(true)=>state.focused("visible"),
                            _=>(),
                        }
                    }
                }
            }
            if matches!(event, tauri::RunEvent::Exit) {
                stop_workspace(app);
                if let Some(state)=app.try_state::<native_lifecycle::NativeLifecycle>(){
                    match state.termination(){
                        Some("close")=>eprintln!("ProductBrain local session ended: window close."),
                        Some("quit")=>eprintln!("ProductBrain local session ended: explicit quit."),
                        _=>(),
                    }
                }
            }
        });
}
