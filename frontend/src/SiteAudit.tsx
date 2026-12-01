import { useState } from "react";
import { apiBase, request } from "./api";
import { errorText, Status, useData } from "./data";
import { Plot } from "./Trends";

type Run = { id: string; status: string; date: string; reason?:string };
type Counts = Record<string, number>;
type Progress = Run & { discovered: number; limit: number; reason?: string; counts: Counts; statuses: Counts; depth: Counts; severity: Counts; indexability: Counts; pagerank: Counts; incoming_distribution: Counts; sitemaps: unknown; anchors?: [string, number][]; robots: unknown; requests: number; request_rate?: number; active_seconds: number; timing: unknown };
type Metrics = { pagerank: number; linking_pages: number; reachable_depth: number | null };
type Page = { url: string; state: string; status?: number; title?: string; depth: number; indexability?: string; graph?: Metrics };
type Issue = { issue_id: string; url: string; rule: string; severity: string; status: string; notes: string; evidence: { recommendation: string } };
type Detail = Page & { evidence: Record<string, unknown>; broken_incoming?: number; redirecting_incoming?: number; incoming: unknown; history: unknown; search_console_page?: string };
const sections = ["Overview", "Pages", "Indexability", "Redirects", "Internal links", "Architecture", "Sitemaps", "Hreflang", "Issues", "Settings"] as const;
type Section = typeof sections[number];
const states = ["Open", "Reviewing", "Accepted exception", "Ignored", "Resolved"];
const params = (values: Record<string, string | number>) => new URLSearchParams(Object.entries(values).map(([key, value]) => [key, String(value)])).toString();
const inspect = (value: unknown) => JSON.stringify(value, null, 2);

function Distribution({ title, counts }: { title: string; counts: Counts }) {
  if (!Object.keys(counts).length) return null;
  return <Plot title={title} option={{ tooltip: { trigger: "axis" }, xAxis: { type: "category", data: Object.keys(counts), axisLabel: { rotate: 25 } }, yAxis: { type: "value" }, series: [{ type: "bar", data: Object.values(counts) }] }} />;
}

function IssueReview({ item, save }: { item: Issue; save: (id: string, status: string, notes: string) => void }) {
  const [status, setStatus] = useState(item.status);
  const [notes, setNotes] = useState(item.notes);
  return <form onSubmit={event => { event.preventDefault(); save(item.issue_id, status, notes); }}>
    <select aria-label="Review status" value={status} onChange={event => setStatus(event.target.value)}>{states.map(value => <option key={value}>{value}</option>)}</select>
    <input aria-label="Review notes" value={notes} maxLength={5000} onChange={event => setNotes(event.target.value)} />
    <button type="submit">Save review</button>
  </form>;
}

