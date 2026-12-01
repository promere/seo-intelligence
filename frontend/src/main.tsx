import { lazy, Suspense, useEffect, useState, type FormEvent } from "react";
import { createRoot } from "react-dom/client";
import { apiBase, pacificToday, previousPeriod, request, shiftDate } from "./api";
const Chart = lazy(() => import("./Chart"));
const EntityInsights = lazy(() => import("./EntityInsights"));
const Topics = lazy(() => import("./Topics"));
const Cannibalization = lazy(() => import("./Cannibalization"));
const Operations = lazy(() => import("./Operations"));
const GlobalSearch = lazy(() => import("./GlobalSearch"));
const CommandCenter = lazy(() => import("./CommandCenter"));
const Reports = lazy(() => import("./Reports"));
const Investigations = lazy(() => import("./Investigations"));
const Optimization = lazy(() => import("./Optimization"));
const ChangeHistory = lazy(() => import("./ChangeHistory"));
const ContentIntelligence = lazy(() => import("./ContentIntelligence"));
const Indexing = lazy(() => import("./Indexing"));
const SiteAudit = lazy(() => import("./SiteAudit"));
const Trends = lazy(() => import("./Trends"));
const Opportunities = lazy(() => import("./Opportunities"));
import { Button, Card } from "./components/ui/primitives";
import { errorText, Status, useData } from "./data";
import { Intelligence, KeywordDetail, BrandSettings } from "./Intelligence";
import "./styles.css";

type Project = { id: string; name: string; primary_domain: string; gsc_property_id: string; gsc_property_type: string; platform: string; timezone: string; status: string };
type List<T> = { items: T[]; total: number; total_pages: number };
type Metric = "clicks" | "impressions" | "ctr" | "position" | "keyword_count" | "page_count";
type Row = Record<string, string | number | null>;
type Dashboard = {
  has_data: boolean; disclaimer: string;
  kpis: { period: Record<Metric, number | null> & { covered_days: number; requested_days: number; disclosed_query_clicks: number | null }; comparison: Record<Metric, number | null> | null };
  trend: (Record<Metric, number | null> & { date: string })[];
  device_distribution: { device: string; clicks: number }[];
  country_distribution: { country: string; clicks: number }[];
  position_distribution: Record<string, number>;
  data_freshness: { latest_data_date: string | null; last_sync_at: string | null };
};
type Job = { id: string; project_id: string; job_type: string; status: string; created_at: string; started_at: string | null; completed_at: string | null; records_imported: number; api_requests: number; error_message: string | null };
const tabs = ["Overview", "Keywords", "Keyword Groups", "Watchlists", "Opportunities", "Trends", "Cannibalization", "Keyword Clusters", "Pages", "Site Audit", "Indexing", "Content Intelligence", "Change History", "Optimization Actions", "SEO Investigations", "Reports", "Operations", "Sync jobs", "Settings"] as const;
type Tab = typeof tabs[number];
const navigation: Record<string, Tab[]> = {
  "Overview":["Overview"],
  "Search Intelligence":["Keywords","Pages","Keyword Groups","Watchlists","Opportunities","Trends","Cannibalization","Keyword Clusters"],
  "Website Intelligence":["Site Audit","Indexing","Content Intelligence","Change History"],
  "Optimization":["Optimization Actions","SEO Investigations"],
  "Operations":["Reports","Operations","Sync jobs","Settings"],
};
const metrics: [Metric, string][] = [["clicks", "Clicks"], ["impressions", "Impressions"], ["ctr", "Average CTR"], ["position", "Average observed position"], ["keyword_count", "Observed keywords"], ["page_count", "Observed pages"]];
const number = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 });
const fmt = (v: number | null | undefined, metric = "") => v == null ? "—" : metric === "ctr" ? `${number.format(v * 100)}%` : number.format(v);


function PortfolioProject({ project, select }: { project: Project; select: () => void }) {
  const { data, error } = useData<Dashboard>(`/projects/${project.id}/dashboard?start=${shiftDate(pacificToday(), -30)}&end=${shiftDate(pacificToday(), -3)}`);
  return <Card className="form-card">
    <h2>{project.name}</h2><p>{project.primary_domain}</p>
    {error && <Status error={error} />}
    {data && (data.has_data ? <p>Last 28 days · {fmt(data.kpis.period.clicks)} clicks · {fmt(data.kpis.period.impressions)} impressions
      {data.kpis.period.covered_days < data.kpis.period.requested_days && " · Partial coverage"}</p> :
      <p>No finalized data in the last 28 days.</p>)}
    <Button onClick={select}>Open overview</Button>
  </Card>;
}

