(() => {
  const { node, append, link, button, heading, control, selector, field, status, panel,
    recorded, summary, titled, api, run, tableRegion } = window.workbenchUI;

  function chip(value) {
    return node("span", value, "ops-chip");
  }

  async function request(work, indicator, action, progress) {
    work.disabled = true;
    try {
      await run(indicator, progress, action);
    } finally {
      work.disabled = false;
    }
  }

  window.views.jobs = async (main) => {
    heading(main, "Graph updates", "Give an external agent access to approved files, then review its proposed graph changes here.");
    const upload = field("file");
    upload.accept = ".json,application/json";
    const notice = status();
    const stage = node("ol", undefined, "ops-steps");
    const steps = ["Submit", "Validate", "Review", "Apply", "Inspect"].map((title) => node("li", title));
    stage.append(...steps);
    function advance(index) {
      steps.forEach((step, i) => {
        if (i === index) step.setAttribute("aria-current", "step");
        else step.removeAttribute("aria-current");
      });
    }
    advance(0);
    const results = panel("ops-review");
    results.hidden = true;
    const ledger = titled("Applied proposals");
    const guide = append(node("details"), node("summary", "Prepare a proposal"),
      node("p", "Ask your agent to provide snapshot hashes and cited lines. You can validate the JSON locally before submitting it here."),
      node("code", "python3 -m productbrain graph validate proposal.json"));
    function showErrors(result, dest) {
      const entries = (result.errors || []).map((issue) => node("li", `${issue.item || "Proposal"} · ${issue.message}`));
      if (entries.length) dest.append(append(node("ul", undefined, "ops-warning"), ...entries));
    }
    async function refresh() {
      const { jobs = [] } = await api("jobs");
      ledger.replaceChildren(node("h2", "Applied proposals"));
      if (!jobs.length) ledger.append(summary("No proposals applied. Previewed proposals stay on this page until applied."));
      for (const job of jobs) {
        const entry = append(node("details", undefined, "ops-job"),
          node("summary", job.proposal_id), summary(recorded(job.applied_at)));
        const counts = node("div", undefined, "ops-chips");
        for (const [key, label] of [["accepted_ids", "accepted"], ["rejected_ids", "rejected"], ["deferred_ids", "deferred"]]) {
          if (Array.isArray(job[key])) counts.append(chip(`${job[key].length} ${label}`));
        }
        entry.append(counts);
        if (job.accepted_ids?.length) entry.append(summary(job.accepted_ids.join(", ")));
        ledger.append(entry);
      }
    }
    const validate = button("Validate proposal", () => request(validate, notice, async () => {
      advance(1);
      results.hidden = true;
      if (!upload.files.length) throw Error("Choose a proposal JSON file.");
      const file = upload.files[0];
      let proposal;
      try { proposal = JSON.parse(await file.text()); }
      catch { throw Error("This file is not valid JSON. Choose a corrected proposal."); }
      const result = await api("jobs/preview", { proposal });
      if (upload.files[0] !== file) return;
      results.hidden = false;
      results.replaceChildren(node("h2", "Review changes"));
      if (result.status !== "ok") {
        notice.textContent = "Validation failed. Correct the listed issues and submit the proposal again.";
        showErrors(result, results);
        return;
      }
      advance(2);
      notice.textContent = "Snapshot hashes and evidence spans passed validation. Review the proposed interpretation before applying.";
      const meta = node("div", undefined, "ops-chips");
      for (const [type, amount] of Object.entries(result.counts || {})) meta.append(chip(`${amount} ${type}`));
      results.append(meta);
      if (proposal.scope) results.append(summary(`Declared scope · ${proposal.scope.root_label} · ${proposal.scope.allowed_paths.join(", ")}`));
      for (const warning of result.warnings || []) results.append(node("p", warning, "ops-warning"));
      const decisions = new Map();
      const grouped = new Map();
      for (const item of result.items || []) {
        if (!grouped.has(item.category)) grouped.set(item.category, []);
        grouped.get(item.category).push(item);
      }
      const selected = status();
      const receipt = status();
      const outcome = node("div");
      const dialog = node("dialog", undefined, "ops-dialog");
      const confirmation = node("p");
      const cancel = button("Cancel", () => dialog.close());
      const commit = button("Apply reviewed items", async () => {
        dialog.close();
        advance(3);
        const accepted_ids = idsFor("accept");
        const rejected_ids = idsFor("reject");
        await request(open, receipt, async () => {
          const response = await api("jobs/apply", { proposal, accepted_ids, rejected_ids });
          outcome.replaceChildren();
          if (!["ok", "duplicate"].includes(response.status)) {
            advance(2);
            receipt.textContent = "Changes could not be applied.";
            showErrors(response, outcome);
            return;
          }
          advance(4);
          receipt.textContent = response.status === "duplicate" ? "Already applied. The existing receipt was returned."
            : `${response.imported} records written · ${response.accepted_ids?.length ?? accepted_ids.length} accepted · ${response.rejected_ids?.length ?? rejected_ids.length} rejected · ${response.deferred_ids?.length ?? 0} deferred`;
          outcome.append(append(node("div", undefined, "ops-chips"), link("Inspect graph", "/graph"), link("Open timeline", "/timeline")));
          if (response.accepted_ids?.length) outcome.append(summary(`Accepted items · ${response.accepted_ids.join(", ")}`));
          await refresh();
        }, "Applying reviewed changes…");
        update();
      });
      dialog.setAttribute("aria-label", "Confirm graph update");
      dialog.append(node("h2", "Apply reviewed changes?"), confirmation,
        append(node("div", undefined, "ops-actions"), cancel, commit));
      const open = button("Apply accepted changes", () => {
        confirmation.textContent = `Apply ${idsFor("accept").length} accepted items to the graph? This records your review and updates the local workspace.`;
        dialog.showModal();
        cancel.focus();
      });
      function idsFor(value) {
        return [...decisions].filter(([, choice]) => choice.value === value).map(([id]) => id);
      }
      function update() {
        const accepted = idsFor("accept").length;
        open.disabled = !accepted;
        selected.textContent = `${accepted} accepted · ${idsFor("reject").length} rejected · ${idsFor("defer").length} deferred`;
      }
      for (const [category, items] of grouped) {
        const group = append(node("section", undefined, "ops-review-group"), node("h3", `${category[0].toUpperCase()}${category.slice(1)} · ${items.length}`));
        for (const item of items) {
          const choice = selector([["defer", "Defer"], ["accept", "Accept"], ["reject", "Reject"]]);
          choice.value = item.status === "inferred" ? "defer" : "accept";
          choice.addEventListener("change", update);
          decisions.set(item.id, choice);
          const evidence = append(node("details"), node("summary", "Inspect cited lines"));
          for (const span of item.evidence || []) {
            const manifest = proposal.sources.find((source) => source.id === span.source_id);
            evidence.append(summary(`${manifest?.relative_path || span.source_id} · lines ${span.start_line}–${span.end_line}`),
              node("blockquote", span.quote));
          }
          const itemBody = append(node("div", undefined, "ops-item-body"), node("h4", item.label),
            append(node("div", undefined, "ops-chips"), chip(item.change), chip(item.status.replaceAll("_", " "))), evidence);
          group.append(append(node("article", undefined, "ops-review-item"), itemBody, control(`Review ${item.label}`, choice)));
        }
        results.append(group);
      }
      results.append(append(node("div", undefined, "ops-review-actions"), selected, open), receipt, outcome, dialog);
      update();
    }, "Validating proposal…"));
    upload.addEventListener("change", () => {
      advance(0);
      results.hidden = true;
      notice.textContent = "";
    });
    append(main, stage, append(panel(), control("Proposal JSON", upload), validate, notice, guide), results, ledger);
    try { await refresh(); }
    catch (error) { ledger.append(summary(error.message)); }
  };

  const metrics = [
    ["queries", "Queries", "count", "Number of benchmark questions"],
    ["recall_at_k", "Recall", "proportion", "Share of expected evidence retrieved within the evidence budget"],
    ["precision_at_k", "Precision", "proportion", "Share of evidence slots containing expected evidence"],
    ["mrr", "MRR", "score", "Mean reciprocal rank of the first correct result"],
    ["citation_correctness", "Exact citations", "proportion", "Share of returned citations matching the stored excerpt"],
    ["status_accuracy", "Answer status", "proportion", "Share of answer statuses matching the expected status"],
    ["historical_temporal_accuracy", "Historical accuracy", "proportion", "Share of historical checks passed"],
    ["median_context_bytes", "Median context", "bytes", "Median encoded result size"],
    ["median_latency_ms", "Median latency", "ms", "Median elapsed query time"],
    ["provider_api_cost_usd", "Provider API cost", "usd", "Provider API cost in US dollars"],
  ];
  const modeLabel = (value) => value.replaceAll("_", " ");
  function display(value, unit) {
    if (!Number.isFinite(value)) return "Not recorded";
    if (unit === "proportion") return new Intl.NumberFormat(undefined, {style:"percent", maximumFractionDigits:2}).format(value);
    const formatted = new Intl.NumberFormat(undefined, {maximumFractionDigits:4}).format(value);
    if (unit === "usd") return `$${formatted}`;
    if (unit === "ms") return `${formatted} ms`;
    if (unit === "bytes") return `${formatted} B`;
    return formatted;
  }

  function renderReport(dest, report) {
    const modes = Object.entries(report.summary);
    const limit = report.settings?.context_budget?.evidence_limit;
    const charts = node("div", undefined, "ops-charts");
    for (const [key, name, unit, description] of metrics.filter(([key]) =>
      ["recall_at_k", "precision_at_k", "mrr", "historical_temporal_accuracy"].includes(key))) {
      const chart = titled(name, summary(description));
      for (const [mode, measurements] of modes) {
        const value = measurements[key];
        const bar = node("progress");
        bar.max = 1;
        if (Number.isFinite(value)) bar.value = value;
        bar.setAttribute("aria-hidden", "true");
        chart.append(append(node("div", undefined, "ops-bar-row"),
          node("span", modeLabel(mode)), Number.isFinite(value) ? bar : node("span"),
          node("strong", display(value, unit))));
      }
      charts.append(chart);
    }
    const table = node("table");
    table.append(node("caption", "Current run metrics by retrieval mode"));
    const cells = [node("th", "Metric"), ...modes.map(([mode]) => node("th", modeLabel(mode)))];
    cells.forEach((cell) => { cell.scope = "col"; });
    table.append(append(node("thead"), append(node("tr"), ...cells)));
    const body = node("tbody");
    for (const [key, name, unit, description] of metrics) {
      const label = node("th", name);
      label.scope = "row";
      label.title = description;
      body.append(append(node("tr"), label, ...modes.map(([, data]) => {
        const cell = node("td", display(data[key], unit));
        if (Number.isFinite(data[key])) cell.dataset.value = data[key];
        return cell;
      })));
    }
    table.append(body);
    const tableWrap = tableRegion(table, "Comparison table", "ops-table-scroll");

    const cases = titled("Per-query evidence");
    const caseFilter = selector(modes.map(([mode]) => [mode, modeLabel(mode)]));
    const caseBody = node("div");
    cases.append(control("Retrieval mode", caseFilter), caseBody);
    function renderCases() {
      const rows = (report.results || []).filter((row) => row.mode === caseFilter.value);
      caseBody.replaceChildren();
      if (!rows.length) caseBody.append(summary("No per-query evidence recorded."));
      for (const row of rows) {
        const detail = append(node("details", undefined, "ops-case"),
          node("summary", row.question || row.id), summary(`${row.snapshot} · Effective cutoff ${row.as_of || "not set"}`));
        const counts = append(node("div", undefined, "ops-chips"),
          chip(row.status_matches ? "Status matched" : "Status mismatch"),
          chip(`${row.citation_matches}/${row.citation_count} exact citations`));
        if (row.historical_temporal_correct !== null && row.historical_temporal_correct !== undefined)
          counts.append(chip(row.historical_temporal_correct ? "Historical check passed" : "Historical check failed"));
        detail.append(counts, summary(`Expected evidence · ${row.gold_source_ids?.join(", ") || "None"}`));
        if (row.missing_gold_source_ids?.length) detail.append(summary(`Missing evidence · ${row.missing_gold_source_ids.join(", ")}`));
        if (row.future_or_undated_evidence?.length) detail.append(summary(`Future or undated evidence · ${row.future_or_undated_evidence.join(", ")}`));
        const ranks = node("ol");
        for (const item of row.ranked_evidence || []) {
          const citation = append(node("details"), node("summary", `${item.title || item.source_id} · ${item.source_id} #${item.span_id}`),
            node("blockquote", item.quote));
          ranks.append(append(node("li"), citation));
        }
        detail.append(ranks);
        caseBody.append(detail);
      }
    }
    caseFilter.addEventListener("change", renderCases);
    renderCases();
    const file = button("Download current run JSON", () => {
      const href = URL.createObjectURL(new Blob([JSON.stringify(report, null, 2)], {type:"application/json"}));
      const anchor = link("Raw evaluation data", href);
      anchor.download = "productbrain-evaluation.json";
      anchor.click();
      setTimeout(() => URL.revokeObjectURL(href), 1000);
    });
    const info = titled("Current run", summary(`${recorded(report.completed_at)} · Evidence budget ${limit ?? "not recorded"} · ${modes[0]?.[1].queries ?? "Unknown"} queries per mode`),
      summary(`Synthetic reference corpus · ${report.environment?.system || "Unknown system"} · Python ${report.environment?.python || "not recorded"}`), file);
    const provenance = append(node("details"), node("summary", "Dataset and method"),
      ...Object.entries(report.fixture_sha256 || {}).map(([key, hash]) => summary(`${key} · SHA-256 ${hash}`)),
      ...Object.entries(report.settings || {}).map(([key, value]) => summary(`${key.replaceAll("_", " ")} · ${JSON.stringify(value)}`)),
      ...((report.limitations || []).map((value) => summary(value))));
    if (report.run_id) provenance.append(summary(`Run ID · ${report.run_id}`));
    info.append(provenance);
    dest.replaceChildren(info, charts, append(panel(), tableWrap), cases);
  }

  window.views.evaluation = (main) => {
    heading(main, "Retrieval evaluation", "Compare retrieval modes on a small synthetic benchmark shared with development. The questions are not held out.");
    const progress = status();
    const results = node("div", undefined, "ops-run");
    const launch = button("Run reference evaluation", () => request(launch, progress, async () => {
      const report = await api("evaluation", {}, 4);
      if (!report.summary) throw Error("The evaluation returned no results. Try again.");
      renderReport(results, report);
      progress.textContent = "Reference evaluation completed.";
    }, "Running reference evaluation…"));
    results.append(titled("Current run", summary("Run the reference evaluation to compare modes. Only this visit’s result is shown.")));
    append(main, append(node("div", undefined, "ops-actions"), launch, progress), results,
      titled("Reproduce locally", node("code", "python3 -m productbrain evaluate")));
  };
})();
