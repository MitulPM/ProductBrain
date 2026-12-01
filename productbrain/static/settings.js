(() => {
  const { node, append, link, button, heading, control, selector, field, status, summary, titled, api } = window.workbenchUI;

  window.views.settings = (main) => {
    heading(main, "Settings", "Preferences for this browser and local workspace.");
    main.classList.add("settings-page");
    const key = "productbrain.settings.v2";
    let prefs = {};
    try { prefs = JSON.parse(localStorage.getItem(key)) || {}; } catch { /* Storage may be unavailable. */ }
    const workspace = field("text", prefs.workspace || "Local workspace");
    workspace.maxLength = 80;
    const mode = selector([["temporal_graph", "Temporal graph"], ["graph", "Graph"], ["vector", "Concept vector baseline"], ["semantic", "Learned embeddings"], ["keyword", "Keyword"]]);
    mode.value = prefs.mode || "temporal_graph";
    const hops = selector([["1", "1 hop"], ["2", "2 hops"], ["3", "3 hops"]]);
    hops.value = String(prefs.graphHops || 1);
    const motion = selector([["system", "Follow system"], ["reduced", "Reduced motion"]]);
    motion.value = prefs.motion || "system";
    const report = status();
    const save = button("Save preferences", () => {
      const next = { workspace: workspace.value.trim() || "Local workspace", mode: mode.value,
                     graphHops: Number(hops.value), motion: motion.value };
      try {
        localStorage.setItem(key, JSON.stringify(next));
        document.getElementById("workspace-label").textContent = next.workspace;
        document.documentElement.classList.toggle("reduce-motion", next.motion === "reduced");
        report.textContent = "Preferences saved for this browser.";
      } catch {
        report.textContent = "Browser storage is unavailable.";
      }
    });
    const command = "python3 -m productbrain graph preview proposal.json";
    const modelStatus = status();
    modelStatus.textContent = "Checking optional models…";
    api("models", undefined, 4).then((models) => {
      modelStatus.textContent = [
        models.answer.configured ? `Answer configured · ${models.answer.model}` : "Answer provider unconfigured",
        models.semantic.configured ? "Local embedding model configured" : "Local embedding model unconfigured",
      ].join(" · ");
    }).catch(() => { modelStatus.textContent = "Model configuration status unavailable."; });
    const copyStatus = status();
    const copy = button("Copy preview command", async () => {
      try {
        await navigator.clipboard.writeText(command);
        copyStatus.textContent = "Command copied.";
      } catch {
        copyStatus.textContent = "Clipboard unavailable.";
      }
    });
    append(main, titled("Workspace", control("Display name", workspace),
      summary("Conversation history follows the display profile in this browser."),
      summary(`Local address · ${location.origin}`)),
      titled("Retrieval and display", control("Default retrieval mode", mode),
        control("Graph neighborhood depth", hops), control("Motion", motion), save, report),
      titled("Agent integration", node("p", "Authorize files in your agent, then review its proposal in Graph Updates."),
        node("code", command), copy, copyStatus, link("Review graph updates", "/jobs")),
      titled("Models and privacy", modelStatus,
        summary("Evidence mode runs locally. Answer mode sends selected excerpts and recent questions only after you consent.")),
      titled("Data and privacy", summary("Browser storage holds conversations and preferences. The local database holds knowledge and applied proposals.")));
  };
})();
