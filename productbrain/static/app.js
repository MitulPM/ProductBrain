"use strict";

const $ = (id) => document.getElementById(id);
let contextUrl;

function element(tag, value) {
  const node = document.createElement(tag);
  node.textContent = value;
  return node;
}

async function request(path, payload) {
  const options = payload === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  };
  const response = await fetch("/api/v1/" + path, options);
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "Request failed.");
  return result;
}

async function task(button, status, progress, operation) {
  button.disabled = true;
  status.textContent = progress;
  try {
    status.textContent = await operation();
  } catch (error) {
    status.textContent = error.message;
  } finally {
    button.disabled = false;
  }
}

function sourceLink(version, title) {
  const link = element("a", title || version);
  link.href = "#inspect";
  link.addEventListener("click", () => inspect(version));
  return link;
}

let inspection = 0;
async function inspect(version) {
  const current = ++inspection;
  $("inspect").open = true;
  $("inspect").querySelector("summary").focus();
  $("source-content").replaceChildren();
  $("source-status").textContent = "Opening source…";
  try {
    const source = await request("sources/" + encodeURIComponent(version));
    if (current !== inspection) return;
    $("source-content").append(
      element("h3", source.title),
      element("p", [
        source.synthetic ? "Synthetic" : source.kind,
        "Effective " + (source.date || "unknown"),
        "Recorded " + (source.recorded_at || "unknown"),
        "Version " + version,
        "Span text",
      ].join(" · ")),
      element("blockquote", source.text),
    );
    $("source-status").textContent = "";
  } catch (error) {
    if (current === inspection) $("source-status").textContent = error.message;
  }
}

function renderList(container, records, render, empty) {
  container.replaceChildren();
  for (const record of records || []) {
    const item = element("li", "");
    render(item, record);
    container.append(item);
  }
  if (!container.childElementCount) container.append(element("li", empty));
}

function sourceCitation(item, evidence) {
  item.append(
    sourceLink(evidence.source_version_id, evidence.title || evidence.source_id),
    element("span", (evidence.synthetic ? " · Synthetic" : "") +
      " · " + (evidence.verification_status || "Source asserted")),
    element("blockquote", evidence.quote),
  );
}

$("question-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const values = new FormData(form);
  $("result").hidden = true;
  task(form.querySelector("button"), $("ask-status"), "Retrieving evidence…", async () => {
    const result = await request("context", {
      question: $("question").value,
      mode: values.get("mode"),
      as_of: values.get("as_of") || null,
      recorded_as_of: values.get("recorded_as_of") || null,
    });
    $("answer").textContent = result.answer.split("\n\n", 1)[0];
    const messages = [...(result.unknowns || []), ...(result.warnings || [])];
    $("uncertainties").replaceChildren(...messages.map((message) => element("li", message)));
    renderList($("evidence"), result.evidence, sourceCitation, "No supporting sources found.");
    const labels = new Map((result.entities || []).map((entity) => [entity.entity_id || entity.id, entity.label]));
    renderList($("relationships"), result.relationships, (item, edge) => {
      const from = edge.from_id || edge.from;
      const to = edge.to_id || edge.to;
      item.textContent = [labels.get(from) || from, edge.type, labels.get(to) || to].join(" → ");
      const version = edge.evidence?.source_version_id;
      if (version) item.append(" · ", sourceLink(version, "Source"));
    }, "No related records selected.");
    const json = JSON.stringify(result, null, 2);
    $("context").textContent = json;
    if (contextUrl) URL.revokeObjectURL(contextUrl);
    contextUrl = URL.createObjectURL(new Blob([json], { type: "application/json" }));
    $("download").href = contextUrl;
    $("result").hidden = false;
    return result.status.replaceAll("_", " ").replace(/^./, (first) => first.toUpperCase());
  });
});

async function history() {
  $("history-status").textContent = "Loading source history…";
  try {
    const { records } = await request("history");
    records.sort((left, right) => (left.date || "9999").localeCompare(right.date || "9999"));
    renderList($("events"), records, (item, record) => {
      item.append(sourceLink(record.version_id || record.source_version_id, record.title || record.id));
      item.append(element("div", [
        record.synthetic ? "Synthetic" : record.kind,
        "Effective " + (record.date || "unknown"),
        "Recorded " + (record.recorded_at || "unknown"),
        record.state,
      ].filter(Boolean).join(" · ")));
      for (const edge of record.edges || []) {
        if (edge.type === "SUPERSEDES") item.append(element("div", "Supersedes " + edge.to));
      }
    }, "No source records imported.");
    $("history-status").textContent = records.length + " source versions";
  } catch (error) {
    $("history-status").textContent = error.message;
  }
}

$("import-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const file = $("source-file").files[0];
  task(form.querySelector("button"), $("import-status"), "Importing records…", async () => {
    if (!file || file.size > 1_995_000) throw new Error("Choose a JSON file smaller than 2 MB.");
    let records;
    try {
      records = JSON.parse(await file.text());
    } catch {
      throw new Error("The selected file does not contain valid JSON.");
    }
    const result = await request("import", { records });
    await history();
    const counts = Object.entries(result)
      .filter(([, value]) => typeof value === "number")
      .map(([label, value]) => value + " " + label.replaceAll("_", " "));
    const errors = (result.errors || []).map((error) =>
      "Record " + (error.index + 1) + " — " + error.message);
    return [...counts, ...errors].join(" · ") || "Import completed.";
  });
});

$("evaluate").addEventListener("click", (event) => {
  task(event.currentTarget, $("evaluation-status"), "Running reference evaluation…", async () => {
    const { summary, evidence_limit, failures } = await request("evaluation", {});
    const list = element("ul", "");
    for (const [mode, metrics] of Object.entries(summary)) {
      const values = Object.entries(metrics).filter(([, value]) => typeof value === "number");
      const item = element("li", "");
      item.append(element("strong", mode.replaceAll("_", " ")));
      item.append(element("div", values.map(([label, value]) =>
        label.replaceAll("_", " ") + " " + Number(value.toFixed(3))).join(" · ")));
      list.append(item);
    }
    const details = element("details", "");
    details.append(element("summary", failures.length + " query runs with failures"));
    const issues = element("ul", "");
    renderList(issues, failures, (item, failure) => {
      item.textContent = [failure.id, failure.mode.replaceAll("_", " "),
        failure.snapshot, failure.reasons.join(", ")].join(" · ");
    }, "No failures measured.");
    details.append(issues);
    $("evaluation-results").replaceChildren(
      element("p", "Up to " + evidence_limit + " evidence spans per answer"), list, details);

    return "Synthetic reference results";
  });
});

history();
