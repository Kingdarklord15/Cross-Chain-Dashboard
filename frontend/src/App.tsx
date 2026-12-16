import { useCallback, useEffect, useRef, useState } from "react";
import { type Api, ApiError, type Evaluation, type Explained, type History, type Kind, loadApi, type Overview, type Permission, type Rec, setToken } from "./api";

const TITLE: Record<Kind, (r: Rec) => string> = {
  investigate: (r) => `${r.app.name} changed its behaviour`,
  revoke: (r) => `Remove ${r.app.name} from ${people(r.evidence.grants!.length)}`,
  narrow: (r) => `Ask ${r.app.name} for less access`,
};
const DO: Record<Kind, string> = { investigate: "Cut off access", revoke: "Remove access", narrow: "Approve request" };
const FILTERS: [Kind | "all", string][] = [["all", "All"], ["investigate", "Changed"], ["revoke", "Not needed"], ["narrow", "Too broad"]];
const people = (n: number) => (n === 1 ? "1 person" : `${n} people`);
const pct = (v: number) => `${Math.round(v * 100)}%`;
const num = (v: number) => Math.round(v).toLocaleString("en-US");

export default function App() {
  const [api, setApi] = useState<Api>();
  const [page, setPage] = useState<"review" | "history" | "evidence">("review");
  const [data, setData] = useState<Overview>();
  const [error, setError] = useState("");
  const [locked, setLocked] = useState(false);
  const [toast, setToast] = useState<{ text: string; undo?: number }>();

  const load = useCallback(async (a: Api) => {
    try { setData(await a.overview()); setLocked(false); setError(""); }
    catch (e) {
      if (e instanceof ApiError && e.status === 401) setLocked(true);
      else setError("Can't reach the Overscope server. Start it, then reload this page.");
    }
  }, []);
  useEffect(() => { loadApi().then((a) => { setApi(a); load(a); }); }, [load]);

  async function act(job: () => Promise<{ text: string; undo?: number }>) {
    try { setToast(await job()); } catch (e) { setToast({ text: e instanceof Error ? e.message : "That didn't work." }); }
    if (api) await load(api);
  }
  const undo = (id: number) => act(async () => { await api!.undo(id); return { text: "Undone. The finding is open again." }; });

  return (
    <div className="shell">
      <header>
        <strong className="brand">Overscope</strong>
        <nav aria-label="Pages">
          {([["review", "Review"], ["history", "History"], ["evidence", "Accuracy"]] as const).map(([id, label]) => (
            <button key={id} aria-current={page === id ? "page" : undefined} onClick={() => setPage(id)}>{label}</button>
          ))}
        </nav>
      </header>
      {locked && <Unlock onDone={(t) => { setToken(t); load(api!); }} />}
      {error && <p className="notice">{error}</p>}
      {!locked && !error && !data && <p className="notice">Loading findings…</p>}
      {!locked && api && data && page === "review" && <Review api={api} data={data} act={act} />}
      {!locked && api && data && page === "history" && <HistoryPage api={api} undo={undo} stamp={data} />}
      {!locked && api && data && page === "evidence" && <Accuracy api={api} />}
      <div role="status" className="toast-slot">
        {toast && <div className="toast"><span>{toast.text}</span>
          {toast.undo !== undefined && <button onClick={() => undo(toast.undo!)}>Undo</button>}
          <button onClick={() => setToast(undefined)}>Close</button></div>}
      </div>
    </div>
  );
}

function Unlock({ onDone }: { onDone: (t: string) => void }) {
  return (
    <form className="notice" onSubmit={(e) => { e.preventDefault(); onDone(String(new FormData(e.currentTarget).get("token"))); }}>
      <label htmlFor="token">Enter your Overscope access token</label>
      <div className="row"><input id="token" name="token" type="password" autoComplete="off" required /><button className="primary">Continue</button></div>
    </form>
  );
}

