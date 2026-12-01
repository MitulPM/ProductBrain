(() => {
  const { node, append, link, button, heading, control, selector, field, status, panel, summary,
    sourceLink, recorded, api, setStatus } = window.workbenchUI;
  const namespace = "http://www.w3.org/2000/svg";
  const svg = (tag, attrs = {}, label) => {
    const element = document.createElementNS(namespace, tag);
    for (const [name, value] of Object.entries(attrs)) element.setAttribute(name, value);
    if (label) element.textContent = label;
    return element;
  };
  const display = (value) => (value || "Unclassified").replaceAll("_", " ");
  const clipped = (value, length) => value.length > length ? value.slice(0, length - 1) + "…" : value;
  const modes = new Set(["network", "list"]);
  const category = (type) => ["decision", "feature", "experiment", "outcome", "objective", "observation"].includes(type)
    ? type : "other";

  function positionNodes(nodes, components, focus, layout) {
    const ranks = new Map(nodes.map(({ id }, index) => [id, index]));
    for (const [index, component] of components.entries()) {
      for (const id of component.node_ids || []) ranks.set(id, index);
    }
    const sorted = [...nodes].sort((a, b) => ranks.get(a.id) - ranks.get(b.id) || a.label.localeCompare(b.label));
    const columns = Math.min(5, Math.max(1, Math.ceil(Math.sqrt(nodes.length * 1.6))));
    const positions = new Map();
    sorted.forEach((item, index) => {
      positions.set(item.id, [110 + (index % columns) * (800 / Math.max(columns - 1, 1)), 106 + Math.floor(index / columns) * 100]);
    });
    const height = Math.max(470, 150 + Math.ceil(nodes.length / columns) * 100);
    if (layout === "orbit") {
      const neighbors = sorted.filter((item) => item.id !== focus);
      const groups = neighbors.length > 16 ? [neighbors.slice(0, 10), neighbors.slice(10)] : [neighbors];
      groups.forEach((group, ring) => group.forEach((item, index) => {
        const angle = -Math.PI / 2 + index * Math.PI * 2 / group.length + ring * .12;
        const scale = groups.length > 1 && ring === 0 ? .58 : 1;
        positions.set(item.id, [510 + Math.cos(angle) * 385 * scale, height / 2 + Math.sin(angle) * (height / 2 - 75) * scale]);
      }));
      if (focus && positions.has(focus)) positions.set(focus, [510, height / 2]);
    } else if (nodes.length === 1) {
      positions.set(nodes[0].id, [510, height / 2]);
    }
    return { positions, height };
  }

  window.views.graph = async (main) => {
    heading(main, "Graph explorer", "Follow product relationships back to decisions and source evidence.");
    const initial = new URL(location.href);
    const get = (key) => initial.searchParams.get(key) || "";
    const search = field("search", get("q"));
    search.placeholder = "Find a product entity";
    const effective = field("date", get("as_of"));
    const known = field("date", get("recorded_as_of"));
    const type = selector([["", "All entities"]]);
    const relation = selector([["", "All relationships"]]);
    const review = selector([["", "All review statuses"]]);
    const hops = selector([["1", "1 hop"], ["2", "2 hops"], ["3", "3 hops"]]);
    const arrangement = selector([["grid", "Rows"], ["orbit", "Orbit"]]);
    let preferredHops;
    try { preferredHops = JSON.parse(localStorage.getItem("productbrain.settings.v2"))?.graphHops; }
    catch { /* Disabled browser storage still allows a one-hop neighborhood. */ }
    const depth = get("hops") || String(preferredHops);
    hops.value = ["1", "2", "3"].includes(depth) ? depth : "1";
    arrangement.value = get("layout") === "orbit" ? "orbit" : "grid";
    let focus = get("focus") || get("node");
    let offset = Math.max(0, Number.parseInt(get("offset"), 10) || 0);
    let selected = get("selected");
    let mode = modes.has(get("view")) ? get("view") : "network";
    const queryFilters = { q: search, type, relationship: relation, status: review, as_of: effective, recorded_as_of: known };
    let activeFilters = Object.fromEntries(Object.keys(queryFilters).map((key) => [key, get(key)]));
    const report = status();
    const view = node("div", undefined, "graph-stage");
    const alternatives = node("div", undefined, "graph-data");
    const communities = node("div", undefined, "graph-communities");
    const aside = panel("graph-inspector");
    aside.setAttribute("aria-label", "Graph evidence inspector");
    aside.tabIndex = -1;
    aside.hidden = true;
    const surface = node("div", undefined, "graph-surface");
    const viewport = svg("svg", { class: "pbv-graph graph-map", role: "group", "aria-label": "Evidence relationship graph" });
    append(view, viewport);
    const keyboardNote = summary("Use Tab to move between diagram controls or switch to the list.");
    const focusLabel = node("span", "", "graph-scope");
    const navigation = node("div", undefined, "graph-navigation");
    const previous = button("Previous", () => { offset = Math.max(0, offset - 30); load(); });
    const next = button("Next", () => { offset += 30; load(); });
    const networkButton = button("Diagram", () => setMode("network"));
    const listButton = button("List", () => setMode("list"));
    const focusTrail = [];
    const back = button("Previous neighborhood", () => {
      focus = focusTrail.pop() || "";
      selected = "";
      offset = 0;
      load();
    });
    const overview = button("Overview", () => { focus = ""; selected = ""; offset = 0; load(); });
    const hint = append(node("div", undefined, "graph-legend"), summary("Dashed arrows indicate inference."));
    const legend = node("ul", undefined, "graph-legend-categories");
    hint.prepend(legend);
    const empty = append(node("div", undefined, "graph-empty"),
      node("p", "Try fewer filters or review an agent proposal to add product knowledge."),
      link("Open graph updates", "/jobs"));
    empty.hidden = true;
    const retry = button("Retry graph query", () => load());
    retry.hidden = true;
    let abort;
    let data = { nodes: [], edges: [], components: [] };
    let queryFailed = false;
    let zoom = 1;
    let pan = [0, 0];
    let height = 470;
    let positions = new Map();
    let origin;
    let timer;

    function saveURL() {
      const params = new URLSearchParams();
      for (const [key, value] of Object.entries(activeFilters)) if (value) params.set(key, value);
      for (const [key, value] of Object.entries({
        focus, selected, hops: focus ? hops.value : "", layout: arrangement.value === "orbit" ? "orbit" : "",
        view: mode === "list" ? "list" : "", offset: offset || "",
      })) if (value) params.set(key, value);
      const query = params.toString();
      history.replaceState(null, "", location.pathname + (query ? "?" + query : ""));
    }

    function setMode(value) {
      mode = value;
      const available = !queryFailed && data.nodes.length > 0;
      alternatives.hidden = mode !== "list" || !available;
      view.hidden = mode !== "network" || !available;
      keyboardNote.hidden = view.hidden;
      networkButton.setAttribute("aria-pressed", String(mode === "network"));
      for (const action of [...diagramActions, arrangement]) action.disabled = mode !== "network" || !available;
      center.disabled = mode !== "network" || queryFailed || !selected;
      listButton.setAttribute("aria-pressed", String(mode === "list"));
      saveURL();
    }

    function applyView() {
      viewport.setAttribute("viewBox", `${pan[0]} ${pan[1]} ${1020 / zoom} ${height / zoom}`);
      viewport.classList.toggle("graph-distant", zoom < .85);
      viewport.classList.toggle("graph-detailed", zoom > 1.28);
    }

    function setZoom(value) {
      const prior = zoom;
      zoom = Math.min(3, Math.max(.65, value));
      pan = [pan[0] + 510 / prior - 510 / zoom, pan[1] + height / prior / 2 - height / zoom / 2];
      applyView();
    }

    function fit() {
      zoom = 1;
      pan = [0, 0];
      applyView();
    }

    function enterNeighborhood(id) {
      if (focus !== id) focusTrail.push(focus);
      focus = id;
      offset = 0;
      selected = id;
      load();
    }

    function referencedSources(refs) {
      if (!refs?.length) return summary("No source reference is available in this view.");
      return append(node("ul", undefined, "graph-evidence"), ...refs.map((ref) =>
        append(node("li"), sourceLink(ref), summary([
          ref.start_line && `Lines ${ref.start_line}–${ref.end_line}`,
          `Effective ${ref.effective_at || "unknown"}`,
          `Recorded ${recorded(ref.recorded_at)}`,
        ].filter(Boolean).join(" · ")))));
    }

    function openInspector(item, isEdge, trigger) {
      selected = item.id;
      origin = trigger || origin;
      aside.hidden = false;
      const name = (id) => data.nodes.find((entry) => entry.id === id)?.label || id;
      const header = append(node("div", undefined, "graph-inspector-header"),
        node("h2", isEdge ? display(item.type) : item.label), button("Close", () => {
          aside.hidden = true;
          selected = "";
          saveURL();
          highlight();
          origin?.focus();
        }));
      const message = isEdge ? `${name(item.source_id)} → ${name(item.target_id)}` : display(item.type);
      aside.replaceChildren(header, node("p", message), summary(display(item.review_status)),
        node("h3", "Source evidence"), referencedSources(isEdge ? item.evidence_refs : item.source_refs));
      if (item.effective_at || item.recorded_at) {
        aside.append(summary(`Effective ${item.effective_at || "unknown"} · Recorded ${recorded(item.recorded_at)}`));
      }
      const copyStatus = status();
      aside.append(append(node("div", undefined, "graph-toolbar"),
        button("Copy identifier", async () => {
          try { await navigator.clipboard.writeText(item.id); copyStatus.textContent = "Identifier copied."; }
          catch { copyStatus.textContent = item.id; }
        })), copyStatus);
      if (!isEdge) {
        const temporal = new URLSearchParams({ decision: item.id });
        for (const key of ["as_of", "recorded_as_of"]) if (activeFilters[key]) temporal.set(key, activeFilters[key]);
        const ask = new URLSearchParams({ q: `What do the product records say about ${item.label}?` });
        if (item.source_refs?.[0]?.version_id) ask.set("source", item.source_refs[0].version_id);
        for (const key of ["as_of", "recorded_as_of"]) if (activeFilters[key]) ask.set(key, activeFilters[key]);
        aside.append(append(node("div", undefined, "graph-inspector-actions"),
          button("Focus neighborhood", () => enterNeighborhood(item.id)),
          link("Open timeline", "/timeline?" + temporal), link("Ask about this", "/chat?" + ask)));
        const related = data.edges.filter((edge) => edge.source_id === item.id || edge.target_id === item.id);
        if (related.length) aside.append(node("h3", "Relationships in this view"),
          append(node("ul", undefined, "graph-results"), ...related.map((edge) => append(node("li"),
            button(`${display(edge.type)} · ${name(edge.source_id === item.id ? edge.target_id : edge.source_id)}`,
              (event) => openInspector(edge, true, event.currentTarget))))));
      }
      if (trigger) aside.focus();
      saveURL();
      highlight();
    }

    function markInteractive(group, label, handle) {
      group.setAttribute("role", "button");
      group.setAttribute("tabindex", "0");
      group.setAttribute("aria-label", label);
      group.addEventListener("click", (event) => handle(event.currentTarget));
      group.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          handle(event.currentTarget);
        }
      });
    }

    function highlight() {
      center.disabled = mode !== "network" || queryFailed || !selected;
      const activeEdge = data.edges.find((edge) => edge.id === selected);
      const neighbors = new Set(selected ? [selected] : []);
      for (const edge of data.edges) {
        if (edge.source_id === selected || edge.target_id === selected || edge === activeEdge) {
          neighbors.add(edge.id);
          neighbors.add(edge.source_id);
          neighbors.add(edge.target_id);
        }
      }
      for (const element of viewport.querySelectorAll("[data-item]")) {
        element.classList.toggle("graph-selected", element.dataset.item === selected);
        element.classList.toggle("graph-dimmed", Boolean(selected) && !neighbors.has(element.dataset.item));
      }
    }

    function render() {
      ({ positions, height } = positionNodes(data.nodes, data.components, focus, arrangement.value));
      const byId = new Map(data.nodes.map((item) => [item.id, item]));
      const categories = [...new Set(data.nodes.map((item) => category(item.type)))].sort();
      legend.replaceChildren(...categories.map((kind) =>
        append(node("li"), node("span", "", `graph-swatch graph-swatch-${kind}`),
          kind === "other" ? "Other entity" : display(kind))));
      hint.hidden = data.nodes.length === 0;
      const marker = svg("marker", { id: "graph-arrow", markerWidth: 8, markerHeight: 8, refX: 7, refY: 4, orient: "auto" });
      marker.append(svg("path", { d: "M0 0 L8 4 L0 8 Z", class: "graph-arrow" }));
      const defs = svg("defs");
      defs.append(marker);
      viewport.replaceChildren(defs);
      const items = node("ul", undefined, "graph-results");
      const relations = node("ul", undefined, "graph-results");
      const offsets = new Map();
      for (const edge of data.edges) {
        if (!positions.has(edge.source_id) || !positions.has(edge.target_id)) continue;
        const [x1, y1] = positions.get(edge.source_id);
        const [x2, y2] = positions.get(edge.target_id);
        const a = Math.atan2(y2 - y1, x2 - x1);
        const ux = Math.cos(a), uy = Math.sin(a);
        const pair = [edge.source_id, edge.target_id].sort().join("\0");
        const lane = offsets.get(pair) || 0;
        offsets.set(pair, lane + 1);
        const curvature = lane ? 13 * (lane % 2 ? 1 : -1) * Math.ceil(lane / 2) : 0;
        const midX = (x1 + x2) / 2 - uy * curvature;
        const midY = (y1 + y2) / 2 + ux * curvature;
        const d = edge.source_id === edge.target_id
          ? `M${x1},${y1 - 13} C${x1 + 55},${y1 - 60} ${x1 + 62},${y1 + 48} ${x1 + 14},${y1 + 5}`
          : `M${x1 + 15 * ux},${y1 + 15 * uy} Q${midX},${midY} ${x2 - 20 * ux},${y2 - 20 * uy}`;
        const label = `${byId.get(edge.source_id).label} → ${byId.get(edge.target_id).label} · ${display(edge.type)}`;
        const group = svg("g", { class: "pbv-edge graph-edge", "data-item": edge.id });
        group.append(svg("title", {}, label), svg("path", { d, class: "pbv-edge-hit" }),
          svg("path", { d, "marker-end": "url(#graph-arrow)", class: edge.review_status === "inferred" ? "pbv-inferred" : "" }),
          svg("text", { x: midX, y: midY - 7, class: "graph-edge-label", "text-anchor": "middle" }, display(edge.type)));
        markInteractive(group, label, (trigger) => openInspector(edge, true, trigger));
        viewport.append(group);
        relations.append(append(node("li"), button(label, (event) => openInspector(edge, true, event.currentTarget))));
      }
      for (const item of data.nodes) {
        const [x, y] = positions.get(item.id);
        const group = svg("g", { class: `pbv-entity graph-node graph-${category(item.type)}`, "data-item": item.id });
        const shape = item.type === "decision"
          ? svg("rect", { x: x - 13, y: y - 13, width: 26, height: 26, rx: 3 })
          : item.type === "experiment" ? svg("path", { d: `M${x},${y - 15} L${x + 15},${y} L${x},${y + 15} L${x - 15},${y} Z` })
            : svg("circle", { cx: x, cy: y, r: 13 });
        group.append(svg("title", {}, item.label), shape,
          svg("text", { x, y: y + 31, "text-anchor": "middle", class: "graph-node-label" }, clipped(item.label, 23)));
        markInteractive(group, `${item.label} · ${display(item.type)}`, (trigger) => openInspector(item, false, trigger));
        viewport.append(group);
        items.append(append(node("li"), button(`${item.label} · ${display(item.type)}`,
          (event) => openInspector(item, false, event.currentTarget))));
      }
      alternatives.replaceChildren(node("h2", "Entities"), items, node("h2", "Relationships"), relations);
      if (!data.nodes.length) alternatives.append(summary("No entities match the current filters."));
      if (!data.edges.length) relations.append(append(node("li"), summary("No relationships in this view.")));
      communities.replaceChildren();
      if (!focus && data.components.length && (data.components.length > 1 || data.has_more)) {
        communities.append(node("h2", "Connected groups"));
        const connected = data.components.filter((component) => component.count > 1);
        for (const component of (connected.length ? connected : data.components).slice(0, 8)) {
          communities.append(button(`${clipped(component.label, 30)} · ${component.count}`, () => enterNeighborhood(component.focus_id)));
        }
      }
      focusLabel.textContent = focus ? `Neighborhood of ${byId.get(focus)?.label || "the selected entity"}` : "Graph overview";
      back.hidden = !focusTrail.length;
      overview.hidden = !focus;
      previous.hidden = !offset;
      next.hidden = !data.has_more;
      fit();
      const currentNode = byId.get(selected);
      const currentEdge = data.edges.find((edge) => edge.id === selected);
      if (currentNode || currentEdge) openInspector(currentNode || currentEdge, Boolean(currentEdge));
      else {
        aside.hidden = true;
        selected = "";
      }
      setMode(mode);
    }

    function refreshChoices(input, choices, first, active) {
      const values = [...new Set([...(choices || []), active].filter(Boolean))].sort();
      input.replaceChildren(...selector([["", first], ...values.map((value) => [value, display(value)])]).childNodes);
      input.value = active;
    }

    async function load() {
      abort?.abort();
      const request = new AbortController();
      abort = request;
      const params = new URLSearchParams({ limit: 30, offset, hops: hops.value });
      if (focus) params.set("focus", focus);
      for (const [key, value] of Object.entries(activeFilters)) if (value) params.set(key, value);
      const preserved = aside.hidden ? null : selected;
      setStatus(report, "Loading graph…", "loading");
      retry.hidden = true;
      empty.hidden = true;
      surface.setAttribute("aria-busy", "true");
      try {
        const result = await api("graph?" + params, undefined, 2, { signal: request.signal });
        if (abort !== request) return;
        data = result;
        queryFailed = false;
        empty.hidden = data.nodes.length > 0;
        refreshChoices(type, result.facets?.types || data.nodes.map((item) => item.type), "All entities", activeFilters.type);
        refreshChoices(relation, result.facets?.relationships || data.edges.map((item) => item.type), "All relationships", activeFilters.relationship);
        refreshChoices(review, result.facets?.statuses || [...data.edges, ...data.nodes].map((item) => item.review_status), "All review statuses", activeFilters.status);
        setStatus(report, data.total_nodes
          ? `Showing ${data.nodes.length} of ${data.total_nodes} entities · ${data.edges.length} of ${data.total_edges} relationships`
          : "No entities match this scope. Clear the filters or review a graph update.");
        if (preserved && !selected) selected = preserved;
        render();
        saveURL();
      } catch (error) {
        if (error.name === "AbortError" || abort !== request) return;
        setStatus(report, `Graph could not load. ${error.message}`, "error");
        retry.hidden = false;
        queryFailed = true;
        aside.hidden = true;
        communities.replaceChildren();
        hint.hidden = true;
        setMode(mode);
      } finally {
        if (abort === request) surface.removeAttribute("aria-busy");
      }
    }

    const initialSelect = (input, key, label) => refreshChoices(input, [], label, activeFilters[key]);
    initialSelect(type, "type", "All entities");
    initialSelect(relation, "relationship", "All relationships");
    initialSelect(review, "status", "All review statuses");
    const diagramActions = [button("Zoom in", () => setZoom(zoom * 1.24)),
      button("Zoom out", () => setZoom(zoom / 1.24)), button("Fit", fit)];
    const center = button("Center selection", () => {
        const edge = data.edges.find((entry) => entry.id === selected);
        const point = positions.get(selected) || positions.get(edge?.source_id);
        if (!point) return;
        pan = [point[0] - 510 / zoom, point[1] - height / (2 * zoom)];
        applyView();
      });
    const toolbar = append(node("div", undefined, "graph-toolbar"), networkButton, listButton,
      ...diagramActions, center, control("Layout", arrangement), control("Neighborhood depth", hops));
    const reset = button("Clear filters", () => {
      clearTimeout(timer);
      for (const input of Object.values(queryFilters)) input.value = "";
      activeFilters = Object.fromEntries(Object.keys(queryFilters).map((key) => [key, ""]));
      focus = "";
      selected = "";
      offset = 0;
      load();
    });
    const conditions = append(node("div", undefined, "graph-filters"),
      control("Search", search), control("Entity type", type), control("Relationship", relation),
      control("Review status", review), control("Effective as of", effective), control("Recorded by", known), reset);
    const panelBody = panel("graph-main-panel");
    append(navigation, focusLabel, back, overview, previous, next);
    append(panelBody, navigation, toolbar, report, retry, empty, communities, view, keyboardNote, alternatives, hint);
    append(surface, panelBody, aside);
    append(main, conditions, surface);
    setMode(mode);

    viewport.addEventListener("pointerdown", (event) => {
      if (event.target !== viewport) return;
      viewport.setPointerCapture(event.pointerId);
      viewport.dataset.drag = String(event.pointerId);
      viewport.dragOrigin = [event.clientX, event.clientY, ...pan];
    });
    viewport.addEventListener("pointermove", (event) => {
      if (viewport.dataset.drag !== String(event.pointerId)) return;
      const [x, y, px, py] = viewport.dragOrigin;
      const scale = 1020 / zoom / viewport.clientWidth;
      pan = [px - (event.clientX - x) * scale, py - (event.clientY - y) * scale];
      applyView();
    });
    viewport.addEventListener("lostpointercapture", () => { delete viewport.dataset.drag; });
    viewport.addEventListener("wheel", (event) => {
      if (!event.ctrlKey && !event.metaKey) return;
      event.preventDefault();
      setZoom(zoom * (event.deltaY < 0 ? 1.12 : .89));
    }, { passive: false });
    arrangement.addEventListener("change", render);
    hops.addEventListener("change", () => { if (focus) { offset = 0; load(); } });
    const clearScopeAndLoad = () => {
      clearTimeout(timer);
      activeFilters = Object.fromEntries(Object.entries(queryFilters).map(([key, input]) => [key, input.value.trim()]));
      focus = "";
      selected = "";
      offset = 0;
      load();
    };
    search.addEventListener("input", () => {
      clearTimeout(timer);
      timer = setTimeout(clearScopeAndLoad, 220);
    });
    for (const input of Object.values(queryFilters).filter((entry) => entry !== search)) {
      input.addEventListener("change", clearScopeAndLoad);
    }
    await load();
  };
})();
