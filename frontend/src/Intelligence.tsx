import { lazy, Suspense, useState, type FormEvent } from "react";
import { request } from "./api";
import { errorText, Status, useData } from "./data";
import { Button, Card } from "./components/ui/primitives";

const Chart = lazy(() => import("./Chart"));
type Metric = "clicks" | "impressions" | "ctr" | "position";
type Metrics = Record<Metric, number | null>;
type Point = Metrics & { date: string };
type Coverage = { days: number; requested: number; complete: boolean; first: string | null; last: string | null; exposure_limited_days: number };
type Profile = { query: string; tracked: boolean; importance: number; tags: string[]; notes: string; brand: string | null; language: string | null };
type Rule = { field: string; mode: string; value: string; exclude: boolean };
type Group = { name: string; rules: Rule[]; members: string[] };
type ResultRow = Metrics & { query: string; tracked: boolean; brand: string; language: string; groups: string[]; ever_observed: boolean };
type Report = { items: ResultRow[]; total: number; coverage: Coverage; trend: Point[]; metrics: Metrics; distribution: Record<string, number>; observed_keywords: number; comparison: Detail["comparison"] };
type Detail = {
  query: string; profile: Profile | null; brand: string; language: string; first_observed: string | null; last_observed: string | null;
  coverage: Coverage; page_coverage: Coverage; metrics: Metrics; trend: Point[];
  comparison: { metrics: Metrics | null; coverage: Coverage; trend: Point[] } | null;
  pages: (Metrics & { page: string; share: number | null; history: Point[] })[];
  dominant_pages: { date: string; page: string }[]; related: string[]; groups: string[];
};
const labels: Record<Metric, string> = { clicks: "Clicks", impressions: "Impressions", ctr: "CTR", position: "Average observed position" };
const metricKeys = Object.keys(labels) as Metric[];
const format = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 });
const print = (value: number | null, metric: Metric) => value == null ? "—" : metric === "ctr" ? format.format(value * 100) + "%" : format.format(value);
const endpoint = (path: string) => path + "/intelligence";
const plainProfile = (query: string): Profile => ({ query, tracked: false, importance: 3, tags: [], notes: "", brand: null, language: null });

function CoverageInfo({ value }: { value: Coverage }) {
  return <p className="message">
    {value.complete ? "All requested dates synced." : `Partial coverage: ${value.days} of ${value.requested} dates synced.`}
    {value.first && ` Available window ${value.first} to ${value.last}.`}
    {value.exposure_limited_days > 0 && ` Google truncated ${value.exposure_limited_days} daily results.`}
    {" "}Search Console may withhold queries. Missing observations are shown as gaps.
  </p>;
}

function Trends({ title, rows, comparison = [] }: { title: string; rows: Point[]; comparison?: Point[] }) {
  const [metric, setMetric] = useState<Metric>("position");
  const dates = rows.map(row => row.date);
  const axisDates = dates.length >= comparison.length ? dates :
    dates.concat(comparison.slice(dates.length).map(row => row.date));
  return <Card className="chart-card">
    <div className="section-heading"><h2>{title}</h2><select aria-label={title + " metric"} value={metric} onChange={e => setMetric(e.target.value as Metric)}>
      {metricKeys.map(key => <option key={key} value={key}>{labels[key]}</option>)}
    </select></div>
    <Suspense fallback={<Status>Loading chart…</Status>}><Chart label={title + " — " + labels[metric]} option={{
      color: ["#287b66", "#576eba"], grid: { top: 40, left: 60, right: 25, bottom: 60 },
      xAxis: { type: "category", data: axisDates },
      yAxis: { type: "value", inverse: metric === "position", scale: true },
      tooltip: { trigger: "axis", renderMode: "richText", valueFormatter: (value: number | null) => print(value, metric) },
      legend: comparison.length ? { show: true } : undefined,
      dataZoom: [{ type: "inside" }, { type: "slider", height: 16, bottom: 10 }],
      series: [
        { name: "Selected period", type: "line", connectNulls: false, data: rows.map(row => row[metric]) },
        ...(comparison.length ? [{ name: `Comparison from ${comparison[0].date}`, type: "line", connectNulls: false,
          data: comparison.map(row => row[metric]) }] : []),
      ],
    }} /></Suspense>
  </Card>;
}

