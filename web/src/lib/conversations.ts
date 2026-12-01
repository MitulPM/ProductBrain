export function readStorage<T>(key: string, fallback: T): T {
  try { return JSON.parse(localStorage.getItem(key) || "null") ?? fallback; }
  catch { return fallback; }
}

export function browseState<T>() {
  const prefs = readStorage("productbrain.settings.v2", { workspace: "", mode: "temporal_graph" });
  const key = `productbrain.chat.v2:${prefs.workspace || "local"}`;
  const saved = readStorage<T[] | null>(key, null);
  const storageKey = prefs.workspace === "Local workspace" && saved === null ? "productbrain.chat.v2:local" : key;
  const sessions = saved ?? readStorage<T[]>(storageKey, []);
  return { prefs, storageKey, sessions: Array.isArray(sessions) ? sessions : [] };
}

export function lastConversation(storageKey: string) {
  return readStorage<string | null>(storageKey + ":selected",null);
}

export function rememberConversation(storageKey: string, id: string) {
  try {localStorage.setItem(storageKey + ":selected",JSON.stringify(id));}
  catch { /* URL remains authoritative */ }
}
