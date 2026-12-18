# ProductBrain Decision Lab

Run `productbrain serve` and open its local address to start Decision Lab.
You can also open `decision-lab/index.html` directly; the standalone
workspace doesn't need a database, account or provider. The separate landing
page is available at `/landing.html`.

The previous React evidence workbench is still available at `/chat`, with
existing deep links, or as a separate launch with `productbrain serve --workbench`.
Use `productbrain serve --legacy` for the native compatibility workbench.
Package builds include both workbenches and the standalone assets. For
side-by-side testing, pass an explicit disposable `--db` path to compatibility
commands. Opening Decision Lab itself doesn't open or initialize that database.

## Paper & Iris

- **Entry:** one editable question, manual Add a case, and Open decision.
- **Draft:** editable intent, paired manual cases, and conditions on demand.
- **Worked example:** fictional Today / Proposed comparison, reversible choices
  and an exact-passage drawer. This example is isolated: it never modifies the
  active draft, infers policy, or creates an accepted decision.
- **File review:** preview exact private bytes before download; explicitly
  confirm replacement of an existing draft. Files use the existing v1 format.

The native `dialog`, `details`, and form controls keep the standalone entry
independent of React. The legacy React component family remains unchanged.
The vendored Latin fonts are the exact files from the already-pinned Fontsource
dependencies, under the [Geist OFL](../web/public/assets/geist-OFL.txt) and
[Newsreader OFL](../web/public/assets/newsreader-OFL.txt). Other character sets
use system fallbacks.

Run the regression with `python decision-lab/test_browser.py` using Playwright
and installed Chromium. Set `CHROMIUM_PATH` for a non-default executable.

A case may have a private, typed basis note. Recording observed behavior, a
reported rule, a request, or a suggestion never fills the proposed outcome.
Case duplication does not copy the basis to a new audience. Drafts with a basis
save as v2; drafts without one still use v1. The current app can reopen both.
The earlier v1-only build cannot open a v2 file.

Optional case safeguards say what to keep and what to prevent. They stay
attached to the original case when a new audience is added; they do not
set, enforce, or approve outcomes. Drafts with safeguards use v3. A draft
that needs only v1 or v2 still saves in that format. All three can be opened.

Claim comparisons are optional. Each claim has its own condition and basis.
A conflict appears only after a person identifies the shared audience and marks
the claims incompatible. Changing a claim or its basis clears that assessment;
changing a condition also clears the audience check. The proposed outcome is
never filled from either claim. Saved comparisons use v4; v1–v3 remain readable.

An open question may have two possible answers. Nothing is preselected, and
“Leave open” is stored separately from a draft answer. An edited question or
edited selected answer asks for a new choice. Choosing an answer does not fill
the case outcome or approve knowledge. Questions save as v5; v1–v4 remain
readable.

When there are two cases, pin one as the unchanged reference. Capture who it
covers and what they should retain first. A pin describes your comparison;
it does not verify behavior. Changing that case unpins it. Editing the
other case leaves the reference intact. Pinned drafts use v6.

Use “Check for a missing case” to turn a concern about permissions, billing,
timing, or retries into an editable question. It never overwrites a question,
selects an answer, or assumes a rule for charging. It uses the existing draft
format for open questions.

“Try two outcomes” keeps a pair of alternatives next to the current draft
outcome. Typing or discarding a trial never overwrites the current outcome or
the other trial. The last discard can be undone in this tab until its field is edited, the page
reloads, or another draft is opened. Files with trial text use v7.

Use “Record a choice” to keep a draft choice, why it was made, what was
ruled out and what could reverse it. It does not change outcomes, approve
policy or resolve questions on this or another case. Draft notes use v8.

“Preview brief” shows a readable summary and, on demand, the exact Markdown.
The table conveys scope, controls and uncertainty without a model or
account. It omits detailed working notes and is not a restorable draft.
The table uses GitHub Flavored Markdown (GFM); literal pipes, HTML and line
breaks stay inside their cells there. A blank outcome is “No outcome entered,”
not a decision to leave it open.

Products are optional. The original ungrouped draft is kept separately.
Each product gets its own local draft, even if two products have the same
name. The chooser shows distinct product numbers. Opening a file explicitly
confirms the destination when a product is active. Both downloads include
only the current draft, not the product list. This tab is not a backup;
download a decision file to keep a copy.

The draft shows “Saved for this tab” after a successful browser save.
If storage is blocked or a write fails, edits stay available in the current
page and you can review and download a recovery copy without creating a case.
A failed write does not erase the previous saved draft; a reload restores
that copy when storage is readable. Files still use the same portable format.