function MetricCards({ values, comparison }: { values: Metrics; comparison?: Metrics | null }) {
  return <div className="metric-grid">{metricKeys.map(key => <Card key={key} className="metric"><span>{labels[key]}</span>
    <strong>{print(values[key], key)}</strong>{comparison && <small>Comparison {print(comparison[key], key)}</small>}</Card>)}</div>;
}

function ProfileForm({ path, query, profile, saved }: { path: string; query: string; profile: Profile | null; saved: () => void }) {
  const initial = profile ?? plainProfile(query);
  const [error, setError] = useState("");
  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const value: Profile = {
      query, tracked: data.has("tracked"), importance: Number(data.get("importance")),
      notes: String(data.get("notes")), tags: String(data.get("tags")).split(",").map(t => t.trim()).filter(Boolean),
      brand: String(data.get("brand")) || null, language: String(data.get("language")) || null,
    };
    try { await request(endpoint(path) + "/profile", { method: "PUT", body: JSON.stringify(value) }); setError(""); saved(); }
    catch (e) { setError(errorText(e)); }
  }
  return <Card className="form-card"><h2>Keyword settings</h2><form className="field-grid" onSubmit={save}>
    <label className="wide inline-check"><input type="checkbox" name="tracked" defaultChecked={initial.tracked} /> Include in watchlist</label>
    <label>Business importance<input name="importance" type="number" min="1" max="5" defaultValue={initial.importance} required /></label>
    <label>Tags, separated by commas<input name="tags" defaultValue={initial.tags.join(", ")} /></label>
    <label>Brand override<select name="brand" defaultValue={initial.brand ?? ""}><option value="">Automatic</option><option value="branded">Branded</option><option value="non-branded">Non-branded</option><option value="unclassified">Unclassified</option></select></label>
    <label>Language override<select name="language" defaultValue={initial.language ?? ""}><option value="">Automatic</option><option value="tr">Turkish</option><option value="en">English</option><option value="unknown">Unknown</option></select></label>
    <label className="wide">Notes<textarea name="notes" maxLength={5000} defaultValue={initial.notes} /></label>
    <div className="wide"><Button>Save keyword</Button></div>
  </form>{error && <Status error={error} />}</Card>;
}

export function KeywordDetail({ path, query, range, openKeyword, close }: { path: string; query: string; range: string; openKeyword: (query: string) => void; close: () => void }) {
  const params = new URLSearchParams(range);
  params.set("query", query);
  const { data, error, refresh } = useData<Detail>(endpoint(path) + "/keyword?" + params);
  const [landing, setLanding] = useState("");
  const groupList = useData<Group[]>(endpoint(path) + "/groups");
  const [groupEdit, setGroupEdit] = useState("");
  const [groupError, setGroupError] = useState("");
  async function addGroup() {
    const group = groupList.data?.find(item => item.name === groupEdit);
    if (!group) return;
    try {
      await request(endpoint(path) + "/groups", { method: "PUT", body: JSON.stringify({
        ...group, members: [...new Set([...group.members, query])],
      }) });
      setGroupEdit(""); setGroupError(""); refresh(); groupList.refresh();
    } catch (error) { setGroupError(errorText(error)); }
  }
  const history = data?.pages.find(item => item.page === landing)?.history;
  return <div className="intelligence-stack">
    <div className="actions"><Button onClick={close}>Back to report</Button></div>
    {error || !data ? <Status error={error}>Loading keyword…</Status> : <>
      <p>{data.first_observed ? `Disclosed observations ${data.first_observed} to ${data.last_observed} · ${data.brand} · ${data.language}` : "No Search Console observations"}</p>
      <CoverageInfo value={data.coverage} />
      <MetricCards values={data.metrics} comparison={data.comparison?.metrics} />
      {data.comparison && !data.comparison.metrics && <Status>Comparison unavailable for these dates or observations.</Status>}
      <Trends title="Keyword performance" rows={data.trend} comparison={data.comparison?.trend} />
      <ProfileForm path={path} query={query} profile={data.profile} saved={refresh} />
      <Card className="form-card"><h2>Groups</h2>
        <p>{data.groups.length ? data.groups.join(", ") : "No group memberships."}</p>
        {Boolean(groupList.data?.length) && <div className="actions"><label>Group<select value={groupEdit} onChange={e => setGroupEdit(e.target.value)}><option value="">Choose a group</option>{groupList.data?.map(group => <option key={group.name}>{group.name}</option>)}</select></label><Button disabled={!groupEdit} onClick={() => void addGroup()}>Add membership</Button></div>}
        {groupError && <Status error={groupError} />}
      </Card>
      <Card className="table-card"><h2>Landing pages</h2><CoverageInfo value={data.page_coverage} />
        <div className="table-scroll"><table><thead><tr><th>Page</th>{metricKeys.map(key => <th key={key}>{labels[key]}</th>)}<th>Impression share</th></tr></thead>
          <tbody>{data.pages.map(item => <tr key={item.page}><td>{item.history.length ? <button className="text-button" onClick={() => setLanding(item.page)}>{item.page}</button> : item.page}</td>
            {metricKeys.map(key => <td key={key}>{print(item[key], key)}</td>)}<td>{print(item.share, "ctr")}</td></tr>)}</tbody></table></div>
        {history?.length ? <Trends title={landing} rows={history} /> : null}
        {Boolean(data.dominant_pages.length) && <><h3>Dominant landing page changes</h3><ul>{data.dominant_pages.map(item => <li key={item.date}>{item.date} · {item.page}</li>)}</ul></>}
      </Card>
      {Boolean(data.related.length) && <Card className="form-card"><h2>Related queries on shared landing pages</h2><div className="actions">
        {data.related.map(value => <Button key={value} onClick={() => openKeyword(value)}>{value}</Button>)}</div></Card>}
    </>}
  </div>;
}