type Act = (job: () => Promise<{ text: string; undo?: number }>) => Promise<void>;

function Review({ api, data, act }: { api: Api; data: Overview; act: Act }) {
  const { summary: s, recommendations: recs, permissions } = data;
  const [filter, setFilter] = useState<Kind | "all">("all");
  const [openId, setOpen] = useState<string | null>(null);
  const detail = useRef<HTMLDivElement>(null);
  const shown = recs.filter((r) => filter === "all" || r.kind === filter);
  const current = shown.find((r) => r.id === openId) ?? shown[0];

  function choose(id: string) {
    setOpen(id);
    if (matchMedia("(max-width: 860px)").matches) requestAnimationFrame(() => detail.current?.scrollIntoView({ block: "start" }));
  }
  return (
    <main>
      <section className="lead">
        <h1>{recs.length ? `${pct(Math.min(s.removable / s.risk, 1))} of your app access risk can go` : "Nothing left to review"}</h1>
        <p>{people(s.people)} gave {s.apps} apps access to company accounts. Each block is one finding, and its width is the risk it removes.</p>
        <div className="strip" role="group" aria-label="Findings by risk removed">
          {recs.map((r) => (
            <button key={r.id} className={r.kind} style={{ flexGrow: r.risk_removed }} aria-pressed={r.id === current?.id}
              title={`${TITLE[r.kind](r)}: ${num(r.risk_removed)} points`} aria-label={TITLE[r.kind](r)} onClick={() => { setFilter("all"); choose(r.id); }} />
          ))}
          <span className="rest" style={{ flexGrow: Math.max(s.risk - s.removable, 0) }} />
        </div>
        <ul className="legend"><li className="investigate">Changed behaviour</li><li className="revoke">Not needed</li><li className="narrow">Too broad</li><li className="rest">Access in use</li></ul>
        {s.demo && <p className="aside">Demo company: the people and apps are made up, the permissions and API calls are real ones from Google and Microsoft.</p>}
      </section>
      <div className="panes">
        <section aria-label="Findings">
          <div className="filters" role="group" aria-label="Show">
            {FILTERS.map(([id, label]) => <button key={id} aria-pressed={filter === id} onClick={() => setFilter(id)}>{label} <b>{recs.filter((r) => id === "all" || r.kind === id).length}</b></button>)}
          </div>
          {!shown.length && <p className="aside">No open findings here.</p>}
          <ol className="list">
            {shown.map((r) => (
              <li key={r.id}><button className={r.kind} aria-current={r.id === current?.id || undefined} onClick={() => choose(r.id)}>
                <span><b>{TITLE[r.kind](r)}</b><small>{r.app.does || "Purpose unknown"}</small></span><em>−{num(r.risk_removed)}</em></button></li>
            ))}
          </ol>
        </section>
        <div ref={detail} className="detail-slot">{current && <Detail key={current.id + current.version} r={current} api={api} permissions={permissions} act={act} />}</div>
      </div>
    </main>
  );
}

