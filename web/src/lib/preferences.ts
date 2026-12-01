export type Preferences = {workspace: string; mode: string; graphHops: number; motion: "system"|"reduced"};
export const preferenceKey = "productbrain.settings.v2";
export function getPreferences(): Preferences {
  const defaults: Preferences = {workspace:"Local workspace",mode:"temporal_graph",graphHops:1,motion:"system"};
  try { return {...defaults,...JSON.parse(localStorage.getItem(preferenceKey) || "{}")}; }
  catch { return defaults; }
}
