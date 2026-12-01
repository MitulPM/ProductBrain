"use strict";

window.views ||= {};

(() => {
  const url = new URL(location.href);
  const node = (tag, value, cls) => {
    const el = document.createElement(tag);
    if (value !== undefined) el.textContent = value;
    if (cls) el.className = cls;
    return el;
  };
  const append = (el, ...children) => { el.append(...children); return el; };
  const link = (title, href) => {
    const el = node("a", title);
    el.href = href;
    return el;
  };
  const button = (title, action) => {
    const el = node("button", title, "pbv-button");
    el.type = "button";
    el.addEventListener("click", action);
    return el;
  };
  const heading = (main, title, detail) => {
    main.replaceChildren(append(node("header", undefined, "pbv-header"), node("h1", title), node("p", detail)));
  };
  const control = (title, input) => append(node("label", undefined, "pbv-control"), node("span", title), input);
  const selector = (choices) => append(node("select"), ...choices.map(([value, title]) => {
    const option = node("option", title);
    option.value = value;
    return option;
  }));
  const field = (type, value = "") => Object.assign(node("input"), { type, value });
  function status() {
    const region = node("p", "", "pbv-status");
    region.setAttribute("role", "status");
    return region;
  }
  function setStatus(region, message, state) {
    if (state) region.dataset.state = state;
    else delete region.dataset.state;
    region.textContent = message;
  }
  const panel = (cls = "") => node("section", undefined, `pbv-panel ${cls}`);
  const dateText = (value) => value ? value.slice(0, 10) : "Unknown";
  const recorded = (value) => value ? new Date(value).toLocaleString() : "Unknown";
  const citationHref = (row) => `/sources/${encodeURIComponent(row.version_id || row.source_version_id)}?span=${encodeURIComponent(row.span_id || "text")}`;
  const sourceLink = (row) => link(row.title || row.source_id || "Inspect evidence", citationHref(row));
  const filters = () => node("div", undefined, "pbv-filters");
  const summary = (result) => node("p", result, "pbv-muted");
  const titled = (title, ...children) => append(panel(), node("h2", title), ...children);
  function tableRegion(table, label, className) {
    const region = node("div", undefined, ["pbv-table-region", className].filter(Boolean).join(" "));
    region.tabIndex = 0;
    region.setAttribute("role", "region");
    region.setAttribute("aria-label", label);
    return append(region, table);
  }

  async function requestJSON(path, { body, signal, allowValidationError = false } = {}) {
    const options = { signal };
    if (body !== undefined) {
      options.method = "POST";
      options.headers = { "Content-Type": "application/json" };
      options.body = JSON.stringify(body);
    }
    let response;
    try {
      response = await fetch(path, options);
    } catch (error) {
      if (error.name === "AbortError") throw error;
      throw Error("The local workspace could not be reached. Try again.");
    }
    if (!response.headers.get("Content-Type")?.includes("application/json")) {
      throw Error("The workspace returned an unexpected response. Try again.");
    }
    let data;
    try {
      data = await response.json();
    } catch (error) {
      if (error.name === "AbortError") throw error;
      throw Error("The workspace returned an unreadable response. Try again.");
    }
    if (!response.ok && !(allowValidationError && Array.isArray(data?.errors))) {
      const message = typeof data?.error === "string" ? data.error : data?.error?.message;
      throw Object.assign(Error(message || "The request could not be completed."), {
        status: response.status,
        code: data?.error?.code,
      });
    }
    return data;
  }
  function api(path, body, version = 1, { signal } = {}) {
    return requestJSON(`/api/v${version}/${path}`, { body, signal, allowValidationError: true });
  }

  async function run(el, waiting, work) {
    setStatus(el, waiting, "loading");
    try {
      await work();
      delete el.dataset.state;
    } catch (error) {
      if (error.name === "AbortError") {
        setStatus(el, "");
        return;
      }
      setStatus(el, error.message || "The request could not be completed.", "error");
    }
  }

  function metadata(row) {
    return summary(`Effective ${dateText(row.date)} · Recorded ${recorded(row.recorded_at)}${row.synthetic ? " · Synthetic" : ""}`);
  }
  function proof(parent, value) {
    const references = value?.evidence || (value?.start_line ? [value] : []);
    for (const ev of references) {
      const start = ev.start_line ?? 0;
      const end = ev.end_line ?? start;
      const descriptor = `${ev.source_id || "Source"}${start ? ` · lines ${start}–${end}` : ""}`;
      parent.append(node("p", descriptor));
      const quote = ev.quote || (ev.snapshot || "").split(/\r?\n/).slice(start - 1, end).join("\n");
      if (quote) parent.append(node("blockquote", quote));
    }
  }

  window.workbenchUI = {
    url, node, append, link, button, heading, control, selector, field, status, setStatus, panel,
    dateText, recorded, citationHref, sourceLink, filters, summary, titled, requestJSON,
    api, run, metadata, proof, tableRegion,
  };
})();