function Detail({ r, api, permissions, act }: { r: Rec; api: Api; permissions: Record<string, Permission>; act: Act }) {
  const [spare, setSpare] = useState<number[]>([]);
  const [busy, setBusy] = useState(false);
  const [why, setWhy] = useState<Explained>();
  const e = r.evidence;
  const chosen = (e.grants?.length ?? 0) - spare.length;

  async function decide(action: "approve" | "dismiss") {
    setBusy(true);
    await act(async () => {
      const undo = await api.decide(r, action, spare);
      const text = action === "dismiss" ? `${r.app.name} hidden for 90 days.` : r.kind === "narrow" ? `Request to ${r.app.name} approved.` : `${r.app.name} removed from ${people(chosen)}.`;
      return { text, undo };
    });
    setBusy(false);
  }
  return (
    <article className="detail">
      <h2>{TITLE[r.kind](r)}</h2>
      <p className="meta">{r.app.does || "Purpose unknown"} on {r.app.vendor === "google" ? "Google Workspace" : "Microsoft 365"}{r.app.verified === false && <span className="flag">Unverified publisher</span>}</p>
      <p className="why">{why?.text ?? r.why}</p>
      {api.explain && !why && <button className="link" onClick={async () => setWhy(await api.explain!(r).catch(() => ({ text: r.why, source: "template" as const, note: "Couldn't get an explanation." })))}>Reword with AI</button>}
      {why && <p className="aside">{why.source === "model" ? "Reworded by AI. Every number and permission was checked against the evidence." : why.note}</p>}

      {r.kind === "narrow" && <Narrow r={r} permissions={permissions} />}
      {r.kind === "investigate" && (
        <dl className="jump"><div><dt>Before</dt><dd>{e.mb_per_day_before} MB a day</dd></div><div className="now"><dt>Now</dt><dd>{e.mb_per_day_now} MB a day</dd></div></dl>
      )}
      {r.kind === "revoke" && <People grants={e.grants!} spare={spare} setSpare={setSpare} />}

      <div className="actions">
        <button className="primary" disabled={busy || (!!e.grants && !chosen)} onClick={() => decide("approve")}>{DO[r.kind]}{r.kind !== "narrow" && ` for ${people(chosen)}`}</button>
        <button disabled={busy} onClick={() => decide("dismiss")}>Hide for 90 days</button>
      </div>
      <p className="aside">{r.kind === "narrow"
        ? "Only the vendor can ask for fewer permissions. Approving records the request for you to send them."
        : "Approving records the decision and adds it to your removal list. Nothing is sent to Google or Microsoft."}</p>
    </article>
  );
}

