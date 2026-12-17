export type Evidence = {
  source_id: string; source_version_id: string; span_id: string; locator: string;
  title: string; quote: string; assertion_id?: string; evidence_id?: string;
  synthetic?: boolean; kind?: string; effective_at?: string | null; recorded_at?: string;
  relative_path?: string; sha256?: string; start_line?: number; end_line?: number;
  verification_status?: string;
};
export type Edge = {from: string; to: string; type: string};
export type Source = {
  id: string; version_id: string; title: string; kind: string; date: string | null;
  recorded_at: string; text?: string; synthetic: boolean; state?: string | null;
  entities: Record<string, string>; edges: Edge[];
  provenance?: { relative_path?: string; sha256?: string; start_line?: number; end_line?: number;
    snapshot?: string; epistemic_status?: string; category?: string; item_id?: string; product_id?: string; review_status?: string };
};
export type Claim = {claim_text: string; evidence_ids: string[]; kind: string;
  verification_status: string; support_quotes: { evidence_id: string; quote: string }[] };
export type Context = {
  question: string; status: string; answer: string; answer_text?: string; answer_mode?: string;
  answer_verification?: string; retrieval_mode: string; as_of?: string | null; recorded_as_of?: string | null;
  evidence: Evidence[]; claim_citations?: Claim[]; fallback_reason?: string; unknowns?: string[];
  warnings?: string[]; uncertainty?: string[]; unsupported_claims?: string[];
  entities?: {entity_id: string; label: string}[]; relationships?: Edge[];
  graph_paths?: Edge[][]; historical_changes?: unknown[]; model_metadata?: Record<string, unknown>;
};
export type ModelStatus = {
  answer: {configured: boolean; provider: string; model: string | null};
  semantic: {configured: boolean; status: string; model_id: string};
};
export type CitationRef = {version_id?: string; source_version_id?: string; span_id?: string; title?: string; source_id?: string};
export function citationHref(ref: CitationRef) {
  return `/sources/${encodeURIComponent(ref.source_version_id || ref.version_id || "")}?span=${encodeURIComponent(ref.span_id || "text")}`;
}
export class ApiError extends Error {
  readonly status: number;
  constructor(status: number, message: string) { super(message); this.status = status; }
}
export async function api<T>(path: string, {body, signal}: {body?: unknown; signal?: AbortSignal} = {}): Promise<T> {
  const response = await fetch(path.startsWith("/") ? path : `/${path}`, {
    signal, credentials: "same-origin",
    ...(body === undefined ? {} : { method: "POST", headers: {"Content-Type": "application/json",
      ...(path.startsWith("/api/v5/workbench/review/") ? {"X-ProductBrain-Review": "workbench"} : {})}, body: JSON.stringify(body) }),
  });
  const data = await response.json().catch(() => { throw new ApiError(response.status, "The server did not return JSON."); });
  if (!response.ok) throw new ApiError(response.status, data?.error?.message || data?.error || `Request failed (${response.status}).`);
  return data as T;
}
export const messageOf = (error: unknown) => error instanceof Error ? error.message : "The request failed.";