From the private file review, you can keep a version in the active product’s
tab history without downloading anything. The history stores exact bytes and
checks their digest before opening. A version can be inspected without replacing
your working draft. To continue from a specific version, open it as a draft.
The parent is recorded only when you explicitly save or open a version in the
current page; after a reload, open a saved version again to link a successor.
A digest checks stored content, not who approved it. History is limited and
local to this browser tab; keep a separate downloaded decision file for backup.

Saved versions are shown most recent first with the title and save time.
“Open” confirms that the working draft will be replaced, verifies the original
content, and returns to the case that was selected when the version was kept.
Older versions without a saved selection open at the first case.

Under a case’s basis, “Document dates” keeps the document, effective and
claimed receipt dates separate. Attaching a UTF-8 text or Markdown file adds
its exact bytes (up to 8 KiB) and the current attachment time to the private
draft. Reopened portable copies distinguish their original timestamp
(unverified here) from the actual time the decision file is opened in this
tab. The dates don’t imply delivery, policy approval or historical system
knowledge. Drafts using document dates or an attachment use v9.

A dated document alone leaves receipt unknown. A receipt claim needs a named
recipient, a date and a delivery-record reference. This is reported delivery
to that recipient only, not proof of team-wide awareness, understanding or
policy approval. References are not automatically opened or verified. Earlier
v9 date-only notes stay visible but do not count as a receipt. Drafts with a
receipt claim use v10.

A case can attach an exact passage from its original text attachment. Choose
the first and last line, both inclusive. Opening verifies the original
source bytes against their stored digest before showing or downloading the
passage. A revised copy is kept separately and does not change the attached
passage or inherit the original dates or receipt. Exact file and passage bytes
preserve line endings. This is integrity checking, not source authentication.
Drafts with an attached passage use v11; existing drafts remain readable.

Record an evidence role and an optional origin reference independently of the
case outcome. Identical nonempty references in two cases count as one origin
(outer whitespace and Unicode canonical spelling differences are ignored).
Related-but-different references are not merged. The role is reported by the
draft author, not proof of authority, and a repeated request never grants
access. Drafts with an origin note use v12.

Preview a saved version to review its intent. “Confirm these outcomes”
records an explicit local confirmation for that version in the current
product and browser tab. Blank outcomes and open questions stay open.
The confirmation does not edit the working draft, identify an account
owner, or approve any product knowledge. It is not exported: opening a
file, even an exact copy, starts a working draft, and keeping that draft
creates a separate unconfirmed version.

To use a saved version as a comparison baseline, preview it and choose
“Compare with working draft.” This doesn’t open it as a draft, change its
confirmation, or set a parent. Choose another version or clear the comparison
without changing either copy. The comparison selection belongs to the active
product and lasts until the page reloads.

The comparison pairs cases by their saved identity, not their name or order.
It shows the saved and working outcomes as entered. A renamed case keeps its
pair and shows its saved name; unrelated cases aren’t paired by resemblance.

A case can be added or removed, or its entered outcome can change or stay
unchanged. If either side of a matched case lacks an outcome, the comparison
shows “Unresolved,” even if both are empty. An added case can also be
unresolved. These labels compare draft text, not policy or permission.

From a saved-version comparison, “Apply selected edits” can create a separate
local revision. It offers only changed condition, action, and expectation
fields for cases matched by saved identity. Review exact before and resulting
text, then explicitly select fields to keep. Other fields and unmatched cases
come from the immutable selected version; open outcomes remain unresolved.
Saving appends one revision based on that saved version and does not alter the
working draft or imply adoption. Cancel and stale or failed saves leave history
and the draft unchanged. Reopen the new revision later from Saved versions.

“Try a rule” tests one explicitly named included cohort and an optional
excluded cohort. Report each membership rather than inferring it from a
customer label. A known exclusion wins even when the included cohort matches;
a missing membership or unassessed exclusion stays open where it matters.
These checks are temporary and don’t change the draft, exports, or permissions.

The temporary time check uses an explicitly entered UTC instant, not the
browser’s time zone or clock. The start is inclusive and expiry exclusive.
An intentionally open bound is distinct from an unknown one. The output is
only a time check and never means that the rule is approved or in force.

Recurring cancellation previews keep the next occurrence, later occurrences,
and a separate one-off event distinct. “Not decided” previews no cancellation;
“Only the next occurrence” leaves later occurrences scheduled. The preview
does not contact or modify a scheduler.

## Frontend and landing page

Open [landing.html](landing.html) for the brand page or [index.html](index.html)
to go directly to the offline workspace. Keep both HTML files and the
`fonts/` and `media/` folders together if sharing the full preview. The landing link to the
worked example does not replace a draft. Run `python decision-lab/test_landing.py`
with Playwright and Chromium alongside the workspace regression.