function Narrow({ r, permissions }: { r: Rec; permissions: Record<string, Permission> }) {
  const e = r.evidence;
  const row = (names: string[], kind: string, label: string) => names.map((n) => {
    const p = permissions[n];
    return <li key={n} className={kind}><span className="verdict">{label}</span><div><code>{n}</code><small>{p ? `${p.text} ` : ""}</small>
      {p && <small className="level">{p.level_name} risk{p.estimated && ", our estimate"}</small>}</div></li>;
  });
  return (
    <>
      <div className="shrink" role="img" aria-label={`Risk per person falls from ${e.before} to ${e.after} points`}>
        <span>Now, {e.before} points each</span><div style={{ width: "100%" }} />
        <span>After, {e.after} points</span><div className="after" style={{ width: `${(100 * e.after!) / e.before!}%` }} />
      </div>
      <ul className="perms">{row(e.drop!, "drop", "Drop")}{row(e.add!, "add", "Use instead")}{row(e.keep!, "keep", "Keep")}</ul>
      {Object.entries(e.narrower ?? {}).map(([n, catch_]) => <p key={n} className="hint">Worth asking the vendor: would <code>{n}</code> do? It {catch_}, so the log can't tell us.</p>)}
      <details><summary>What it did in {e.watched_days} days</summary>
        <div className="scroll"><table><thead><tr><th>API call</th><th>Times</th><th>Allowed by</th></tr></thead>
          <tbody>{e.calls!.map((c) => <tr key={c.call}><td><code>{c.call}</code></td><td>{num(c.calls)}</td><td><code>{c.allowed_by}</code></td></tr>)}</tbody></table></div>
      </details>
    </>
  );
}

function People({ grants, spare, setSpare }: { grants: Rec["evidence"]["grants"] & object; spare: number[]; setSpare: (s: number[]) => void }) {
  const [all, setAll] = useState(false);
  const shown = all ? grants : grants.slice(0, 6);
  return (
    <>
      <h3>Untick anyone who should keep it</h3>
      <ul className="people">
        {shown.map((g) => (
          <li key={g.grant_id}><label>
            <input type="checkbox" checked={!spare.includes(g.grant_id)} onChange={(e) => setSpare(e.target.checked ? spare.filter((x) => x !== g.grant_id) : [...spare, g.grant_id])} />
            <span><b>{g.person}</b><small>{g.dept}. {g.never_used ? "Not used in the last 270 days" : `Last used ${g.days_since_use} days ago`}{g.similar_total > 0 && `. ${g.similar_using} of ${g.similar_total} similar colleagues still use it`}.</small></span>
            <em>{g.need < 0.01 ? "under 1%" : pct(g.need)}<small>will need it</small></em></label></li>
        ))}
      </ul>
      {grants.length > 6 && <button className="link" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${grants.length}`}</button>}
    </>
  );
}

function HistoryPage({ api, undo, stamp }: { api: Api; undo: (id: number) => Promise<void>; stamp: unknown }) {
  const [h, setH] = useState<History>();
  useEffect(() => { api.history().then(setH); }, [api, stamp]);
  if (!h) return <p className="notice">Loading history…</p>;
  const verb = { approve: "approved", dismiss: "hid", undo: "undid" };
  return (
    <main className="narrow-page"><h1>History</h1>
      {!h.intact && <p className="notice bad">The log no longer matches its own checksums. Someone edited or deleted an entry outside Overscope.</p>}
      {!h.entries.length && <p>Decisions you make in Review appear here, and you can undo them.</p>}
      <ol className="log">{h.entries.map((e) => (
        <li key={e.id}><span><b>{e.actor}</b> {verb[e.action]} {e.action === "undo" ? `decision ${e.detail.undoes}` : `decision ${e.id}`} on {e.detail.app}
          {e.action === "approve" && e.detail.people ? `, ${people(e.detail.people)}` : ""}<small>{new Date(e.at).toLocaleString()}</small></span>
          {e.action !== "undo" && (e.undone_by ? <small>Undone</small> : <button onClick={() => undo(e.id)}>Undo</button>)}</li>))}</ol>
    </main>
  );
}

function Accuracy({ api }: { api: Api }) {
  const [d, setD] = useState<Evaluation>();
  useEffect(() => { api.evaluation().then(setD); }, [api]);
  if (!d) return <p className="notice">Loading results…</p>;
  const { need, least_privilege: lp } = d.results;
  const rows = [["Overscope", need.model] as const, ...Object.entries(need.rules).map(([k, v]) => [`Unused for ${k} days`, v] as const)];
  return (
    <main className="narrow-page"><h1>How far to trust this</h1>
      <h2>Choosing smaller permissions</h2>
      <p>For {num(lp.calls)} Microsoft 365 calls with more than one valid permission, Overscope picked the one Microsoft marks as least privileged {pct(lp.agreement)} of the time. Picking at random gets {pct(lp.random_pick)}.</p>
      <h2>Predicting who still needs an app</h2>
      <p>Tested on ten made-up companies the model never saw. Real companies will behave differently, so treat its predictions as a starting point and check the names.</p>
      <div className="scroll"><table className="compare"><thead><tr><th>Method</th><th>Unneeded access found</th><th>Removed by mistake</th></tr></thead>
        <tbody>{rows.map(([name, o]) => <tr key={name} className={name === "Overscope" ? "ours" : ""}><td>{name}</td>
          <td><i style={{ width: pct(o.caught * 0.6) }} /> {pct(o.caught)}</td><td><i className="bad" style={{ width: pct(o.wrong * 2) }} /> {(o.wrong * 100).toFixed(1)}%</td></tr>)}</tbody></table></div>
      <p className="aside">"Removed by mistake" is the share of removals where the person used the app again within 90 days.</p>
      <h2>What it can't know</h2>
      <p>Some narrow permissions only cover part of the data, such as files a person picks. A log can't show whether that is enough, so Overscope raises them as a question for the vendor and never as a swap.</p>
    </main>
  );
}