export function BrandSettings({ path, terms, suggestions, saved }: { path: string; terms: string[]; suggestions: string[]; saved: () => void }) {
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  return <Card className="form-card"><h2>Keyword settings</h2><form className="field-grid" onSubmit={event => {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const terms = String(data.get("terms")).split("\n").map(value => value.trim()).filter(Boolean);
    void request(endpoint(path) + "/config", { method: "PUT", body: JSON.stringify({terms, group_suggestions: String(data.get("suggestions")).split("\n").map(value => value.trim()).filter(Boolean)}) }).then(() => {
      setError(""); setMessage("Keyword settings saved."); saved();
    }, value => setError(errorText(value)));
  }}>
    <label className="wide">One brand term or variation per line<textarea name="terms" defaultValue={terms.join("\n")} /></label>
    <label className="wide">One group suggestion per line<textarea name="suggestions" defaultValue={suggestions.join("\n")} /></label>
    <div className="wide"><Button>Save keyword settings</Button></div>
  </form>{(error || message) && <Status error={error}>{message}</Status>}</Card>;
}

function GroupEditor({ value, path, saved, isNew }: { value: Group; path: string; saved: (name: string) => void; isNew: boolean }) {
  const [rules, setRules] = useState(value.rules);
  const [error, setError] = useState("");
  const patch = (index: number, change: Partial<Rule>) => setRules(rules.map((rule, i) => i === index ? {...rule, ...change} : rule));
  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const group = {
      name: String(data.get("name")).trim(),
      members: String(data.get("members")).split("\n").map(query => query.trim()).filter(Boolean),
      rules: rules.map(rule => ({...rule, value: rule.value.trim()})),
    };
    try { await request(endpoint(path) + "/groups", {method:"PUT", body: JSON.stringify(group)}); setError(""); saved(group.name); }
    catch (error) { setError(errorText(error)); }
  }
  async function remove() {
    try { await request(endpoint(path) + "/groups?" + new URLSearchParams({name:value.name}), {method:"DELETE"}); saved(""); }
    catch (error) { setError(errorText(error)); }
  }
  return <Card className="form-card"><h2>{isNew ? "New group" : "Edit group"}</h2>
    <form className="field-grid" onSubmit={save}>
      <label className="wide">Name<input name="name" defaultValue={value.name} readOnly={!isNew} maxLength={100} required /></label>
      <label className="wide">Manual members, one query per line<textarea name="members" defaultValue={value.members.join("\n")} /></label>
      <div className="wide group-rules">
        {rules.map((rule, index) => <div className="rule-row" key={index}>
          <label>Field<select value={rule.field} onChange={e => patch(index, {field:e.target.value})}><option value="query">Query</option><option value="brand">Brand</option><option value="language">Language</option></select></label>
          <label>Match<select value={rule.mode} onChange={e => patch(index,{mode:e.target.value})}><option value="contains">{rule.field === "query" ? "Contains" : "Equals"}</option><option value="regex">Regex</option></select></label>
          <label>Value<input value={rule.value} required maxLength={100} onChange={e => patch(index,{value:e.target.value})} /></label>
          <label>Action<select value={rule.exclude ? "exclude":"include"} onChange={e=> patch(index,{exclude:e.target.value === "exclude"})}><option value="include">Include</option><option value="exclude">Exclude</option></select></label>
          <Button type="button" onClick={() => setRules(rules.filter((_,i)=>i!==index))}>Remove</Button>
        </div>)}
        <Button type="button" onClick={() => setRules([...rules,{field:"query",mode:"contains",value:"",exclude:false}])}>Add matching rule</Button>
      </div>
      <div className="actions wide"><Button>Save group</Button>{!isNew && <Button type="button" onClick={() => void remove()}>Delete group</Button>}</div>
    </form>
    {error && <Status error={error} />}
  </Card>;
}