function Overview({ path, range, openSettings }: { path: string; range: string; openSettings: () => void }) {
  const { data, error } = useData<Dashboard>(`${path}/dashboard?${range}`);
  const [metric, setMetric] = useState<Metric>("clicks");
  if (error || !data) return <Status error={error}>Loading performance…</Status>;
  if (!data.has_data) return <Card className="empty"><h2>No search data in this range</h2><p>Choose another date range or start a historical import.</p><Button onClick={openSettings}>Open project settings</Button></Card>;
  const label = metrics.find(([key]) => key === metric)?.[1] || "";
  const { period, comparison } = data.kpis;
  return <Suspense fallback={<Status>Loading performance charts…</Status>}>
    {period.covered_days < period.requested_days && <Status>Partial coverage: {period.covered_days} of {period.requested_days} days imported.</Status>}
    <div className="metric-grid">{metrics.map(([key, title]) => (
      <Card key={key} className="metric"><span>{title}</span><strong>{fmt(period[key], key)}</strong>
        {comparison && <small>Comparison {fmt(comparison[key], key)}</small>}</Card>
    ))}</div>
    <Card className="chart-card">
      <div className="section-heading"><div><h2>Search performance</h2><p>Finalized Google Search Console data · Pacific Time</p></div>
        <select aria-label="Chart metric" value={metric} onChange={e => setMetric(e.target.value as Metric)}>
          {metrics.slice(0, 4).map(([key, title]) => <option key={key} value={key}>{title}</option>)}
        </select>
      </div>
      <Chart label={label + " over time"} option={{
        color: ["#287b66"], tooltip: { renderMode: "richText", trigger: "axis", valueFormatter: (value: number) => fmt(value, metric) },
        grid: { top: 20, right: 35, bottom: 62, left: 65 },
        xAxis: { type: "category", data: data.trend.map(row => row.date) },
        yAxis: { type: "value", inverse: metric === "position", axisLabel: { formatter: (value: number) => fmt(value, metric) } },
        dataZoom: [{ type: "inside" }, { type: "slider", height: 18, bottom: 10 }],
        series: [{ name: label, type: "line", showSymbol: false, areaStyle: { opacity: .11 }, data: data.trend.map(row => row[metric]) }],
      }} />
    </Card>
    <div className="distribution-grid">
      {[
        { title: "Clicks by device", items: data.device_distribution.map(row => [row.device, row.clicks] as const) },
        { title: "Clicks by country", items: data.country_distribution.map(row => [row.country, row.clicks] as const) },
        { title: "Observed keyword positions", items: Object.entries(data.position_distribution) },
      ].map(({ title, items }) => <Card className="chart-card" key={title}><h2>{title}</h2>
        {items.some(([, value]) => value > 0) ? <Chart label={title} option={{
          color: ["#287b66"], grid: { containLabel: true, left: 12, right: 28, top: 20, bottom: 24 },
          tooltip: { renderMode: "richText", trigger: "axis" }, xAxis: { type: "value" },
          yAxis: { type: "category", inverse: true, data: items.map(([name]) => name) },
          series: [{ type: "bar", data: items.map(([, value]) => value) }],
        }}/> : <p className="message">No observations in this range.</p>}
      </Card>)}
    </div>
    {period.disclosed_query_clicks != null && <p className="message">{fmt(period.disclosed_query_clicks)} clicks attributed to disclosed queries. Property total {fmt(period.clicks)} clicks.</p>}
    <Status>Latest observed date {data.data_freshness.latest_data_date ?? "unavailable"}. {data.disclaimer}</Status>
  </Suspense>;
}

