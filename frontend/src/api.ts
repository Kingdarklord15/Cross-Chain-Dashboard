export type Kind = "investigate" | "revoke" | "narrow";
export interface Grant { grant_id: number; person: string; dept: string; need: number; weight: number; days_since_use: number; active_90: number; similar_using: number; similar_total: number; never_used: boolean }
export interface Evidence {
  people: number; grants?: Grant[];
  keep?: string[]; add?: string[]; drop?: string[]; before?: number; after?: number; watched_days?: number;
  narrower?: Record<string, string>; calls?: { call: string; calls: number; allowed_by: string }[];
  new_calls?: { call: string; calls: number }[]; since?: string; mb_per_day_before?: number; mb_per_day_now?: number; times?: number;
}
export interface Rec { id: string; kind: Kind; version: string; risk_removed: number; why: string; evidence: Evidence; app: { id: string; name: string; does: string; vendor: string; verified: boolean | null } }
export interface Permission { name: string; text: string; level: number; level_name: string; estimated: boolean; weight: number; limit: string | null }
export interface Summary { as_of: string; demo: boolean; people: number; apps: number; grants: number; risk: number; open: number; removable: number }
export interface Overview { summary: Summary; recommendations: Rec[]; permissions: Record<string, Permission> }
export interface Entry { id: number; at: string; actor: string; action: "approve" | "dismiss" | "undo"; detail: { app: string; kind?: Kind; people?: number; undoes?: number }; undone_by: number | null }
export interface History { intact: boolean; entries: Entry[] }
interface Outcome { revoked: number; wrong: number; caught: number }
export interface Evaluation {
  results: {
    least_privilege: { calls: number; agreement: number; random_pick: number };
    need: { test_grants: number; model: Outcome; without_colleagues: Outcome; logistic_regression: Outcome; rules: Record<string, Outcome> };
    vendor_transfer: { auc: number; google_permissions: number };
  };
}
export interface Explained { text: string; source: "model" | "template"; note: string | null }
export class ApiError extends Error { constructor(public status: number, message: string) { super(message); } }

export interface Api {
  overview(): Promise<Overview>; history(): Promise<History>; evaluation(): Promise<Evaluation>;
  decide(r: Rec, action: "approve" | "dismiss", spare: number[]): Promise<number>;
  undo(id: number): Promise<void>; explain: ((r: Rec) => Promise<Explained>) | null;
}

let token = "";
try { token = localStorage.getItem("overscope-token") ?? ""; } catch { /* storage can be blocked */ }
export function setToken(t: string) {
  token = t;
  try { localStorage.setItem("overscope-token", t); } catch { /* kept for this visit only */ }
}

async function call<T>(path: string, body?: unknown): Promise<T> {
  const res = await fetch("/api/" + path, {
    method: body === undefined ? "GET" : "POST",
    headers: { "Content-Type": "application/json", ...(token && { Authorization: `Bearer ${token}` }) },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new ApiError(res.status, typeof data.detail === "string" ? data.detail : `The server answered ${res.status}.`);
  return data;
}

const live: Api = {
  overview: () => call("overview"), history: () => call("history"), evaluation: () => call("evaluation"),
  decide: async (r, action, spare) => (await call<{ decision: number }>(`recommendations/${r.id}/decision`, { action, version: r.version, spare })).decision,
  undo: async (id) => { await call(`decisions/${id}/undo`, {}); },
  explain: (r) => call(`recommendations/${r.id}/explain`, {}),
};

/** Same interface over saved answers. Decisions last until the page is reloaded. */
async function saved(): Promise<Api> {
  const data = (await import("./demo.json")).default as unknown as { overview: Overview; evaluation: Evaluation };
  let o = data.overview;
  const before = new Map<number, Overview>();
  const entries: Entry[] = [];
  const log = (e: Omit<Entry, "id" | "at" | "actor" | "undone_by">) => {
    const id = entries.length + 1;
    entries.unshift({ id, at: new Date().toISOString(), actor: "you", undone_by: null, ...e });
    return id;
  };
  return {
    overview: async () => o, evaluation: async () => data.evaluation, history: async () => ({ intact: true, entries: [...entries] }), explain: null,
    async decide(r, action, spare) {
      const gone = (r.evidence.grants ?? []).filter((g) => !spare.includes(g.grant_id));
      const id = log({ action, detail: { app: r.app.id, kind: r.kind, people: r.kind === "narrow" ? r.evidence.people : gone.length } });
      before.set(id, o);
      const cut = action === "approve" && r.kind !== "narrow" ? gone.reduce((s, g) => s + g.weight, 0) : 0;
      o = { ...o, recommendations: o.recommendations.filter((x) => x.id !== r.id),
        summary: { ...o.summary, open: o.summary.open - 1, removable: o.summary.removable - Math.round(r.risk_removed),
          risk: o.summary.risk - Math.round(cut), grants: o.summary.grants - (cut ? gone.length : 0) } };
      return id;
    },
    async undo(id) {
      const e = entries.find((x) => x.id === id)!;
      const rec = before.get(id)!.recommendations.find((x) => x.id === `${e.detail.kind}-${e.detail.app}`)!;
      const was = before.get(id)!.summary;
      const gone = e.action === "approve" && e.detail.kind !== "narrow" ? e.detail.people! : 0;
      const cut = gone ? Math.round(rec.evidence.grants!.slice(0, gone).reduce((s, g) => s + g.weight, 0)) : 0;
      const order = data.overview.recommendations.map((r) => r.id);
      o = { ...o, recommendations: [...o.recommendations, rec].sort((a, b) => order.indexOf(a.id) - order.indexOf(b.id)),
        summary: { ...was, open: o.summary.open + 1, removable: o.summary.removable + Math.round(rec.risk_removed), risk: o.summary.risk + cut, grants: o.summary.grants + gone } };
      e.undone_by = log({ action: "undo", detail: { app: e.detail.app, undoes: id } });
    },
  };
}

export const loadApi = (): Promise<Api> => (import.meta.env.MODE === "demo" ? saved() : Promise.resolve(live));