Use [Scrolltide AI Studio](https://github.com/scrolltide/ai-studio-skill) as
ongoing frontend guidance (reviewed source: `c8f31ea93ee21ffc1531f7acdcc9a76d9775f062`).
Keep the Paper & Iris identity; use its single-scroll-moment and checkpoint
method where the content benefits. The landing page uses the drawn-path idea
with original ProductBrain markup and native scrolling. In the decision editor
prioritize legible state, fast direct manipulation, and stable keyboard focus
over animation. Check desktop and phone at each meaningful state, not just the
top. Preserve a static/reduced-motion rendering and the no-network workspace.

The default **Focus** view keeps the case index next to one editable case.
**Case**, **Evidence**, and **Choices** only change what is shown. **All cases**
keeps both cases on the same page. With a baseline selected, the editor shows
that case's saved outcome beside the working outcome; this doesn't change either
version. The landing page illustrates the finished-product direction with a
fictional case. Agent handoff and build review are labeled as planned, not live.
The first scene and its three chapter stops use native scroll, layered parallax,
and a changing decision annotation with no CDN or added runtime dependencies.
The prototype proof uses actual browser captures with disposable data.
Verify opening, midpoint, exit, mobile, and reduced motion when editing it. Run `python decision-lab/test_desk.py`
for default-workspace keyboard, comparison, and preservation checks.


The landing page includes fit examples and answers about prototype availability,
local storage, and approval. `media/sample-decision-brief.md` is a real
Decision Lab Markdown export using fictional cases. Its illustrated excerpt
is for reading; the download is the exact Markdown file, not a restorable or
approved decision. Keep the video-first landing story separate from workspace
changes when updating it.
The sample download embeds that exact file because a relative attachment link
opens as text (rather than downloading) in Chromium's `file:` preview.
The browser test checks the download against the tracked source byte for byte.

The focused workspace opens a populated case as a **decision canvas** after
reload or import. New cases start in the editor. Select a clause to edit that
field directly, or use **Edit case** and **Back to canvas**. Existing Evidence,
Choices, and All cases views remain available. The focused baseline shows
the current case’s saved outcome; **Show all outcomes** expands the full
comparison. View and motion changes do not edit a draft, approve intent, or
infer outcomes. Run `python decision-lab/test_canvas.py` for direct editing,
keyboard focus, browser storage integrity, motion preference, and reflow.

In the saved-version comparison, open a case’s **Inspect condition and
action** details to see the exact saved and working context. A condition or
action edit is marked even when the expectation text is unchanged. A
wording difference is not a finding about actual behavior. **Focus** keeps
the saved outcome in place and puts this detail under **Show all outcomes**;
**All cases** shows the full comparison. Inspection never changes either
version. Run `python decision-lab/test_comparison.py` for both layouts,
exact wording, keyboard use and narrow reflow.

Under **Try a rule**, **Compare two rules** is an offline check for explicit
allow/block disagreements about one case, action, and resource. Only two rules
both reported as approved and applicable can yield a conflict; a later request
does not pick a winner. Load the fictional example to see this with two
quoted rules, or enter your own exact excerpts and source references. This
tool does not verify approval, save rules, or execute anything. Changing the
scope clears applicability; replacing an excerpt or its reference clears the
affected rule’s previous classifications. Run
`python decision-lab/test_conflicts.py` for the matched, unaffected, and
unresolved controls.

### Replay the what-if workflow

Run `python decision-lab/test_what_if.py` with Playwright and Chromium (set
`CHROMIUM_PATH` if needed). This uses two fictional two-case decisions:
guest commenting paired first with a protected paid editor and then with an
offline guest whose outcome remains open. It verifies the exact selected
revision, reopens it, downloads the reviewed file, then reopens the downloaded
bytes in a fresh browser context with networking disabled. A portable card
currently holds at most two cases; this is not a three-case workspace.

**Share selected cases** creates a local JSON handoff preview, separate from
the full decision file or Markdown brief. Nothing is preselected. Include
only the cases and individual notes the recipient needs. The exact packet
omits the decision title, saved history, case IDs, unselected notes, and
evidence, but chosen free text can still contain private details. Open
outcomes remain open, and the packet is a proposal, not approval. No agent
is invoked and nothing is sent. Run `python decision-lab/test_share_packet.py`
to verify the local download matches the preview and omits unrelated data.

The handoff download now requires a check of the exact outgoing text. Use
**Find in packet** for an exact string, such as a known internal identifier;
it doesn’t scan for unknown sensitive information. If a selected note
contains an identifier, uncheck the note and build a new preview. Any
selection or rebuilt preview clears the previous review. A no-match result
does not establish that a file is safe to share.

A handoff is a UTF-8 text file: a JSON manifest, one blank line, then the
exact selected JSON payload. Its SHA-256 checksum covers every UTF-8 payload
byte, including the final newline. The manifest and payload repeat the
opaque revision reference and selected case IDs; omitted IDs and full draft
contents are not included. The reference identifies an exact draft snapshot
in the current workspace session, not a signed or globally persistent
identity. Use **Check a downloaded packet** to compare the header and payload
and detect edits. Matching verifies integrity against the included checksum,
not authorship, trust, or approval. Portable decision files are unchanged.

Choose **Ask for a critique** to include a read-only request for one
consequential gap and, if supported by the selected cases, one unaffected
control. A complete case can return no finding. Case text and notes are
data, not permissions to act. The request is part of the exact reviewed
packet; changing its purpose clears review. ProductBrain does not invoke an
agent, open a repository or apply an agent’s suggestions here.

**Prepare a build plan** adds proposed behavior checks for selected cases
with a written expectation, audience, condition, and action. Opt in to
the relevant safeguards to carry expected, protected and forbidden behavior
together. Missing safeguards remain unknown. Open or incomplete cases are
listed outside the plan, not substituted with implementation defaults.
Preview and review the exact packet before downloading. It remains a draft
proposal, not approval to implement.

With a packet preview open, **Read an agent reply** lets you paste text for
local review. Structured reply JSON uses `productbrain.handoff-reply.v1`,
the packet revision and checksum, `findings` of `{caseId,text}`, and an
optional control represented by a case ID or null. Only cases included in
the packet can match. Unknown IDs and plain prose remain unlinked; a
malformed replacement does not remove the previous review. No reply
changes the decision, confirms intent, starts a provider, or grants
permission to act. Closing the preview clears the local review view.

A structured reply must repeat both the exact packet’s revision and its
selected payload checksum to match. The same case ID is not enough: a reply
for a different revision or different selection remains visible as history
and cannot clear the current decision. Changing packet purpose or notes
can make an old reply historical even when the revision reference stays the
same. Matching still does not verify evidence, identity, or approval.

`python decision-lab/test_retrieval_replay.py` freezes two development-only
failure shapes: a payment-recovery conflict must not block renewal
cancellation, and retrieving the right reminder policy does not guarantee
the correct next-versus-series verdict. The real recovery conflict is a
positive control. These tests describe recorded failure modes using fictional
fixtures; they do not rerun a model, change ranking, or score a holdout.

**Decision sources** lets a draft use only explicitly chosen local text/
Markdown notes or verified versions from the current product. Draft contents,
saved history, and user approval are not modified. Versions show a number
until explicitly allowed; other products are not scanned. Unsupported or
oversized notes are rejected before their bytes are read. In this increment
the dialog defines the source boundary; no ranking or model runs. Removals,
product and draft changes, and a page reload clear the applicable scope.
Run `python decision-lab/test_source_scope.py` for the offline authorization,
isolation, keyboard, and reflow checks.

**Find an exact reference** searches only allowed sources. Use a version
or case ID, an exact case or note name, or a link such as
`Policy.md#L2-L3`. A saved case ID stays stable when its label changes.
An allowed saved version exposes only the exact cited passage, after the
source digest matches; it does not expose neighboring uncited lines through
the link. Notes retain their line endings. Exact results don’t imply that
a source is current policy or approved. No fuzzy matching runs here.

The optional **Limit by date** fields are independent. Recorded-by uses
the browser’s saved-version time or the time you chose a note, not a document
date or a claim that someone received it. Effective-by checks the case’s
explicit effective date independently; notes with no effective date stay out
if that limit is set. UTC dates include the named day. These filters run before
matching and counting, so later or unknown records don't appear in historical
snippets. The source picker remains the separate authorization list.

**Limit by action** matches the exact case action in allowed saved versions
before showing evidence. Untyped note text cannot be treated as an action
match. In **Compare two rules**, declare the action each quoted rule covers.
An opposing pair about payment recovery is not a conflict about renewal
cancellation or a reminder. This check compares explicit labels; it does
not infer semantic equivalence, verify a reviewer’s classification, or
decide how to resolve an applicable conflict.

To inspect a closed legacy workspace backup before considering conversion,
run `productbrain legacy-dry-run /path/to/disposable-backup.sqlite3` locally.
It inventories legacy source versions without opening the original in SQLite.
Decision records are candidates for a separate draft, never approved outcomes.
Multiple versions require an exact choice. Evidence-only records, invalid
versions and unmapped storage stay in the backup. The command rejects WAL,
shared-memory or journal sidecars; use a closed backup, not a live database.
The report contains local source identifiers; do not share it unreviewed.

After a successful dry run, explicitly choose one or two exact version IDs.
Use `productbrain legacy-draft BACKUP --source-sha256 HASH --version-id VERSION --out NEW-DRAFT.json`
(repeat the version flag for a second case). This creates only a new file.
It refuses an existing output, stale backup hash, and non-decision records.
Open the file in Decision Lab after review. The original passage stays exact,
while the expected outcome and other unmapped fields are open; the legacy
record never becomes an approval.