function Explorer({ kind, path, range, onKeyword, onPage }: { kind: "keywords" | "pages"; path: string; range: string; onKeyword?: (keyword: string) => void; onPage?: (page: string) => void }) {
  const [page, setPage] = useState(1);
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");
  const [sort, setSort] = useState("impressions");
  const [direction, setDirection] = useState("desc");
  const params = new URLSearchParams(range);
  params.set("q", query); params.set("sort_by", sort); params.set("sort_dir", direction);
  const base = `${path}/${kind}`;
  const { data, error } = useData<List<Row>>(`${base}?${params}&page=${page}`);
  const label = kind === "keywords" ? "Keyword" : "Page URL";
  const [watchMessage, setWatchMessage] = useState("");
  const [watchError, setWatchError] = useState("");
  async function track(value: string) {
    try {
      await request(path + "/intelligence/watchlist", { method: "POST", body: JSON.stringify({query: value}) });
      setWatchError(""); setWatchMessage("Added to the watchlist.");
    } catch (error) { setWatchError(errorText(error)); }
  }
  return <Card className="table-card">
    <div className="section-heading"><form onSubmit={e => { e.preventDefault(); setQuery(search); setPage(1); }}>
      <input aria-label={`Search ${kind}`} type="search" placeholder={`Search ${kind}`} value={search} onChange={e => setSearch(e.target.value)} />
      <Button>Search</Button>
    </form><a className="action-link" href={`${apiBase}${base}/export?${params}`}>Export CSV</a></div>
    {error || !data ? <Status error={error}>Loading {kind}…</Status> : <>
      <div className="table-scroll"><table><thead><tr>
        {[[kind === "keywords" ? "query" : "page", label], ...metrics.slice(0, 4)].map(([key, title]) =>
          <th key={key} aria-sort={sort === key ? direction === "asc" ? "ascending" : "descending" : "none"}>
            <button onClick={() => { setDirection(sort === key && direction === "desc" ? "asc" : "desc"); setSort(key); setPage(1); }}>{title}</button>
          </th>)}
      </tr></thead><tbody>{data.items.map(row => {
        const value = String(row.query ?? row.page);
        return <tr key={value}><td>{onKeyword ? <div className="actions"><button className="text-button" onClick={() => onKeyword(value)}>{value}</button><button className="text-button" onClick={() => void track(value)}>Watch</button></div> : onPage ? <button className="text-button" onClick={() => onPage(value)}>{value}</button> : value}</td>{metrics.slice(0, 4).map(([key]) => <td key={key}>{fmt(typeof row[key] === "number" ? row[key] : null, key)}</td>)}</tr>;
      })}</tbody></table></div>
      {(watchError || watchMessage) && <Status error={watchError}>{watchMessage}</Status>}
      {!data.items.length && <Status>No observations match this date range and search.</Status>}
      <div className="table-footer"><span>{number.format(data.total)} results</span><div>
        <Button disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</Button>
        <span>Page {page} of {Math.max(data.total_pages, 1)}</span>
        <Button disabled={page >= data.total_pages} onClick={() => setPage(page + 1)}>Next</Button>
      </div></div>
    </>}
  </Card>;
}

function SyncJobs({ project }: { project?: Project }) {
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState("");
  const [failure, setFailure] = useState("");
  const [busy, setBusy] = useState(false);
  const { data, error, refresh } = useData<List<Job>>(`/jobs?page=${page}${project ? "&project_id=" + project.id : ""}`, 5000);
  const details = useData<{ sync_job: Job; partition_summary: Record<string, number> }>(selected ? "/jobs/" + selected : undefined, 5000);
  async function act(job: Job, retry: boolean) {
    setBusy(true); setFailure("");
    try { await request(`/jobs/${job.id}${retry ? "/retry" : ""}`, { method: retry ? "POST" : "DELETE" }); refresh(); details.refresh(); }
    catch (e) { setFailure(errorText(e)); } finally { setBusy(false); }
  }
  return <Card className="table-card">
    {(failure || error) && <Status error={failure || error} />}
    {!data?.items.length && <Status>{data ? "No sync jobs yet." : "Loading jobs…"}</Status>}
    {!!data?.items.length && <><div className="table-scroll"><table><thead><tr><th>Job</th><th>Status</th><th>Queued</th><th>Records</th><th>Requests</th><th>Actions</th></tr></thead><tbody>
      {data.items.map(job => <tr key={job.id}><td><button className="text-button" onClick={() => setSelected(job.id)}>{job.job_type}</button></td>
        <td><span className="status-tag">{job.status}</span></td><td>{new Date(job.created_at).toLocaleString()}</td>
        <td>{number.format(job.records_imported)}</td><td>{number.format(job.api_requests)}</td><td>
          {["pending", "running", "failed", "cancelled"].includes(job.status) && <Button disabled={busy}
            onClick={() => void act(job, ["failed", "cancelled"].includes(job.status))}>{["failed", "cancelled"].includes(job.status) ? "Retry" : "Cancel"}</Button>}
        </td></tr>)}
    </tbody></table></div><div className="table-footer"><span>{data.total} jobs</span><div>
      <Button disabled={page === 1} onClick={() => setPage(page - 1)}>Previous</Button><span>Page {page} of {data.total_pages}</span>
      <Button disabled={page >= data.total_pages} onClick={() => setPage(page + 1)}>Next</Button>
    </div></div></>}
    {selected && <div className="job-details"><div className="section-heading"><h2>Job details</h2><button className="text-button" onClick={() => setSelected("")}>Close</button></div>
      {details.error && <Status error={details.error} />}
      {details.data && <><p>{Object.entries(details.data.partition_summary).map(([key, value]) => `${key.replaceAll("_", " ")}: ${value}`).join(" · ")}</p>
        {details.data.sync_job.started_at && <p>Started {new Date(details.data.sync_job.started_at).toLocaleString()}
          {details.data.sync_job.completed_at && ` · Finished ${new Date(details.data.sync_job.completed_at).toLocaleString()}`}</p>}
        {details.data.sync_job.error_message && <Status error={details.data.sync_job.error_message} />}</>}
    </div>}
  </Card>;
}