export default function SiteAudit({ path, initial="", initialRun="", openTrends }: { path: string; initial?:string; initialRun?:string; openTrends?: (page: string) => void }) {
  const root = path + "/audit";
  const [section, setSection] = useState<Section>("Overview");
  const [id, setId] = useState(initialRun);
  const [url, setUrl] = useState(initial);
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [indexability, setIndexability] = useState("");
  const [kind, setKind] = useState("all");
  const [sort, setSort] = useState("url");
  const [severity, setSeverity] = useState("");
  const [reviewStatus, setReviewStatus] = useState("");
  const [investigation, setInvestigation] = useState("");
  const [focus, setFocus] = useState("");
  const [language, setLanguage] = useState("");
  const [http, setHttp] = useState("");
  const [depth, setDepth] = useState(30);
  const [draft, setDraft] = useState<string>();
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [historyPage, setHistoryPage] = useState(1);
  const runs = useData<Run[]>(root + "/runs?" + params({ page: historyPage }), 4000);
  const config = useData<Record<string, unknown>>(root + "/config");
  const selected = id || (initial ? runs.data?.find(item=>item.reason!=="Sitemap snapshot" && item.status==="completed")?.id : undefined) || runs.data?.[0]?.id;
  const run = selected ? root + "/runs/" + selected : undefined;
  const progress = useData<Progress>(run, 2000);
  const report = section === "Issues" || section === "Hreflang" ? "issues" : "pages";
  const pageFilters = params({ q, page, kind: section === "Redirects" ? "redirect" : section === "Sitemaps" ? "sitemap" : kind, sort, investigation, indexability_state: section === "Indexability" ? indexability : "" });
  const issueFilters = params({ q: section === "Hreflang" && !q ? "hreflang" : q, page, severity, status: reviewStatus });
  const filter = report === "issues" ? issueFilters : pageFilters;
  const table = useData<{ total: number; items: (Page | Issue)[] }>(run && !["Overview", "Settings"].includes(section) ? run + "/" + report + "?" + filter : undefined, 4000);
  const graph = useData<{ eligible: number; nodes: (Page & Metrics)[]; edges: { source: string; target: string }[] }>(run && ["Architecture", "Internal links"].includes(section) ? run + "/graph?" + params({ q, focus, language, max_depth: depth, ...(http ? { status: http } : {}) }) : undefined);
  const details = useData<Detail>(run && url ? run + "/page?" + params({ url }) : undefined);
  const status = progress.data?.status;

  async function mutate(action: () => Promise<unknown>, success: string) {
    setBusy(true); setError(""); setNotice("");
    try { await action(); runs.refresh(); progress.refresh(); table.refresh(); setNotice(success); }
    catch (err) { setError(errorText(err)); }
    finally { setBusy(false); }
  }

  return <section className="intelligence-stack">
    <h2>Site Audit</h2>
    <div className="date-bar">
      <button disabled={busy || !config.data} onClick={() => void mutate(async () => {
        const result = await request<{ id: string }>(root + "/runs", { method: "POST" });
        setId(result.id); setUrl(""); setSection("Overview");
      }, "Crawl queued.")}>Start crawl</button>
      <select aria-label="Crawl run" value={selected || ""} onChange={event => { setId(event.target.value); setUrl(""); setPage(1); setFocus(""); }}>
        {!runs.data?.length && <option value="">No crawl runs on this page</option>}
        {id && !runs.data?.some(item => item.id === id) && <option value={id}>Selected crawl</option>}
        {runs.data?.map(item => <option key={item.id} value={item.id}>{item.date.slice(0, 16).replace("T", " ")} · {item.status}</option>)}
      </select>
      <button disabled={historyPage === 1} onClick={() => { setHistoryPage(historyPage - 1); setId(""); setUrl(""); }}>Newer runs</button>
      <button disabled={(runs.data?.length ?? 0) < 25} onClick={() => { setHistoryPage(historyPage + 1); setId(""); setUrl(""); }}>Older runs</button>
      {run && status && ([
        ...(["queued", "running"].includes(status) ? ["pause", "cancel"] : []),
        ...(status === "paused" ? ["resume", "cancel"] : []),
        ...(["failed", "completed", "cancelled"].includes(status) ? ["retry"] : []),
      ]).map(action => <button key={action} disabled={busy} onClick={() => void mutate(() => request(run + "/" + action, { method: "POST" }), "Crawl updated.")}>{action[0].toUpperCase() + action.slice(1)}</button>)}
    </div>
    <nav aria-label="Site audit navigation">{sections.map(item => <button key={item} aria-current={section === item ? "page" : undefined} onClick={() => { setSection(item); setPage(1); setQ(""); setKind("all"); setInvestigation(""); }}>{item}</button>)}</nav>
    {(error || runs.error || config.error || progress.error || table.error || graph.error || details.error) && <Status error={error || runs.error || config.error || progress.error || table.error || graph.error || details.error} />}
    {notice && <Status>{notice}</Status>}
    {section === "Settings" && config.data && <form className="intelligence-stack" onSubmit={event => {
      event.preventDefault();
      void mutate(async () => {
        await request(root + "/config", { method: "PUT", body: JSON.stringify(JSON.parse(draft ?? inspect(config.data))) });
        config.refresh(); setDraft(undefined);
      }, "Crawl settings saved.");
    }}>
      <label htmlFor="audit-config">Project crawl settings</label>
      <p>Start URLs and allowed hosts must belong to the project domain. Include and exclude values match URL substrings. Set crawl limits before starting a run. Map a normalized URL to rule identifiers in rule_exceptions to suppress those findings for that URL.</p>
      <textarea id="audit-config" rows={23} value={draft ?? inspect(config.data)} onChange={event => setDraft(event.target.value)} />
      <button disabled={busy}>Save settings</button>
    </form>}
    {section !== "Settings" && !run && runs.data && <Status>Start a crawl to see audit evidence.</Status>}
    {section === "Overview" && progress.data && <><p role="status">Crawl {status} · {progress.data.discovered} of {progress.data.limit} URL capacity · {progress.data.requests} requests · {progress.data.request_rate ?? 0}/s overall · {Math.round(progress.data.active_seconds)} active seconds {progress.data.reason && "· " + progress.data.reason}</p>
      <div className="opportunity-charts">
        <Distribution title="URL crawl states" counts={progress.data.counts} />
        <Distribution title="HTTP status codes" counts={progress.data.statuses} />
        <Distribution title="Discovery depth" counts={progress.data.depth} />
        <Distribution title="Finding severity" counts={progress.data.severity} />
        <Distribution title="Observed indexability signals" counts={progress.data.indexability} />
      </div>
      <details><summary>Robots and processing timings</summary><pre>{inspect({ robots: progress.data.robots, milliseconds: progress.data.timing })}</pre></details>
    </>}
    {section === "Sitemaps" && progress.data && <details open><summary>Sitemap fetch and parsing evidence</summary><pre>{inspect(progress.data.sitemaps)}</pre></details>}
    {run && !["Overview", "Settings"].includes(section) && <>
      <div className="date-bar">
        <input aria-label="Filter audit rows" placeholder="Filter URL or rule" value={q} maxLength={250} onChange={event => { setQ(event.target.value); setPage(1); }} />
        {report === "issues" ? <>
          <select aria-label="Finding severity" value={severity} onChange={event => { setSeverity(event.target.value); setPage(1); }}><option value="">All severities</option>{["Critical", "Warning", "Notice", "Informational"].map(value => <option key={value}>{value}</option>)}</select>
          <select aria-label="Finding status" value={reviewStatus} onChange={event => { setReviewStatus(event.target.value); setPage(1); }}><option value="">All review statuses</option>{states.map(value => <option key={value}>{value}</option>)}</select>
        </> : <>
          {!["Redirects", "Sitemaps"].includes(section) && <select aria-label="URL state filter" value={kind} onChange={event => { setKind(event.target.value); setPage(1); }}>{["all", "error", "robots", "excluded", "queued"].map(value => <option key={value}>{value}</option>)}</select>}
          {section === "Indexability" && <select aria-label="Observed indexability filter" value={indexability} onChange={event => { setIndexability(event.target.value); setPage(1); }}><option value="">All indexability signals</option>{Object.keys(progress.data?.indexability ?? {}).map(value => <option key={value}>{value}</option>)}</select>}
          <select aria-label="Sort audit URLs" value={sort} onChange={event => { setSort(event.target.value); setPage(1); }}>{["url", "status", "depth"].map(value => <option key={value}>{value}</option>)}</select>
        </>}
        <a href={apiBase + run + "/export/" + report + "?" + filter}>Export {report} CSV</a>
        {["Architecture", "Internal links"].includes(section) && <a href={apiBase + run + "/export/links?" + params({ q, destination: focus })}>Export links CSV</a>}
      </div>
      {["Architecture", "Internal links"].includes(section) && <>
        <div className="date-bar">
          <select aria-label="Architecture investigation" value={investigation} onChange={event => { setInvestigation(event.target.value); setPage(1); }}>
            <option value="">All pages</option>{Object.entries({ orphans: "Potential orphans", weak: "Weakly linked", deep: "Deep pages", dead_ends: "Dead ends", broken_links: "Broken destinations", redirecting_links: "Redirecting destinations" }).map(([value, label]) => <option value={value} key={value}>{label}</option>)}
          </select>
          <input aria-label="Graph language" placeholder="Language code" value={language} onChange={event => setLanguage(event.target.value)} />
          <input aria-label="Graph HTTP status" placeholder="HTTP status" inputMode="numeric" value={http} onChange={event => setHttp(event.target.value.replace(/[^0-9]/g, "").slice(0, 3))} />
          <label>Maximum graph depth <input type="number" min={0} max={30} value={depth} onChange={event => setDepth(Math.max(0, Math.min(30, Number(event.target.value))))} /></label>
          {focus && <button onClick={() => setFocus("")}>Clear graph focus</button>}
        </div>
        {section === "Internal links" && progress.data?.anchors && <Distribution title="Most frequent internal anchor text" counts={Object.fromEntries(progress.data.anchors.slice(0, 15))} />}
        {graph.data && <p>{graph.data.nodes.length} of {graph.data.eligible} matching nodes displayed. Node size represents PageRank. Arrows point toward linked destinations. Select a node to inspect it.</p>}
        {graph.data && graph.data.nodes.length > 0 && <Plot title="Internal link graph" click={index => {
          const node = graph.data?.nodes[index]; if (node) { setUrl(node.url); }
        }} option={{ tooltip: {}, series: [{ type: "graph", layout: "force", roam: true, force: { repulsion: 100 },
          data: graph.data.nodes.map(node => ({ id: node.url, name: node.url, symbolSize: Math.min(42, 9 + node.pagerank * 200) })),
          links: graph.data.edges, edgeSymbol: ["none", "arrow"] }] }} />}
        {progress.data && <div className="opportunity-charts"><Distribution title="Internal PageRank distribution" counts={progress.data.pagerank} /><Distribution title="Incoming linking pages (10 represents 10 or more)" counts={progress.data.incoming_distribution} /></div>}
      </>}
      {table.data && <><p>{table.data.total} matching rows</p><div className="table-scroll"><table>
        <thead><tr>{(report === "issues" ? ["URL", "Finding", "Severity", "Investigation", "Review"] : ["URL", "Title", "HTTP / state", "Depth", "Indexability", "Linking pages", "PageRank"]).map(column => <th key={column}>{column}</th>)}</tr></thead>
        <tbody>{table.data.items.map(item => "issue_id" in item ? <tr key={item.issue_id}>
          <td><button onClick={() => setUrl(item.url)}>{item.url}</button></td><td>{item.rule}</td><td>{item.severity}</td><td>{item.evidence.recommendation}<details><summary>Finding evidence</summary><pre>{inspect(item.evidence)}</pre></details></td>
          <td><IssueReview item={item} save={(issueId, review, notes) => void mutate(() => request(root + "/reviews/" + issueId, { method: "PUT", body: JSON.stringify({ status: review, notes }) }), "Review saved.")} /></td>
        </tr> : <tr key={item.url}><td><button onClick={() => setUrl(item.url)}>{item.url}</button></td><td>{item.title}</td><td>{item.status ?? "—"} · {item.state}</td><td>{item.depth}</td><td>{item.indexability}</td><td>{item.graph?.linking_pages}</td><td>{item.graph?.pagerank.toFixed(5)}</td></tr>)}</tbody>
      </table></div><div className="date-bar"><button disabled={page === 1} onClick={() => setPage(page - 1)}>Previous page</button><span>Page {page}</span><button disabled={page * 50 >= table.data.total} onClick={() => setPage(page + 1)}>Next page</button></div></>}
    </>}
    {url && <article className="audit-detail"><h3>URL evidence</h3><p>{url}</p><button onClick={() => setUrl("")}>Close details</button>
      {details.data && <><p>{details.data.state} · {details.data.indexability}</p>
        <button onClick={() => { setFocus(url); setSection("Architecture"); setPage(1); }}>Focus link graph</button>
        {details.data.search_console_page && openTrends && <button onClick={() => openTrends(details.data!.search_console_page!)}>Open Search Console page trends</button>}
        <details open><summary>Fetch, redirects and page extraction</summary><pre>{inspect(details.data.evidence)}</pre></details>
        <details><summary>Incoming links</summary><p>{details.data.broken_incoming ?? 0} linking references to this broken destination · {details.data.redirecting_incoming ?? 0} linking references to this redirect</p><pre>{inspect(details.data.incoming)}</pre></details>
        <details><summary>Crawl history</summary><pre>{inspect(details.data.history)}</pre></details>
      </>}
    </article>}
  </section>;
}
