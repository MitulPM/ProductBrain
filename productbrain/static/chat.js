(() => {
  const commands = {
    sources: ["Open sources", "/sources"],
    graph: ["Open graph", "/graph"],
    timeline: ["Open timeline", "/timeline"],
    context: ["Show structured context"],
    evaluate: ["Open evaluation", "/evaluation"],
    help: ["Show commands"],
  };
  const modes = ["temporal_graph", "graph", "vector", "keyword", "semantic"];
  const { node, link, requestJSON, citationHref } = window.workbenchUI;

  function stamp() {
    return new Date().toISOString();
  }

  function titleFor(question) {
    return question.length > 55 ? question.slice(0, 52).trimEnd() + "…" : question;
  }

  function message(role, timestamp) {
    const article = node("article", undefined, `chat-message chat-${role}`);
    const heading = node("header", role === "question" ? "You" : "ProductBrain");
    const time = node("time", new Date(timestamp).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }));
    time.dateTime = timestamp;
    heading.append(time);
    article.append(heading);
    return article;
  }

  function showContext(result) {
    const frame = node("details", undefined, "chat-export");
    const download = link("Download JSON", "#");
    download.download = "productbrain-context.json";
    download.addEventListener("click", () => {
      const url = URL.createObjectURL(new Blob([JSON.stringify(result, null, 2)], { type: "application/json" }));
      download.href = url;
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    });
    frame.append(node("summary", "Structured context"), download, node("pre", JSON.stringify(result, null, 2)));
    return frame;
  }

  function response(entry) {
    const result = entry.result;
    const article = message("answer", entry.respondedAt);
    article.append(
      node("p", [
        result.answer_mode === "answer" ? "Model answer" : "Evidence response", result.retrieval_mode.replaceAll("_", " "),
        result.as_of && `Effective as of ${result.as_of}`,
        result.recorded_as_of && `Recorded by ${result.recorded_as_of}`,
      ].filter(Boolean).join(" · "), "chat-metadata"),
      node("p", result.answer_mode === "answer" ? result.answer_text : result.answer.split("\n\n", 1)[0]),
    );
    if (result.answer_verification === "unverified") {
      article.append(node("p", "Model synthesis. Source excerpts are checked; review interpretations against their cited evidence.", "chat-metadata"));
    }
    if (result.claim_citations?.length) {
      const claims = node("ul");
      for (const citation of result.claim_citations) {
        const item = node("li", citation.claim_text || citation.claim);
        if (citation.verification_status) {
          item.append(node("p", citation.verification_status === "exact_quote"
            ? "Exact source wording" : citation.kind === "interpretation"
              ? "Interpretation · review required" : "Model paraphrase · review required", "chat-metadata"));
        }
        for (const id of citation.evidence_ids || []) {
          const proof = result.evidence.find((row) => row.assertion_id === id || row.evidence_id === id);
          if (proof) item.append(" ", link(proof.title, citationHref(proof)));
        }
        for (const support of citation.support_quotes || []) {
          item.append(node("blockquote", support.quote));
        }
        claims.append(item);
      }
      article.append(node("h3", "Claim evidence"), claims);
    }
    if (result.fallback_reason) article.append(node("p", "Answer mode was unavailable. Showing evidence instead.", "chat-metadata"));
    if (result.unsupported_claims?.length) article.append(node("p", "Some proposed model claims were omitted after evidence checks.", "chat-metadata"));
    if (result.uncertainty?.length) article.append(node("p", result.uncertainty.join(" "), "chat-metadata"));
    if (result.status === "conflicting_evidence" || result.status === "insufficient_evidence") {
      article.append(node("strong", result.status === "conflicting_evidence" ? "Conflicting evidence" : "Insufficient evidence"));
    }
    const issues = [...(result.unknowns || []), ...(result.warnings || [])];
    if (issues.length) {
      const list = node("ul");
      for (const issue of issues) list.append(node("li", issue));
      article.append(list);
    }
    if (result.evidence.length) {
      const list = node("ul", undefined, "chat-evidence");
      const shown = new Set();
      for (const citation of result.evidence) {
        const key = citation.sha256 ? [citation.relative_path, citation.sha256, citation.start_line, citation.end_line].join("/") : citation.source_version_id;
        if (shown.has(key)) continue;
        shown.add(key);
        const item = node("li");
        const locator = citation.span_id || "text";
        const location = citation.start_line === citation.end_line
          ? `Line ${citation.start_line}` : `Lines ${citation.start_line}–${citation.end_line}`;
        const target = citationHref(citation);
        item.append(
          link(citation.title || citation.source_id, target),
          node("div", [citation.start_line ? location : locator === "text" ? "Document text" : locator, citation.synthetic && "Synthetic", citation.verification_status?.replaceAll("_", " ")].filter(Boolean).join(" · "), "chat-metadata"),
          node("blockquote", citation.quote),
        );
        list.append(item);
      }
      article.append(node("h3", "Source evidence"), list);
    }
    const related = node("div", undefined, "chat-graph-links");
    for (const entity of (result.entities || []).slice(0, 4)) {
      related.append(link(entity.label, `/graph?node=${encodeURIComponent(entity.entity_id)}`));
    }
    if (result.historical_changes?.length) {
      related.append(link("Decision timeline", "/timeline"));
    }
    if (related.childElementCount) article.append(related);
    const copy = node("button", "Copy answer");
    copy.type = "button";
    const copied = node("span", "", "chat-metadata");
    copied.setAttribute("role", "status");
    copy.addEventListener("click", async () => {
      try {
        const notice = result.answer_verification === "unverified" ? "Model synthesis — review against the source evidence.\n\n" : "";
        await navigator.clipboard.writeText(notice + (result.answer_text || result.answer));
        copied.textContent = "Answer copied.";
      } catch {
        copied.textContent = "Clipboard unavailable.";
      }
    });
    article.append(copy, copied, showContext(result));
    return article;
  }

  function request(path, body, signal, version = 1) {
    return requestJSON(`/api/v${version}/${path}`, { body, signal });
  }

  window.views ||= {};
  window.views.chat = (main) => {
    main.classList.add("chat-page");
    main.innerHTML = `
      <div class="chat-grid">
        <aside class="chat-history" id="chat-history" aria-label="Conversation history">
          <button class="chat-new" type="button">New conversation</button>
          <h2>Conversations</h2>
          <input class="chat-search" type="search" aria-label="Search conversations" placeholder="Search conversations">
          <ul class="chat-session-list"></ul>
        </aside>
        <section class="chat-content" aria-label="Conversation">
          <div class="chat-toolbar">
            <button type="button" class="chat-toggle" aria-controls="chat-history" aria-expanded="true">Hide history</button>
            <button type="button" class="chat-delete" hidden>Delete conversation</button>
          </div>
          <div class="chat-thread"></div>
          <div class="chat-tools">
            <ul class="chat-commands" aria-label="Slash commands" hidden></ul>
            <form class="chat-form">
              <textarea aria-describedby="composer-hint" aria-label="Ask about product history" placeholder="Ask about a product decision or type / for commands" maxlength="500" rows="2"></textarea>
              <div class="composer-actions">
                <button type="button" class="chat-plus" aria-label="Add source context" aria-expanded="false" aria-controls="chat-attachments">+</button>
                <button type="button" class="chat-filter-toggle" aria-expanded="false" aria-controls="chat-conditions">Retrieval</button>
                <button type="button" class="chat-stop" hidden>Stop</button>
                <button class="primary" type="submit">Send</button>
              </div>
              <div id="chat-attachments" class="chat-panel" hidden>
                <label class="chat-source-field">Focus on a source
                  <select name="source"><option value="">All source versions</option></select>
                </label>
                <a href="/jobs">Import a graph proposal</a>
              </div>
              <div id="chat-conditions" class="chat-panel chat-filters" hidden>
                <label>Response
                  <select name="response_mode">
                    <option value="evidence">Evidence · local</option>
                    <option value="answer">Answer · optional model</option>
                  </select>
                </label>
                <label class="chat-consent" hidden><span><input type="checkbox" name="share"> Send selected evidence and up to three prior questions to the configured provider for this request</span></label>
                <label>Retrieval
                  <select name="mode">
                    <option value="temporal_graph">Temporal graph</option>
                    <option value="graph">Graph</option>
                    <option value="vector">Concept vector baseline</option>
                    <option value="semantic">Learned embeddings · local model</option>
                    <option value="keyword">Keyword</option>
                  </select>
                </label>
                <label>Effective as of <input type="date" name="as_of"></label>
                <label>Recorded by <input type="date" name="recorded_as_of"></label>
                <label>Source type <select name="source_kind"><option value="">All source types</option></select></label>
              </div>
            </form>
            <p id="composer-hint" class="chat-metadata">Enter to send · Shift+Enter for a new line · / for commands</p>
            <p class="chat-status" role="status"></p>
          </div>
        </section>
      </div>`;
    const find = (selector) => main.querySelector(selector);
    const grid = find(".chat-grid");
    const thread = find(".chat-thread");
    const sessionList = find(".chat-session-list");
    const search = find(".chat-search");
    const history = find(".chat-history");
    const historyToggle = find(".chat-toggle");
    const form = find(".chat-form");
    const question = find("textarea");
    const send = find("button[type=submit]");
    const stop = find(".chat-stop");
    const deleteButton = find(".chat-delete");
    const status = find(".chat-status");
    const commandList = find(".chat-commands");
    form.elements.response_mode.addEventListener("change", () => {
      find(".chat-consent").hidden = form.elements.response_mode.value !== "answer";
      form.elements.share.checked = false;
    });
    let prefs = {};
    try {
      prefs = JSON.parse(localStorage.getItem("productbrain.settings.v2")) || {};
    } catch { /* Browser preferences are optional. */ }
    let key = `productbrain.chat.v2:${prefs.workspace || "local"}`;
    if (prefs.workspace === "Local workspace") {
      try {
        if (localStorage.getItem(key) === null) key = "productbrain.chat.v2:local";
      } catch { /* Storage may be unavailable. */ }
    }
    let sessions = [];
    let persist = true;
    try {
      const saved = JSON.parse(localStorage.getItem(key));
      if (Array.isArray(saved)) sessions = saved;
    } catch { persist = false; }

    const route = new URLSearchParams(location.search);
    const chosenId = route.get("session");
    const examples = [];
    question.value = (route.get("q") || "").slice(0, 500);
    let active = sessions.find((session) => session.id === chosenId) || (!chosenId && sessions[0]) || null;
    let pending = null;

    if (modes.includes(prefs.mode)) form.elements.mode.value = prefs.mode;
    for (const name of ["as_of", "recorded_as_of"]) {
      form.elements[name].value = route.get(name) || "";
    }
    if ((form.elements.as_of.value || form.elements.recorded_as_of.value) && !route.has("mode")) {
      form.elements.mode.value = "temporal_graph";
    }

    function save() {
      try {
        localStorage.setItem(key, JSON.stringify(sessions));
      } catch {
        persist = false;
      }
    }

    function setHistory(open) {
      history.hidden = !open;
      grid.classList.toggle("history-collapsed", !open);
      historyToggle.textContent = open ? "Hide history" : "Conversations";
      historyToggle.setAttribute("aria-expanded", String(open));
    }

    historyToggle.addEventListener("click", () => setHistory(history.hidden));
    if (matchMedia("(max-width: 680px)").matches) setHistory(false);

    function showSessions() {
      sessionList.replaceChildren();
      const filter = search.value.trim().toLocaleLowerCase();
      for (const session of sessions.filter((item) => item.title.toLocaleLowerCase().includes(filter))) {
        const item = node("li");
        const anchor = link(session.title, `/chat?session=${encodeURIComponent(session.id)}`);
        if (session === active) anchor.setAttribute("aria-current", "page");
        item.append(anchor);
        sessionList.append(item);
      }
      if (!sessionList.childElementCount) {
        sessionList.append(node("li", filter ? "No matching conversations." : "No saved conversations.", "muted"));
      }
    }

    function render() {
      thread.replaceChildren();
      deleteButton.hidden = !active;
      showSessions();
      if (!active?.entries.length) {
        const empty = node("section", undefined, "chat-empty");
        const examplesArea = node("div", undefined, "chat-examples");
        for (const example of examples) {
          const button = node("button", example);
          button.type = "button";
          button.addEventListener("click", () => {
            question.value = example;
            question.focus();
          });
          examplesArea.append(button);
        }
        empty.append(node("h1", "Ask about a decision, experiment, or change"));
        if (examples.length) empty.append(node("p", "Explore a topic in your sources."), examplesArea);
        else empty.append(node("p", "Answers use excerpts from your available sources."),
          link("Browse sources", "/sources"));
        thread.append(empty);
        return;
      }
      thread.append(node("h1", active.title, "visually-hidden"));
      for (const entry of active.entries) {
        const article = message("question", entry.askedAt);
        article.append(node("p", entry.request.question));
        thread.append(article);
        if (entry.result) thread.append(response(entry));
        if (entry.error) {
          const retry = node("button", "Retry");
          retry.type = "button";
          retry.disabled = Boolean(pending);
          retry.addEventListener("click", () => submit(entry.request, entry));
          const error = node("article", undefined, "chat-message");
          error.append(node("p", entry.error), retry);
          thread.append(error);
        }
      }
    }

    function setSessionUrl() {
      const pathname = active ? `/chat?session=${encodeURIComponent(active.id)}` : "/chat";
      window.history.replaceState(null, "", pathname);
    }

    async function submit(payload, entry = null, openContext = false) {
      if (pending) return;
      const approved = entry === null && !openContext && form.elements.share.checked;
      form.elements.share.checked = false;
      if (!active) {
        active = { id: crypto.randomUUID(), title: titleFor(payload.question), entries: [] };
        sessions.unshift(active);
        setSessionUrl();
      }
      if (!entry) {
        entry = { request: payload, askedAt: stamp() };
        active.entries.push(entry);
      }
      delete entry.error;
      pending = new AbortController();
      question.disabled = send.disabled = deleteButton.disabled = true;
      stop.hidden = false;
      status.textContent = "Retrieving source evidence…";
      render();
      try {
        const { responseMode, question: text, ...retrieval } = payload;
        if (responseMode === "answer" && !openContext) {
          const history = active.entries.slice(0, active.entries.indexOf(entry))
            .slice(-3).map((record) => record.request.question);
          entry.result = await request("answer", {
            question: text, mode: "answer", consent: approved, fallback: true,
            retrieval_options: retrieval, conversation_context: history,
          }, pending.signal, 4);
        } else {
          entry.result = await request("context", { question: text, ...retrieval }, pending.signal, 4);
        }
        entry.respondedAt = stamp();
        status.textContent = "Response ready.";
      } catch (error) {
        entry.error = error.name === "AbortError" ? "Retrieval stopped." : error.message;
        status.textContent = entry.error;
      } finally {
        pending = null;
        question.disabled = send.disabled = deleteButton.disabled = false;
        stop.hidden = true;
        save();
        if (!persist) status.textContent += " Browser history could not be saved.";
        render();
        const panel = openContext && entry.result && [...thread.querySelectorAll(".chat-export")].at(-1);
        if (panel) {
          panel.open = true;
          panel.querySelector("summary").focus();
        } else {
          question.focus();
        }
      }
    }

    function runCommand(name, argument) {
      const command = commands[name];
      if (!command) return;
      question.value = "";
      commandList.hidden = true;
      if (command[1]) {
        location.assign(command[1]);
      } else if (name === "context" && argument) {
        submit(payloadFor(argument), null, true);
      } else if (name === "context") {
        const exportPanel = [...thread.querySelectorAll(".chat-export")].at(-1);
        if (exportPanel) {
          exportPanel.open = true;
          exportPanel.querySelector("summary").focus();
        } else {
          question.value = "/context ";
          question.focus();
          status.textContent = "Type a question after /context to retrieve structured evidence.";
        }
      } else {
        question.value = "/";
        updateCommands();
        commandList.querySelector("button")?.focus();
      }
    }

    function updateCommands() {
      commandList.replaceChildren();
      const text = question.value.trimStart();
      if (!text.startsWith("/") || /\s/.test(text)) {
        commandList.hidden = true;
        return;
      }
      const matches = Object.entries(commands).filter(([name]) => name.startsWith(text.slice(1).toLowerCase()));
      for (const [name, [label]] of matches) {
        const item = node("li");
        const button = node("button", `/${name} · ${label}`);
        button.type = "button";
        button.addEventListener("click", () => runCommand(name));
        item.append(button);
        commandList.append(item);
      }
      commandList.hidden = !matches.length;
    }

    function payloadFor(text) {
      return {
        question: text,
        responseMode: form.elements.response_mode.value,
        mode: form.elements.mode.value,
        as_of: form.elements.as_of.value || null,
        recorded_as_of: form.elements.recorded_as_of.value || null,
        source_version_ids: form.elements.source.value ? [form.elements.source.value] : null,
        source_kind: form.elements.source_kind.value || null,
      };
    }

    form.addEventListener("submit", (event) => {
      event.preventDefault();
      const text = question.value.trim();
      if (!text || pending) return;
      if (text.startsWith("/")) {
        const [name, ...argument] = text.slice(1).split(/\s+/);
        if (Object.hasOwn(commands, name)) runCommand(name, argument.join(" "));
        else status.textContent = "Unknown command. Type / to see available commands.";
        return;
      }
      question.value = "";
      commandList.hidden = true;
      submit(payloadFor(text));
    });

    question.addEventListener("input", updateCommands);
    question.addEventListener("keydown", (event) => {
      if (event.isComposing) return;
      if (event.key === "Escape") commandList.hidden = true;
      if (event.key === "ArrowDown" && !commandList.hidden) {
        event.preventDefault();
        commandList.querySelector("button")?.focus();
      }
      if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        form.requestSubmit();
      }
    });
    commandList.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        commandList.hidden = true;
        question.focus();
      }
      if (["ArrowDown", "ArrowUp"].includes(event.key)) {
        event.preventDefault();
        const buttons = [...commandList.querySelectorAll("button")];
        const index = buttons.indexOf(document.activeElement);
        buttons[(index + (event.key === "ArrowDown" ? 1 : buttons.length - 1)) % buttons.length]?.focus();
      }
    });

    function togglePanel(trigger, panel) {
      trigger.addEventListener("click", () => {
        panel.hidden = !panel.hidden;
        trigger.setAttribute("aria-expanded", String(!panel.hidden));
      });
    }

    togglePanel(find(".chat-filter-toggle"), find("#chat-conditions"));
    togglePanel(find(".chat-plus"), find("#chat-attachments"));
    request("history").then(({ records }) => {
      const sourced = records.filter((record) => record.kind === "decision");
      for (const title of [...new Set(sourced.map((record) => record.title))].slice(0, 2)) {
        examples.push(`What was decided in “${title.slice(0, 130)}”?`);
      }
      for (const record of records) {
        const option = node("option", `${record.title} · ${record.date || "Effective date unknown"}`);
        option.value = record.version_id;
        form.elements.source.append(option);
      }
      for (const kind of [...new Set(records.map((record) => record.kind))].sort()) {
        const option = node("option", kind.replaceAll("_", " "));
        option.value = kind;
        form.elements.source_kind.append(option);
      }
      form.elements.source.value = route.get("source") || "";
      if (form.elements.source.value) {
        find("#chat-attachments").hidden = false;
        find(".chat-plus").setAttribute("aria-expanded", "true");
      } else {
        form.elements.source.value = "";
      }
      if (!active) render();
    }).catch(() => {
      find("#chat-attachments").prepend(node("p", "Source inventory is unavailable."));
    });

    find(".chat-new").addEventListener("click", () => location.assign("/chat?session=new"));
    deleteButton.addEventListener("click", () => {
      if (pending || !active || !window.confirm("Delete this conversation from this browser?")) return;
      sessions = sessions.filter((session) => session !== active);
      active = null;
      save();
      window.history.replaceState(null, "", "/chat?session=new");
      render();
      question.focus();
    });
    stop.addEventListener("click", () => pending?.abort());
    search.addEventListener("input", showSessions);
    render();
  };
})();