function Settings({ project, saved }: { project?: Project; saved: (id: string) => void }) {
  const [property, setProperty] = useState(project?.gsc_property_id ?? "");
  const [discovered, setDiscovered] = useState<{ property_uri: string }[]>([]);
  const [message, setMessage] = useState("");
  const [failure, setFailure] = useState("");
  const [busy, setBusy] = useState(false);
  const endpoint = project ? `/projects/${project.id}` : "/projects";
  const [backfillStart, setBackfillStart] = useState("");
  const [backfillEnd, setBackfillEnd] = useState("");
  const status = useData<{ latest_data_date: string | null; total_records: number; historical_progress: { complete: number; total: number } | null }>(project ? endpoint + "/gsc/sync/status" : undefined, 5000);

  async function action(callback: () => Promise<void>) {
    setBusy(true); setFailure(""); setMessage("");
    try { await callback(); } catch (error) { setFailure(errorText(error)); } finally { setBusy(false); }
  }

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = Object.fromEntries(new FormData(event.currentTarget));
    void action(async () => {
      const record = await request<Project>(endpoint, {
        method: project ? "PUT" : "POST",
        body: JSON.stringify({ ...fields, gsc_property_id: property, gsc_property_type: property.startsWith("sc-domain:") ? "domain" : "url-prefix" }),
      });
      setMessage("Project saved."); saved(record.id);
    });
  }

  return <div className="settings-grid">
    <Card className="form-card"><h2>{project ? "Project details" : "New project"}</h2>
      <form className="field-grid" onSubmit={save}>
        <label>Project name<input name="name" required maxLength={255} defaultValue={project?.name} /></label>
        <label>Primary domain<input name="primary_domain" required placeholder="example.com" defaultValue={project?.primary_domain} /></label>
        <label className="wide">Search Console property<input required placeholder="sc-domain:example.com" readOnly={Boolean(project)} list="properties" value={property} onChange={e => setProperty(e.target.value)} />
          <datalist id="properties">{discovered.map(item => <option key={item.property_uri} value={item.property_uri} />)}</datalist>
        </label>
        <label>Platform<input name="platform" defaultValue={project?.platform ?? "other"} /></label>
        <label>Time zone<input name="timezone" defaultValue={project?.timezone ?? Intl.DateTimeFormat().resolvedOptions().timeZone ?? "Etc/UTC"} /></label>
        <label>Status<select name="status" defaultValue={project?.status ?? "active"}><option value="active">Active</option><option value="paused">Paused</option><option value="archived">Archived</option></select></label>
        <div className="wide actions"><Button disabled={busy}>Save project</Button>
          {!project && <Button disabled={busy} type="button" onClick={() => void action(async () => {
            const items = await request<typeof discovered>("/gsc/properties");
            setDiscovered(items); setMessage(items.length ? "Choose a property from the Search Console field." : "No accessible properties found.");
          })}>Discover properties</Button>}
        </div>
      </form>
    </Card>
    {project && <Card className="form-card"><h2>Search Console synchronization</h2>
      {status.data && <p>Latest observed date {status.data.latest_data_date ?? "unavailable"} · {number.format(status.data.total_records)} stored records</p>}
      {status.data?.historical_progress && <p>Historical progress {status.data.historical_progress.complete} / {status.data.historical_progress.total} partitions</p>}
      <div className="actions"><Button disabled={busy} onClick={() => void action(async () => {
        const connection = await request<{ ok: boolean; message: string }>(endpoint + "/gsc/test-connection", { method: "POST" });
        if (!connection.ok) throw new Error(connection.message);
        setMessage(connection.message);
      })}>Test connection</Button>
      <Button disabled={busy} onClick={() => void action(async () => {
        await request(endpoint + "/gsc/sync/incremental", { method: "POST" });
        setMessage("Incremental sync queued. Follow progress in Sync jobs."); status.refresh();
      })}>Sync now</Button></div>
      <form className="field-grid" onSubmit={e => { e.preventDefault(); void action(async () => {
        await request(endpoint + "/gsc/sync/historical", { method: "POST", body: JSON.stringify({ start_date: backfillStart || null, end_date: backfillEnd || null }) });
        setMessage("Historical import queued. Follow progress in Sync jobs."); status.refresh();
      }); }}>
        <label>History start date<input type="date" value={backfillStart} onChange={e => setBackfillStart(e.target.value)} /></label>
        <label>History end date<input type="date" value={backfillEnd} onChange={e => setBackfillEnd(e.target.value)} /></label>
        <div className="wide"><Button disabled={busy}>Import history</Button></div>
      </form>
      <p>Leave both dates empty to import the configured historical window.</p>
    </Card>}
    {(failure || message) && <Status error={failure}>{message}</Status>}
  </div>;
}

