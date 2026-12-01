(() => {
  const { node, append, link, button, heading, control, selector, field, status, panel,
    dateText, recorded, sourceLink, filters, summary, api, run, metadata, tableRegion, setStatus } = window.workbenchUI;
  const pageSize = 24;
  const count = (number, label) => `${number} ${label}${number === 1 ? "" : "s"}`;
  function inspectEvidence(row) {
    const citation = sourceLink(row);
    citation.textContent = "View source";
    citation.setAttribute("aria-label", `View source for ${row.title}`);
    return citation;
  }
  const value = (key) => new URL(location.href).searchParams.get(key) || "";
  function updateURL(values) {
    const target = new URL(location.href);
    for (const [key, data] of Object.entries(values)) {
      if (data) target.searchParams.set(key, data);
      else target.searchParams.delete(key);
    }
    history.replaceState(null, "", target);
  }

  function table(caption, columns, rows) {
    const grid = node("table", undefined, "ev-table");
    const titles = columns.map((title) => Object.assign(node("th", title), { scope: "col" }));
    append(grid, node("caption", caption), append(node("thead"), append(node("tr"), ...titles)),
      append(node("tbody"), ...rows.map((cells) => append(node("tr"), ...cells.map((cell) =>
        append(node("td"), cell))))));
    return tableRegion(grid, caption, "ev-table-wrap");
  }

  function pagination(total, page, change) {
    const last = Math.max(1, Math.ceil(total / pageSize));
    const back = button("Previous", () => change(page - 1));
    const next = button("Next", () => change(page + 1));
    back.disabled = page === 1;
    next.disabled = page === last;
    return append(node("div", undefined, "ev-pagination"), back,
      node("span", `Page ${page} of ${last}`), next);
  }

  function subject(row) {
    return row.edges?.find((edge) => edge.type === "SUPERSEDES")?.from
      || Object.keys(row.entities || {})[0];
  }

  function lifecycleLabel(row) {
    if (row.lifecycle === "superseded") return "Superseded";
    if (row.lifecycle === "previous") return "Previous revision";
    if (row.lifecycle === "unknown") return "Effective date unknown";
    return row.state ? row.state.charAt(0).toUpperCase() + row.state.slice(1) : "In effect";
  }

  async function timelineQuery(asOf, recordedBy, signal) {
    const query = new URLSearchParams();
    if (asOf) query.set("as_of", asOf);
    if (recordedBy) query.set("recorded_as_of", recordedBy);
    const payload = await api(`timeline?${query}`, undefined, 2, { signal });
    return payload.events;
  }

  window.views.timeline = async (main) => {
    heading(main, "Decision timeline", "Trace product changes and inspect what was known at each point.");
    const search = field("search", value("decision"));
    const basis = selector([["date", "Effective date"], ["recorded_at", "Recorded time"]]);
    basis.value = value("basis") === "recorded_at" ? "recorded_at" : "date";
    const lifecycle = selector([["", "All decisions"], ["superseded", "Superseded"],
      ["current", "In effect"], ["previous", "Previous revision"], ["unknown", "Effective date unknown"]]);
    lifecycle.value = value("lifecycle");
    const kind = selector([["", "All source types"]]);
    const effective = field("date", value("as_of"));
    const known = field("date", value("recorded_as_of"));
    const from = field("date", value("from"));
    const view = selector([["lane", "Chronology"], ["table", "Table"]]);
    view.value = value("view") === "table" ? "table" : "lane";
    const report = status();
    const events = panel("ev-results");
    const inspector = panel("ev-inspector");
    inspector.hidden = true;
    const more = append(node("details", undefined, "ev-tools"), node("summary", "Dates and source type"),
      append(filters(), control("Effective from", from), control("Effective as of", effective),
        control("Recorded by", known), control("Source type", kind)));
    more.open = Boolean(effective.value || known.value || from.value || value("type"));
    let rows = [];
    let page = 1;
    let request;
    function inspect(row) {
      inspector.hidden = false;
      const close = button("Close decision details", () => { inspector.hidden = true; search.focus(); });
      const title = node("h2", row.title);
      title.tabIndex = -1;
      inspector.replaceChildren(close, title, metadata(row), summary(lifecycleLabel(row)), inspectEvidence(row));
      const key = subject(row);
      if (key) inspector.append(link("Open decision in graph", `/graph?node=${encodeURIComponent(key)}`));
      const relations = [];
      const candidates = row.related || rows.flatMap((candidate) => (candidate.edges || []).map(
        (edge) => ({ edge, source: candidate, entities: candidate.entities })));
      const seen = new Set();
      for (const { edge, source, entities } of candidates) {
        if (!["SUPERSEDES", "CONTRADICTS", "SUPPORTS"].includes(edge.type) ||
          ![edge.from, edge.to].includes(key)) continue;
        const target = edge.from === key ? edge.to : edge.from;
        const label = edge.type === "SUPERSEDES" && edge.to === key ? "Superseded by" :
          edge.type === "SUPERSEDES" ? "Supersedes" : edge.type === "SUPPORTS" ? "Support" : "Conflict";
        const signature = JSON.stringify([edge.type, target, source.version_id]);
        if (seen.has(signature)) continue;
        seen.add(signature);
        relations.push(append(node("li"), `${label} · `, link(entities?.[target] || target,
          `/timeline?decision=${encodeURIComponent(target)}&as_of=${encodeURIComponent(effective.value)}&recorded_as_of=${encodeURIComponent(known.value)}`),
          " · ", inspectEvidence(source)));
      }
      if (relations.length) inspector.append(node("h3", "Recorded relationships"), append(node("ul"), ...relations));
      title.focus();
      inspector.scrollIntoView({ block: "nearest" });
    }

    function draw() {
      const term = search.value.toLowerCase().trim();
      const visible = rows.filter((row) =>
        (!lifecycle.value || row.lifecycle === lifecycle.value) && (!kind.value || row.kind === kind.value) &&
        (!from.value || !row.date || row.date >= from.value) &&
        [row.title, ...Object.entries(row.entities || {}).flat()].join(" ").toLowerCase().includes(term));
      const date = (row) => row[basis.value] || "";
      visible.sort((a, b) => (date(a) || "9999").localeCompare(date(b) || "9999")
        || a.version_id.localeCompare(b.version_id));
      setStatus(report, `${count(visible.length, "decision record")} · ${basis.value === "date" ? "Effective date" : "Recorded time"}`);
      const slice = visible.slice((page - 1) * pageSize, page * pageSize);
      const open = (row) => button(row.title, () => inspect(row));
      events.replaceChildren();
      if (!slice.length) events.append(summary(rows.length ? "No decisions match these filters." : "No decisions in this time window."));
      else if (view.value === "table") {
        events.append(table("Decision records", ["Decision", "Effective", "Recorded", "Lifecycle", "Evidence"],
          slice.map((row) => [open(row), dateText(row.date), recorded(row.recorded_at), lifecycleLabel(row), inspectEvidence(row)])));
      } else {
        const groups = new Map();
        for (const row of slice) {
          const month = date(row).slice(0, 7) || "unknown";
          if (!groups.has(month)) groups.set(month, []);
          groups.get(month).push(row);
        }
        for (const [month, group] of groups) {
          const label = month === "unknown" ? "Unknown dates" : new Intl.DateTimeFormat(undefined,
            { month: "long", year: "numeric", timeZone: "UTC" }).format(new Date(`${month}-01T00:00:00Z`));
          const lane = append(node("section", undefined, "ev-period"),
            node("h2", label), node("span", count(group.length, "record"), "ev-count"));
          for (const row of group) {
            lane.append(append(node("article", undefined, "ev-event"),
              node("p", lifecycleLabel(row), "ev-chip"), append(node("h3"), open(row)),
              metadata(row), inspectEvidence(row)));
          }
          events.append(lane);
        }
      }
      if (visible.length > pageSize) events.append(pagination(visible.length, page, (selected) => {
        page = selected;
        draw();
        events.scrollIntoView({ block: "start" });
      }));
    }

    function persist() {
      updateURL({ decision: search.value, basis: basis.value === "date" ? "" : basis.value,
        lifecycle: lifecycle.value, as_of: effective.value, recorded_as_of: known.value,
        from: from.value, view: view.value === "lane" ? "" : view.value, type: kind.value });
    }

    async function load() {
      request?.abort();
      const active = new AbortController();
      request = active;
      setStatus(report, "Loading decision history…", "loading");
      inspector.hidden = true;
      events.replaceChildren();
      try {
        const next = await timelineQuery(effective.value, known.value, active.signal);
        if (request !== active) return;
        rows = next;
        const selected = kind.value || value("type");
        const choices = [...new Set(rows.map((row) => row.kind))].sort();
        kind.replaceChildren(...selector([["", "All source types"], ...choices.map((item) => [item, item])]).childNodes);
        kind.value = choices.includes(selected) ? selected : "";
        page = 1;
        draw();
      } catch (error) {
        if (request !== active || error.name === "AbortError") return;
        setStatus(report, error.message, "error");
        events.append(button("Retry timeline", load));
      }
    }

    const compareA = field("date");
    const compareB = field("date");
    const compareKnownA = field("date");
    const compareKnownB = field("date");
    const compareReport = status();
    const comparison = node("div");
    const compare = button("Compare history", async () => {
      comparison.replaceChildren();
      if (!compareA.value || !compareB.value || compareA.value > compareB.value) {
        compareReport.textContent = "Choose two effective dates in chronological order.";
        return;
      }
      compare.disabled = true;
      await run(compareReport, "Comparing dated views…", async () => {
        const [before, after] = await Promise.all([
          timelineQuery(compareA.value, compareKnownA.value), timelineQuery(compareB.value, compareKnownB.value),
        ]);
        const key = (row) => row.id || row.version_id;
        const atStart = new Map(before.filter((row) => row.lifecycle !== "previous").map((row) => [key(row), row]));
        const atEnd = new Map(after.filter((row) => row.lifecycle !== "previous").map((row) => [key(row), row]));
        const changes = [];
        for (const id of new Set([...atStart.keys(), ...atEnd.keys()])) {
          const earlier = atStart.get(id);
          const later = atEnd.get(id);
          const change = !earlier ? "Added to view" : !later ? "Outside second view"
            : earlier.lifecycle !== later.lifecycle ? lifecycleLabel(later)
            : earlier.version_id !== later.version_id ? "Version changed" : "Unchanged";
          if (change !== "Unchanged") changes.push([sourceLink(later || earlier),
            earlier ? lifecycleLabel(earlier) : "Outside first view",
            later ? lifecycleLabel(later) : "Outside second view", change]);
        }
        compareReport.textContent = `${before.length} records in first view · ${after.length} in second · ${changes.length} differences`;
        comparison.append(changes.length ? table("Differences across time", ["Record", "First view", "Second view", "Change"], changes)
          : summary("No recorded differences between these views."));
      });
      compare.disabled = false;
    });
    const comparePanel = append(node("details", undefined, "ev-tools"), node("summary", "Compare two points in time"),
      append(filters(), control("First effective date", compareA), control("First recorded cutoff", compareKnownA),
        control("Second effective date", compareB), control("Second recorded cutoff", compareKnownB)),
      compare, compareReport, comparison);
    const clear = button("Clear filters", () => {
      search.value = kind.value = lifecycle.value = from.value = effective.value = known.value = "";
      persist();
      load();
    });
    append(main, append(filters(), control("Find a decision", search), control("Time basis", basis),
      control("Lifecycle", lifecycle), control("View", view), clear),
      more, comparePanel, report, append(node("div", undefined, "ev-split"), events, inspector));
    for (const input of [search, basis, lifecycle, kind, from, view]) {
      input.addEventListener(input === search ? "input" : "change", () => { page = 1; persist(); draw(); });
    }
    for (const input of [effective, known]) input.addEventListener("change", () => { persist(); load(); });
    await load();
  };

  window.views.sources = async (main) => {
    heading(main, "Sources", "Browse the evidence library and open the exact record cited in an answer.");
    const query = field("search", value("q"));
    const kind = selector([["", "All source types"]]);
    const origin = selector([["", "All origins"], ["synthetic", "Synthetic"], ["agent", "Agent snapshots"],
      ["import", "Record imports"]]);
    origin.value = value("origin");
    const order = selector([["recorded", "Recently recorded"], ["title", "Title"], ["effective", "Effective date"],
      ["kind", "Source type"]]);
    order.value = value("sort") || "recorded";
    const versions = selector([["latest", "Latest versions"], ["all", "All versions"]]);
    versions.value = value("versions") === "all" ? "all" : "latest";
    const view = selector([["table", "Table"], ["list", "List"]]);
    view.value = value("view") === "list" ? "list" : "table";
    const report = status();
    const detail = panel("ev-inspector");
    detail.hidden = true;
    const listing = panel("ev-results");
    const upload = field("file");
    upload.accept = ".json,application/json";
    const importReport = status();
    const raw = append(node("details", undefined, "ev-tools"), node("summary", "Import existing ProductBrain records"),
      control("JSON record file", upload), button("Import records", () => run(importReport, "Importing records…", async () => {
        if (!upload.files.length) throw Error("Choose a JSON file.");
        const result = await api("import", { records: JSON.parse(await upload.files[0].text()) });
        importReport.textContent = `${result.imported} imported · ${result.duplicates} duplicates`;
        for (const issue of result.errors || []) importReport.append(node("span", ` Item ${issue.index}: ${issue.message}`));
        await load();
      })), importReport);
    let rows = [];
    let page = 1;
    let inspection = 0;
    const classification = (row) => [row.synthetic && "Synthetic",
      row.provenance?.relative_path ? "Agent snapshot" : "Record import"].filter(Boolean).join(" · ");
    function target(version, span = "text") {
      const next = new URL(location.href);
      next.pathname = `/sources/${encodeURIComponent(version)}`;
      next.searchParams.set("span", span);
      next.hash = "#source-excerpt";
      return `${next.pathname}${next.search}${next.hash}`;
    }

    function close() {
      inspection++;
      detail.hidden = true;
      const next = new URL(location.href);
      next.pathname = "/sources";
      next.searchParams.delete("span");
      next.hash = "";
      history.pushState(null, "", next);
      query.focus();
    }

    async function inspect(version, span) {
      const active = ++inspection;
      detail.hidden = false;
      const note = status();
      const closeButton = button("Close source details", close);
      detail.replaceChildren(closeButton, note);
      try {
        note.textContent = "Loading source version…";
        const row = await api(`sources/${encodeURIComponent(version)}`);
        if (inspection !== active) return;
        const provenance = row.provenance || {};
        const title = node("h2", row.title);
        title.tabIndex = -1;
        detail.replaceChildren(closeButton, title, metadata(row), summary(`${row.kind} · ${classification(row)}`));
        const facts = node("dl", undefined, "ev-facts");
        for (const [label, text] of [
          ["Version", row.version_id], ["Origin", provenance.relative_path || "ProductBrain record"],
          [provenance.sha256 ? "Snapshot SHA-256" : "Record hash", provenance.sha256 || row.version_id],
          ["Evidence status", (provenance.epistemic_status || "Source record").replaceAll("_", " ")],
        ]) append(facts, node("dt", label), node("dd", text));
        detail.append(facts);
        if (span !== "text") {
          const warning = node("p", "The requested citation span is unavailable in this version.");
          warning.setAttribute("role", "alert");
          detail.append(warning, link("Open the stored excerpt", target(version)));
          title.focus();
          return;
        }
        const excerpt = append(node("blockquote", undefined, "pbv-citation ev-excerpt"), node("mark", row.text));
        excerpt.id = "source-excerpt";
        excerpt.tabIndex = -1;
        detail.append(node("h3", "Cited excerpt"), summary(provenance.start_line
          ? `Lines ${provenance.start_line}–${provenance.end_line}` : "Stored text span"), excerpt);
        if (provenance.snapshot && provenance.snapshot !== row.text) {
          detail.append(append(node("details"), node("summary", "Full source snapshot"), node("pre", provenance.snapshot)));
        }
        const related = Object.entries(row.entities || {});
        if (related.length) {
          const list = node("ul");
          for (const [id, label] of related) {
            list.append(append(node("li"), link(label, `/graph?node=${encodeURIComponent(id)}`),
              " · ", link("Timeline", `/timeline?decision=${encodeURIComponent(id)}`)));
          }
          detail.append(node("h3", "Linked knowledge"), list);
        }
        const revisions = rows.filter((item) => item.id === row.id && item.version_id !== row.version_id)
          .sort((a, b) => b.recorded_at.localeCompare(a.recorded_at));
        if (revisions.length) {
          const listing = node("ul");
          for (const revision of revisions) listing.append(append(node("li"), anchor(revision, recorded(revision.recorded_at))));
          const compareWith = selector(revisions.map((revision) => [revision.version_id, recorded(revision.recorded_at)]));
          const difference = status();
          const compare = button("Compare versions", () => run(difference, "Loading comparison…", async () => {
            const older = await api(`sources/${encodeURIComponent(compareWith.value)}`);
            difference.textContent = older.text === row.text ? "Both cited excerpts have identical text." :
              "The cited excerpts differ.";
            difference.nextElementSibling?.remove();
            difference.after(append(node("div", undefined, "ev-comparison"),
              append(node("section"), node("h4", "Selected comparison"), node("pre", older.text)),
              append(node("section"), node("h4", "Open version"), node("pre", row.text))));
          }));
          detail.append(node("h3", "Other versions of this record"), listing,
            control("Compare with recorded version", compareWith), compare, difference);
        }
        excerpt.focus({ preventScroll: true });
        excerpt.scrollIntoView({ block: "nearest" });
      } catch (error) {
        if (inspection !== active) return;
        note.textContent = error.message;
        detail.append(button("Retry source", () => inspect(version, span)));
      }
    }

    function anchor(row, label) {
      const anchor = link(label || row.title, target(row.version_id));
      anchor.addEventListener("click", (event) => {
        if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        history.pushState(null, "", anchor.href);
        inspect(row.version_id, "text");
      });
      return anchor;
    }

    function draw() {
      const term = query.value.trim().toLowerCase();
      const latest = new Map();
      for (const row of rows) {
        const existing = latest.get(row.id);
        if (!existing || (row.recorded_at || "") >= (existing.recorded_at || "")) latest.set(row.id, row);
      }
      const selected = (versions.value === "all" ? rows : [...latest.values()]).filter((row) =>
        (!kind.value || row.kind === kind.value) &&
        (!origin.value || (origin.value === "synthetic" && row.synthetic) ||
          (origin.value === "agent" && row.provenance?.relative_path) ||
          (origin.value === "import" && !row.provenance?.relative_path)) &&
        [row.title, row.id, row.provenance?.relative_path].join(" ").toLowerCase().includes(term));
      const by = {
        recorded: (a, b) => (b.recorded_at || "").localeCompare(a.recorded_at || ""),
        title: (a, b) => a.title.localeCompare(b.title),
        effective: (a, b) => (a.date || "9999").localeCompare(b.date || "9999"),
        kind: (a, b) => a.kind.localeCompare(b.kind),
      };
      selected.sort((a, b) => (by[order.value] || by.recorded)(a, b)
        || a.version_id.localeCompare(b.version_id));
      const slice = selected.slice((page - 1) * pageSize, page * pageSize);
      setStatus(report, `${count(selected.length, "source version")} · ${rows.length} stored`);
      listing.replaceChildren();
      if (!slice.length) listing.append(summary(rows.length ? "No source versions match these filters." :
        "No evidence has been imported."), link("Review graph updates", "/jobs"));
      else if (view.value === "table") {
        listing.append(table("Source versions", ["Source", "Type and origin", "Effective", "Recorded"],
          slice.map((row) => [anchor(row), `${row.kind} · ${classification(row)}`,
            dateText(row.date), recorded(row.recorded_at)])));
      } else {
        const list = node("ul", undefined, "pbv-links");
        for (const row of slice) list.append(append(node("li"), anchor(row),
          summary(`${row.kind} · ${classification(row)}`), metadata(row)));
        listing.append(list);
      }
      if (selected.length > pageSize) listing.append(pagination(selected.length, page, (next) => {
        page = next;
        draw();
        listing.scrollIntoView({ block: "start" });
      }));
    }

    async function load() {
      setStatus(report, "Loading source library…", "loading");
      try {
        ({ records: rows } = await api("history"));
        const selected = kind.value || value("type");
        const kinds = [...new Set(rows.map((row) => row.kind))].sort();
        kind.replaceChildren(...selector([["", "All source types"], ...kinds.map((item) => [item, item])]).childNodes);
        kind.value = kinds.includes(selected) ? selected : "";
        draw();
      } catch (error) {
        setStatus(report, error.message, "error");
        listing.replaceChildren(button("Retry source library", load));
      }
    }

    function sync() {
      updateURL({ q: query.value, type: kind.value, origin: origin.value,
        sort: order.value === "recorded" ? "" : order.value, versions: versions.value === "latest" ? "" : versions.value,
        view: view.value === "table" ? "" : view.value });
      page = 1;
      draw();
    }
    const clear = button("Clear filters", () => {
      query.value = kind.value = origin.value = "";
      order.value = "recorded";
      versions.value = "latest";
      sync();
    });
    append(main, append(filters(), control("Search sources", query), control("Source type", kind),
      control("Origin", origin), control("Sort by", order), control("Version scope", versions), control("View", view), clear),
      raw, report, append(node("div", undefined, "ev-split"), listing, detail));
    for (const input of [query, kind, origin, order, versions, view])
      input.addEventListener(input === query ? "input" : "change", sync);
    async function fromLocation() {
      const version = location.pathname.split("/")[2];
      if (version) await inspect(decodeURIComponent(version), value("span") || "text");
      else { inspection++; detail.hidden = true; }
    }
    window.addEventListener("popstate", fromLocation);
    await load();
    await fromLocation();
  };
})();
