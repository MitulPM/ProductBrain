(() => {
  const labels = {
    chat: "Product context",
    graph: "Knowledge graph",
    timeline: "Decision timeline",
    sources: "Sources & evidence",
    jobs: "Graph updates",
    evaluation: "Retrieval evaluation",
    settings: "Settings",
  };
  const route = location.pathname.split("/")[1] || "chat";
  const main = document.getElementById("page");
  const label = labels[route] ?? "Workspace";
  document.title = `${label} · ProductBrain`;
  document.getElementById("current-view").textContent = label;
  document.querySelector(`[data-route="${CSS.escape(route)}"]`)?.setAttribute("aria-current", "page");

  try {
    const settings = JSON.parse(localStorage.getItem("productbrain.settings.v2"));
    document.documentElement.classList.toggle("reduce-motion", settings?.motion === "reduced");
    if (typeof settings?.workspace === "string" && settings.workspace.trim()) {
      document.getElementById("workspace-label").textContent = settings.workspace;
    }
  } catch {
    // Navigation remains available when local browser storage is disabled.
  }

  const navigation = document.getElementById("workspace-navigation");
  const menu = document.querySelector(".nav-toggle");
  function setMenu(open) {
    menu.setAttribute("aria-expanded", String(open));
    navigation.classList.toggle("is-open", open);
  }
  menu.addEventListener("click", () => {
    const open = menu.getAttribute("aria-expanded") === "false";
    setMenu(open);
    if (open) navigation.querySelector("nav a[aria-current]")?.focus();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && menu.getAttribute("aria-expanded") === "true") {
      setMenu(false);
      menu.focus();
    }
  });
  async function render() {
    try {
      if (typeof window.views?.[route] !== "function") throw new Error("This page is unavailable.");
      await window.views[route](main);
    } catch (error) {
      const message = document.createElement("p");
      message.setAttribute("role", "alert");
      message.textContent = error.message || "This page could not load.";
      main.replaceChildren(message);
    }
  }
  render();
})();