export function Intelligence({ path, range, mode, suggestions, openKeyword }: {
  path: string; range: string; mode: "watchlist" | "groups" | "explorer"; suggestions: string[]; openKeyword: (query: string) => void;
}) {
  const [group, setGroup] = useState("");
  const [editor, setEditor] = useState<Group | null>(null);
  const [page, setPage] = useState(1);
  const [filter, setFilter] = useState<Record<string,string>>({});
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [columns, setColumns] = useState(metricKeys);
  const list = useData<Group[]>(mode === "groups" ? endpoint(path) + "/groups" : undefined);
  const params = new URLSearchParams(range);
  if (mode === "watchlist") params.set("tracked","true");
  if (group) params.set("group",group);
  Object.entries(filter).forEach(([key,value]) => { if (value) params.set(key,value); });
  const reportPath = endpoint(path) + "/report?" + params;
  const report = useData<Report>(mode !== "groups" || group ? reportPath + "&page=" + page : undefined);

  async function addKeyword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const value = String(new FormData(event.currentTarget).get("query")).trim();
    if (value) openKeyword(value);
  }

  async function importCSV(file?: File) {
    if (!file) return;
    try {
      if (file.size > 250000) throw new Error("CSV must be smaller than 250 KB.");
      const result = await request<{ imported: number }>(endpoint(path) + "/watchlist/import", {method:"POST", body:JSON.stringify({csv:await file.text()})});
      setMessage(`Imported ${result.imported} watchlist keywords.`); setError(""); report.refresh();
    } catch (error) { setError(errorText(error)); }
  }

  async function download() {
    try {
      const blob = await fetch("/api/v1" + endpoint(path) + "/report/export?" + params).then(response => {
        if (!response.ok) throw new Error("The filtered keyword export failed.");
        return response.blob();
      });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url; link.download = "keyword-intelligence.csv"; link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (error) { setError(errorText(error)); }
  }

  const selected = list.data?.find(item => item.name === group);
  return <div className="intelligence-stack">
    {mode === "watchlist" && <Card className="form-card"><div className="section-heading">
      <form onSubmit={addKeyword}><input name="query" aria-label="Keyword to track" placeholder="Keyword to track" required maxLength={500} /><Button>Open keyword settings</Button></form>
      <label>Import CSV<input type="file" accept=".csv,text/csv" onChange={e => {const file=e.target.files?.[0]; e.target.value=""; void importCSV(file);}} /></label>
    </div><p>CSV columns can include query, importance, notes and tags. Separate multiple tags with semicolons.</p></Card>}
    {mode === "groups" && <Card className="form-card"><div className="section-heading">
      <label>Keyword group<select value={group} onChange={e => {setGroup(e.target.value);setEditor(null);setPage(1);}}>
        <option value="">Choose a group</option>{list.data?.map(item => <option key={item.name}>{item.name}</option>)}</select></label>
      <div className="actions"><Button onClick={() => setEditor({name:"",members:[],rules:[]})}>New group</Button>
        {selected && <Button onClick={() => setEditor(selected)}>Edit group</Button>}</div></div>
      {list.error && <Status error={list.error} />}
      <p>Groups can overlap. Use the project overview for property totals.</p>
      {suggestions.length > 0 && <details><summary>Suggested groups</summary><div className="actions">
        {suggestions.filter(name => !list.data?.some(group => group.name === name)).map(name => <Button key={name} onClick={() => {
          setEditor({name,members:[],rules:[{field:"query",mode:"contains",value:name,exclude:false}]});
        }}>{name}</Button>)}</div></details>}
    </Card>}
    {editor && <GroupEditor key={JSON.stringify(editor)} value={editor} path={path} isNew={!list.data?.some(item => item.name === editor.name)} saved={name => {
      setGroup(name); setEditor(null); setPage(1); list.refresh(); report.refresh();
    }} />}
    {(mode !== "groups" || group) && <>
      <Card className="form-card"><form className="field-grid" onSubmit={event => {
        event.preventDefault();
        setFilter(Object.fromEntries([...new FormData(event.currentTarget)].map(([key,value]) => [key,String(value)])));
        setPage(1);
      }}>
        <label>Query contains<input name="q" type="search" /></label><label>Tag<input name="tag" /></label>
        <label>Brand<select name="brand"><option value="">Any</option><option value="branded">Branded</option><option value="non-branded">Non-branded</option><option value="unclassified">Unclassified</option></select></label>
        <label>Language<select name="language"><option value="">Any</option><option value="tr">Turkish</option><option value="en">English</option><option value="unknown">Unknown</option></select></label>
        <label>Minimum impressions<input name="min_impressions" type="number" min="0" /></label><label>Maximum average position<input name="max_position" type="number" min="0.01" step="any" /></label>
        <label>Sort<select name="sort">{metricKeys.map(key => <option key={key} value={key}>{labels[key]}</option>)}<option value="query">Keyword</option></select></label>
        <div className="actions"><Button>Apply filters</Button><Button type="button" onClick={() => void download()}>Export filtered CSV</Button></div>
      </form><div className="actions">{metricKeys.map(key => <label className="inline-check" key={key}><input type="checkbox" checked={columns.includes(key)}
        onChange={e => setColumns(e.target.checked ? [...columns,key] : columns.filter(item => item !== key))} />{labels[key]}</label>)}</div></Card>
      {report.error || !report.data ? <Status error={report.error}>Loading keyword report…</Status> : <>
        <CoverageInfo value={report.data.coverage} />
        <MetricCards values={report.data.metrics} comparison={report.data.comparison?.metrics} />
        {report.data.comparison && !report.data.comparison.metrics && <Status>Comparison unavailable for these dates or observations.</Status>}
        <Trends title={mode === "groups" ? "Group performance" : "Keyword performance"} rows={report.data.trend} comparison={report.data.comparison?.trend} />
        {mode === "groups" && <Card className="chart-card"><h2>Observed keyword position distribution</h2>
          <p>{report.data.observed_keywords} observed keywords</p>
          <Suspense fallback={<Status>Loading chart…</Status>}><Chart label="Group position distribution" option={{
            xAxis:{type:"category",data:Object.keys(report.data.distribution)}, yAxis:{type:"value"},
            tooltip:{trigger:"axis",renderMode:"richText"},series:[{type:"bar",data:Object.values(report.data.distribution)}],
          }} /></Suspense></Card>}
        <Card className="table-card"><div className="table-scroll"><table><thead><tr><th>Keyword</th>{columns.map(key => <th key={key}>{labels[key]}</th>)}<th>Classification</th></tr></thead>
          <tbody>{report.data.items.map(item => <tr key={item.query}><td><button className="text-button" onClick={() => openKeyword(item.query)}>{item.query}</button>
            {item.impressions == null && <small className="no-observations">{item.ever_observed ? "No observations in this period" : "No Search Console observations"}</small>}</td>
            {columns.map(key => <td key={key}>{print(item[key], key)}</td>)}<td>{item.brand} · {item.language}</td></tr>)}</tbody></table></div>
          <div className="table-footer"><span>{format.format(report.data.total)} keywords</span><div>
            <Button disabled={page <= 1} onClick={() => setPage(page-1)}>Previous</Button>
            <span>Page {page} of {Math.max(1,Math.ceil(report.data.total/50))}</span>
            <Button disabled={page * 50 >= report.data.total} onClick={() => setPage(page+1)}>Next</Button></div></div>
        </Card>
      </>}
    </>}
    {(error || message) && <Status error={error}>{message}</Status>}
  </div>;
}
