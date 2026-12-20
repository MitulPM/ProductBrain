# Adaptive candidate catalog (PRB-079)

Baseline `8b3e99b`: Product Diff, exact evidence and fixed passive host renderers exist, but do not load layout descriptions. PB-065 and BP-035 describe a typed result shell and controlled catalog. ZIP 05 chapter 11 supplies twenty candidate names and the field allowlist. This source slice adds an independent static read-only catalog, no product default switch, no installed route, no runtime/model selection, and no writes or approval controls.

The caller needs two independent inputs:

1. A current, locally authorized Product Diff context with exact workspace, product, revision, role and authority generation; a current grant verifier, the locally allowed handle-to-view map, and an independently authored frame with visible qualifiers, safeguards, blockers and original citations.
2. An untrusted minimal version-1 description containing only an exact scope and a group tree of static view names and opaque record handles. Descriptions are minified JSON, reject duplicate/unknown fields without reading data, and are capped at 8 KiB, two levels below root, eight children per group, sixteen nodes and twelve leaves. No proposed values, headings, markup, images, links or actions are accepted; types are not inferred from field wording.

The single `enabled` capability defaults to off. An individual candidate also must be qualified by the trusted caller and permitted for its exact role. This increment enables zero application-facing candidates by default. The catalog evaluates the full descriptor before asking for any record, checks exact local resolver scope/field types and rechecks authority around every read. An unknown or unsafe descriptor returns the current authored fallback without quoting attacker-controlled data into diagnostics. A revoked or unknown grant hides the prior frame, even if the resolver fails. Metric comparisons do not infer deltas; counts do not promote unknown to zero. All generated subtrees are action-free. Typed local values are React text, not interpreted code, markup, remote URLs or commands. This slice exposes no host action, including no way to confirm apparently safe output; any future route action belongs to an independently authorized native control.

The semantic authored React frame is outside the adaptive subtree and remains identical when the capability is disabled. This supports the Product Diff invariant but does not replace the existing confirmation transaction or qualify its installed concurrent-edit behavior. The source fixture checks a stale comparison renders only the new authored scope with paid-editor, no-seat and unresolved safeguards, or hides it when authority is gone.

## Local proof and remaining gates

```sh
cd desktop
node --test tests/adaptive-catalog.test.mjs tests/adaptive-catalog-render.test.mjs
npm run typecheck
```

All twenty schemas are exercised against the same authored frame; a deterministic adverse corpus sends 300 malformed/wrong-scope descriptions (in addition to specific extra fields, forged approval, metrics, URLs, stale grant and nesting cases). The local React SSR test uses the existing Vite compiler and confirms fixed protections precede generated content, local source text is escaped, and the authored fallback remains readable. There is no installed WebView, customer/agent trial, accessibility sign-off, confirmation replay or live widget proof here. Removing these independent source files reverses the slice.

## Guarded compact WebView replay

`--draft-smoke-adaptive-catalog-ui` is a lazy installed WebView fixture. It requires the disposable marker, its exact mode and a ready engine. The two commands only permit the probe and a closed, Boolean observation summary. The native launcher requires no additional arguments, resizes the window to 390×520, and never opens the ordinary workspace. The offline pre-seed gate also refuses the same command without the marker.

In this fixture two local, explicitly scoped synthetic records render through the real static React component. The twenty candidate validators are exercised, without enabling any candidate in ordinary runtime. The replay checks compact overflow, initial and Escape return focus, guarded no-read rejection, escaped source text without generated controls, fixed authored protections and unknowns outside the generated area, stale-revision fallback, and the capability toggle. The launcher and test controls are authored outside that subtree; they cannot approve, send or change a policy. This is a benign fixture, not native owner-data persistence, a remote model, a live widget or production permission. The package must pass its actual installed offline run before reporting qualification.