function App() {
  const projects = useData<List<Project>>("/projects?page_size=100");
  const [selected, setSelected] = useState(() => localStorage.getItem("project") || "");
  const project = projects.data?.items.find(item => item.id === selected);
  const [sourceRecord,setSourceRecord] = useState("");
  const [viewTab,setViewTab]=useState<Tab>("Overview");
  const [investigationTarget, setInvestigationTarget] = useState("");
  const [auditInitialRun,setAuditInitialRun]=useState("");
  const [indexingSection,setIndexingSection]=useState<"Inventory"|"Internal links">("Inventory");
  const [tab, setTab] = useState<Tab>("Overview");
  const [keyword, setKeyword] = useState("");
  const [topicTarget,setTopicTarget] = useState("");
  const [opportunityTarget,setOpportunityTarget] = useState<{target:string;scope:"keyword"|"page"}|undefined>();
  const [trendTarget,setTrendTarget] = useState<{level:string;target:string}|undefined>();
  const [cannibalizationTarget,setCannibalizationTarget] = useState("");
  const [advanced, setAdvanced] = useState(false);
  const [theme, setTheme] = useState(() => localStorage.getItem("theme") || "light");
  const [preset, setPreset] = useState("28");
  const [end, setEnd] = useState(() => shiftDate(pacificToday(), -3));
  const [start, setStart] = useState(() => shiftDate(end, -27));
  const [comparison, setComparison] = useState("previous");
  const [compareStart, setCompareStart] = useState("");
  const [compareEnd, setCompareEnd] = useState("");
  const [granularity, setGranularity] = useState("day");
  const [creating, setCreating] = useState(false);
  const root = project && `/projects/${project.id}`;
  const features = useData<{ brand_terms: string[]; group_suggestions: string[] }>(root && root + "/intelligence/config");
  const enabled = Boolean(features.data);
  const topicFeature = useData<Record<string,unknown>>(root && root + "/topics/config");
  const cannibalizationFeature = useData<Record<string,unknown>>(root && root + "/cannibalization/config");
  const auditFeature = useData<Record<string,unknown>>(root && root + "/audit/config");
  const trendFeature = useData<Record<string,unknown>>(root && root + "/trends/config");
  const opportunities = useData<Record<string,unknown>>(root && root + "/opportunities/config");
  const sync = useData<{ latest_data_date: string | null }>(root && root + "/gsc/sync/status");
  const dateEnd = preset === "custom" ? end : sync.data?.latest_data_date || end;
  const dateStart = preset === "custom" ? start : shiftDate(dateEnd, 1 - Number(preset));
  const dateParams = new URLSearchParams({ start: dateStart, end: dateEnd });
  const dashboardParams = new URLSearchParams(dateParams);
  dashboardParams.set("granularity", granularity);
  if (comparison === "previous" && dateStart && dateEnd) Object.entries(previousPeriod(dateStart, dateEnd)).forEach(([key, value]) => dashboardParams.set(key, value));
  if (comparison === "custom" && compareStart && compareEnd) {
    dashboardParams.set("compare_start", compareStart); dashboardParams.set("compare_end", compareEnd);
  }
  if (comparison === "year") {
    for (const [key, date] of [["compare_start", dateStart], ["compare_end", dateEnd]]) {
      const year = Number(date.slice(0, 4)) - 1;
      dashboardParams.set(key, `${year}${date.slice(4) === "-02-29" ? "-02-28" : date.slice(4)}`);
    }
  }
  useEffect(() => { document.documentElement.dataset.theme = theme; localStorage.setItem("theme", theme); }, [theme]);
  function openInvestigation(module:string,value:string,run="") {
    setInvestigationTarget(value); setKeyword("");setAuditInitialRun(run);setIndexingSection(module==="Internal links"?"Internal links":"Inventory");
    if(module==="Trends") {setTrendTarget({level:value.startsWith("http")?"page":"keyword",target:value});setTab("Trends");return;}
    if(module==="Cannibalization") {setCannibalizationTarget(value);setTab("Cannibalization");return;}
    if(module==="Opportunities") {setOpportunityTarget({target:value,scope:"page"});setTab("Opportunities");return;}
    if(module==="Internal links") {setTab("Indexing");return;}
    if(tabs.includes(module as Tab))setTab(module as Tab);
  }
  function selectProject(id: string) { setCreating(false); setKeyword(""); setInvestigationTarget(""); setAdvanced(false); if (!id) setTab("Overview"); setSelected(id); localStorage.setItem("project", id); }

  return <div className="layout">
    <aside className="sidebar"><div className="brand"><span className="brand-mark" aria-hidden="true">P</span><div>Promere<small>SEO Intelligence</small></div></div>
      <label className="project-picker">Project<select aria-label="Project" value={project?.id ?? ""} onChange={e => selectProject(e.target.value)}>
        <option value="">Portfolio</option>{projects.data?.items.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select></label>
      <nav aria-label="Main navigation">{Object.entries(navigation).map(([category,items])=>{const visible=items.filter(item => (project || !["Keywords", "Pages"].includes(item)) && (enabled || !["Keyword Groups", "Watchlists"].includes(item)) && (item !== "Opportunities" || Boolean(opportunities.data)) && (item !== "Trends" || Boolean(trendFeature.data)) && (!["Site Audit", "Indexing", "Content Intelligence", "Change History", "Optimization Actions", "SEO Investigations"].includes(item) || Boolean(auditFeature.data)) && (item !== "Cannibalization" || Boolean(cannibalizationFeature.data)) && (item !== "Keyword Clusters" || Boolean(topicFeature.data))); return visible.length ? <section key={category} aria-label={category}><small className="nav-category">{category}</small>{visible.map(item =>
        <button key={item} aria-current={tab === item ? "page" : undefined} onClick={() => { if(item==="Operations")setViewTab(tab);setSourceRecord("");setTab(item); setKeyword(""); setInvestigationTarget("");setAuditInitialRun("");setIndexingSection("Inventory"); setTopicTarget(""); setOpportunityTarget(undefined); setTrendTarget(undefined); setCannibalizationTarget(""); setCreating(false); if (["Opportunities","Cannibalization","Keyword Clusters"].includes(item) && preset === "365") setPreset("183"); }}>{item}</button>)}</section>:null;})}</nav>
      <button className="theme" onClick={() => setTheme(theme === "light" ? "dark" : "light")}>{theme === "light" ? "Dark theme" : "Light theme"}</button>
    </aside>
    <main>{import.meta.env.VITE_DEMO_MODE === "1" && <p className="message" role="status">Demonstration mode · synthetic data only</p>}<header className="page-heading"><div><p>{project?.primary_domain ?? "All websites"}</p><h1>{keyword || (tab === "Overview" && !project ? "Portfolio overview" : tab)}</h1></div>
      <Suspense fallback={null}><GlobalSearch project={project?.id} open={result=>{
        if(result.project && result.project!==project?.id)selectProject(result.project);
        setSourceRecord(result.id||"");
        if(result.module==="Keywords"){setTab("Keywords");setKeyword(result.target);}
        else if(result.module==="Keyword Clusters"){setTopicTarget(result.id||"");setTab("Keyword Clusters");}
        else if(result.module==="Keyword Groups"){setAdvanced(true);setTab("Keyword Groups");}
        else openInvestigation(result.module,result.target,result.module==="Site Audit"?result.id||"":"");
      }} /></Suspense>
      {tab === "Settings" && <Button onClick={() => setCreating(true)}>Add project</Button>}</header>
      {projects.error && <Status error={projects.error} />}
      {root && ["Overview", "Keywords", "Pages", "Keyword Groups", "Watchlists", "Opportunities", "Trends", "Cannibalization", "Keyword Clusters"].includes(tab) && <Card className="date-bar">
        <label>Period<select value={preset} onChange={e => setPreset(e.target.value)}>{[["7","Last 7 days"],["28","Last 28 days"],["90","Last 90 days"],["183","Last 6 months"],["365","Last 12 months"],["custom","Custom range"]].map(([v,t]) => (v !== "365" || tab !== "Opportunities") && <option key={v} value={v}>{t}</option>)}</select></label>
        {preset === "custom" ? <><label>From<input type="date" value={start} onChange={e => setStart(e.target.value)} /></label><label>To<input type="date" value={end} onChange={e => setEnd(e.target.value)} /></label></> : <p>{dateStart} to {dateEnd}</p>}
        {(tab === "Overview" || Boolean(keyword) || (enabled && ["Keyword Groups", "Watchlists"].includes(tab))) && <><label>Compare<select value={comparison} onChange={e => setComparison(e.target.value)}><option value="previous">Previous period</option><option value="year">Prior year</option><option value="custom">Custom</option><option value="none">No comparison</option></select></label>
          {comparison === "custom" && <><label>Compare from<input type="date" value={compareStart} onChange={e => setCompareStart(e.target.value)} /></label><label>Compare to<input type="date" value={compareEnd} onChange={e => setCompareEnd(e.target.value)} /></label></>}
          <label>Interval<select value={granularity} onChange={e => setGranularity(e.target.value)}><option value="day">Daily</option><option value="week">Weekly</option><option value="month">Monthly</option></select></label>
        </>}
      </Card>}
      {tab === "Overview" && !keyword && Boolean(projects.data?.items.length) && <Suspense fallback={<Status>Loading command center...</Status>}>
        <CommandCenter key={root||"portfolio"} project={project?.id} open={openInvestigation} select={selectProject}
          record={value=>openInvestigation("Optimization Actions",value)} />
      </Suspense>}
      {tab === "Operations" && <Suspense fallback={<Status>Loading local operations...</Status>}>
        <Operations key={root||"portfolio"} project={project?.id} capture={()=>({tab:viewTab,preset,start,end,comparison,compareStart,compareEnd,granularity,derived:preset!=="custom",advanced})}
          load={view=>{
            selectProject(view.project_id||"");const cfg=view.config;
            if(typeof cfg.tab==="string"&&tabs.includes(cfg.tab as Tab))setTab(cfg.tab as Tab);
            if(typeof cfg.preset==="string")setPreset(cfg.preset);
            if(typeof cfg.start==="string")setStart(cfg.start);
            if(typeof cfg.end==="string")setEnd(cfg.end);
            if(typeof cfg.comparison==="string")setComparison(cfg.comparison);
            if(typeof cfg.compareStart==="string")setCompareStart(cfg.compareStart);
            if(typeof cfg.compareEnd==="string")setCompareEnd(cfg.compareEnd);
            if(typeof cfg.granularity==="string")setGranularity(cfg.granularity);
            if(typeof cfg.advanced==="boolean")setAdvanced(cfg.advanced);
          }} />
      </Suspense>}
      {tab === "Reports" && <Suspense fallback={<Status>Loading reports...</Status>}>
        <Reports key={(root||"portfolio")+sourceRecord} initialJob={sourceRecord} project={project?.id} projects={projects.data?.items||[]} />
      </Suspense>}
      {tab === "Overview" && !root && (projects.data?.items.length ? <div className="portfolio">
        {projects.data.items.map(item => <PortfolioProject key={item.id} project={item} select={() => selectProject(item.id)} />)}
      </div> : <Card className="empty"><h2>{projects.data ? "Add a website to get started" : "Loading websites…"}</h2>
        {projects.data && <><p>Connect a Search Console property to import search performance.</p><Button onClick={() => setTab("Settings")}>Add project</Button></>}
      </Card>)}
      {root && ["Overview", "Keywords", "Pages", "Keyword Groups", "Watchlists"].includes(tab) && (
        !dateStart || !dateEnd || dateStart > dateEnd ? <Status error="Choose a valid date range." /> :
          keyword && enabled ? <KeywordDetail key={root + keyword} path={root} query={keyword}
            range={dashboardParams.toString()} openKeyword={setKeyword} close={() => setKeyword("")} /> :
          tab === "Overview" ? <Overview path={root} range={dashboardParams.toString()} openSettings={() => setTab("Settings")} /> :
          enabled && (tab === "Watchlists" || tab === "Keyword Groups" || tab === "Keywords" && advanced) ?
            <Intelligence key={root + tab} path={root} range={dashboardParams.toString()}
              mode={tab === "Watchlists" ? "watchlist" : tab === "Keyword Groups" ? "groups" : "explorer"}
              suggestions={features.data?.group_suggestions ?? []} openKeyword={setKeyword} /> :
          (tab === "Keywords" || tab === "Pages") && <Explorer key={root + tab + dateParams}
            kind={tab === "Keywords" ? "keywords" : "pages"} path={root} range={dateParams.toString()}
            onKeyword={enabled && tab === "Keywords" ? setKeyword : undefined}
            onPage={trendFeature.data && tab === "Pages" ? value => {setTrendTarget({level:"page",target:value});setTab("Trends");} : undefined} />
      )}
      {tab === "Keyword Clusters" && root && topicFeature.data && <Suspense fallback={<Status>Loading topics...</Status>}>
        <Topics key={root+topicTarget} path={root} start={dateStart} end={dateEnd} initialTopic={topicTarget}
          openKeyword={value => { setTab("Keywords"); setKeyword(value); }}
          openCannibalization={value => { setCannibalizationTarget(value); setTab("Cannibalization"); }} />
      </Suspense>}
      {tab === "Cannibalization" && root && cannibalizationFeature.data && <Suspense fallback={<Status>Loading cannibalization...</Status>}>
        <Cannibalization key={root + cannibalizationTarget} path={root} start={dateStart} end={dateEnd} initial={cannibalizationTarget}
          openKeyword={value => { setTab("Keywords"); setKeyword(value); }} />
      </Suspense>}
      {tab === "SEO Investigations" && root && <Suspense fallback={<Status>Loading investigations...</Status>}>
        <Investigations key={root} path={root} open={openInvestigation} record={value=>openInvestigation("Optimization Actions",value)} />
      </Suspense>}
      {tab === "Optimization Actions" && root && <Suspense fallback={<Status>Loading optimization actions...</Status>}>
        <Optimization key={root+investigationTarget+sourceRecord} path={root} initial={investigationTarget} initialAction={sourceRecord} openContent={value=>openInvestigation("Content Intelligence",value)} />
      </Suspense>}
      {tab === "Change History" && root && <Suspense fallback={<Status>Loading change history...</Status>}>
        <ChangeHistory key={root+investigationTarget} path={root} initial={investigationTarget} openContent={value=>openInvestigation("Content Intelligence",value)} />
      </Suspense>}
      {tab === "Content Intelligence" && root && <Suspense fallback={<Status>Loading content intelligence...</Status>}>
        <ContentIntelligence key={root+investigationTarget+sourceRecord} path={root} initial={investigationTarget} initialBrief={sourceRecord} openIndexing={value=>openInvestigation("Indexing",value)} openAudit={(value,run)=>openInvestigation("Site Audit",value,run)} openTrends={value=>{setTrendTarget({level:"page",target:value});setTab("Trends");}} />
      </Suspense>}
      {tab === "Indexing" && root && <Suspense fallback={<Status>Loading indexing...</Status>}>
        <Indexing key={root+investigationTarget+indexingSection} path={root} initial={investigationTarget} initialSection={indexingSection} openTrends={trendFeature.data ? value => {setTrendTarget({level:"page",target:value});setTab("Trends");} : undefined} />
      </Suspense>}
      {tab === "Site Audit" && root && auditFeature.data && <Suspense fallback={<Status>Loading site audit...</Status>}>
        <SiteAudit key={root+investigationTarget+auditInitialRun} path={root} initial={investigationTarget} initialRun={auditInitialRun} openTrends={trendFeature.data ? value => { setTrendTarget({level:"page",target:value}); setTab("Trends"); } : undefined} />
      </Suspense>}
      {tab === "Trends" && root && trendFeature.data && <Suspense fallback={<Status>Loading trends...</Status>}>
        <Trends key={root + (trendTarget?.target || "")} path={root} start={dateStart} end={dateEnd} initial={trendTarget}
          openKeyword={value => { setTab("Keywords"); setKeyword(value); }} />
      </Suspense>}
      {tab === "Opportunities" && root && opportunities.data && (
        !dateStart || !dateEnd || dateStart > dateEnd ? <Status error="Choose a valid date range." /> :
          <Suspense fallback={<Status>Loading opportunities…</Status>}>
            <Opportunities key={root+(opportunityTarget?.target||"")} initial={opportunityTarget} path={root} range={dateParams.toString()}
              openKeyword={value => { setTab("Keywords"); setKeyword(value); }} />
          </Suspense>
      )}
      {root && topicFeature.data && (keyword || tab==="Trends" && trendTarget?.level==="page") &&
        <Suspense fallback={<Status>Loading related records...</Status>}><EntityInsights path={root}
          level={keyword?"keyword":"page"} target={keyword||trendTarget?.target||""} start={dateStart} end={dateEnd}
          openKeyword={value=>{setTab("Keywords");setKeyword(value);}}
          openPage={value=>{setKeyword("");setTrendTarget({level:"page",target:value});setTab("Trends");}}
          openTopic={id=>{setKeyword("");setTopicTarget(id);setTab("Keyword Clusters");if(preset==="365")setPreset("183");}}
          openCannibalization={value=>{setKeyword("");setCannibalizationTarget(value);setTab("Cannibalization");if(preset==="365")setPreset("183");}}
          openInvestigation={openInvestigation} openOpportunity={(target,scope)=>{setKeyword("");setOpportunityTarget({target,scope});setTab("Opportunities");if(preset==="365")setPreset("183");}}/></Suspense>}
      {keyword && trendFeature.data && <Button onClick={() => { setTrendTarget({level:"keyword",target:keyword}); setTab("Trends"); setKeyword(""); }}>Keyword trends</Button>}
      {tab === "Keywords" && enabled && !keyword && <p className="message"><Button onClick={() => setAdvanced(!advanced)}>{advanced ? "Standard keyword report" : "Advanced keyword filters"}</Button></p>}
      {tab === "Settings" && root && features.data && !creating && <BrandSettings key={root} path={root} terms={features.data.brand_terms} suggestions={features.data.group_suggestions} saved={features.refresh} />}
      {tab === "Sync jobs" && <SyncJobs key={selected} project={project} />}
      {tab === "Settings" && <Settings key={creating ? "new" : project?.id ?? "new"} project={creating ? undefined : project} saved={id => { selectProject(id); projects.refresh(); }} />}
    </main>
  </div>;
}

createRoot(document.getElementById("root")!).render(<App />);
