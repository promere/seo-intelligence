import { useState } from "react";
import { apiBase, request } from "./api";
import { errorText, Status, useData } from "./data";
import { Plot } from "./Trends";
import { Workflow } from "./Opportunities";

type Counts = Record<string, number>;
type Item = { url: string; sources: string[]; comparison: string; technical?: { indexability: string; date: string; status?:number }; inspection?: { category: string; checked_at: string; stale: boolean; fields: Record<string, unknown> } };
type Report = { priorities?:{url:string;reason:string;comparison:string}[]; canonical_conflicts?:number; coverage_history?:[string,number][]; sitemap_status?:Counts; timeline?:[string,string,number][]; automatic?: boolean; known: number; inspected: number; coverage: number; stale: number; categories: Counts; matrix: Counts; queue: Counts; budget: { used: number; limit: number }; items: Item[]; total: number };
type LinkReport = { crawl?: string; coverage?: string; suggestions: {source:string;target:string;anchor:string;context:string[];reason:string;relevance:number;impressions:number;linking_pages:number;existing:string;indexability:string}[]; pages:{url:string;linking_pages:number;impressions:number;pagerank:number;reachable_depth?:number;position?:number;flags?:string[]}[] };
type Detail = {item:Item; history:{checked_at:string;category:string;response:unknown}[]; review?:{status:string;notes:string};review_current:boolean;sitemap_history?:unknown[];cannibalization?:unknown[];review_history?:unknown[];transitions?:unknown;investigation?:string[];inbound?:unknown;keywords?:unknown;actions?:unknown;preferred?:unknown;graph?:unknown;search?:unknown;findings?:unknown;crawl?:unknown};
const sections = ["Inventory", "Sitemaps", "Internal links"] as const;
const pretty = (value: unknown) => JSON.stringify(value, null, 2);

export default function Indexing({ path, initial="", initialSection="Inventory", openTrends }: { path: string; initial?:string; initialSection?:"Inventory"|"Internal links"; openTrends?: (url: string) => void }) {
  const root = path + "/indexing";
  const [section, setSection] = useState<typeof sections[number]>(initialSection);
  const [q, setQ] = useState("");
  const [source, setSource] = useState("");
  const [matrixStatus, setMatrixStatus] = useState("");
  const [canonicalOnly, setCanonicalOnly] = useState(false);
  const [linkFlag, setLinkFlag] = useState("");
  const [category, setCategory] = useState("");
  const [page, setPage] = useState(1);
  const [url, setUrl] = useState(initial);
  const [sitemapUrl, setSitemapUrl] = useState("");
  const [sitemapPage, setSitemapPage] = useState(1);
  const [manual, setManual] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const report = useData<Report>(section === "Inventory" ? root + "?" + new URLSearchParams({q, category, source, matrix_status:matrixStatus, canonical_only:String(canonicalOnly), page: String(page)}) : undefined, 15000);
  const links = useData<LinkReport>(section === "Internal links" ? root + "/links" : undefined);
  const sitemaps = useData<{url:string;latest:unknown;added:string[];removed:string[];lastmod_changes:unknown}[]>(section === "Sitemaps" ? root + "/sitemaps" : undefined, 10000);
  const entries = useData<{items:(Item & {lastmod?:string})[];total:number}>(section === "Sitemaps" && sitemapUrl ? root + "/sitemaps/entries?" + new URLSearchParams({sitemap_url:sitemapUrl,page:String(sitemapPage)}) : undefined);
  const jobs = useData<{url:string;status:string;attempts:number;error?:string;available:string}[]>(section === "Inventory" ? root + "/jobs" : undefined, 15000);
  const health = useData<Record<string,{status:string}>>(root + "/health", 20000);
  const detail = useData<Detail>(url ? root + "/url?" + new URLSearchParams({url}) : undefined);

  async function mutate(work: () => Promise<unknown>, done: string) {
    setBusy(true); setError(""); setMessage("");
    try { await work(); report.refresh(); detail.refresh(); jobs.refresh(); setMessage(done); }
    catch (err) { setError(errorText(err)); }
    finally { setBusy(false); }
  }
  function queue(urls: string[], action = "queue") {
    return mutate(() => request(root + "/" + action, {method:"POST",body:JSON.stringify({urls})}), action === "queue" ? "Inspection queue updated." : "Selected inspections cancelled.");
  }
  const distribution = report.data?.categories ?? {};
  return <section className="intelligence-stack">
    <h2>Indexing</h2>
    <p>Google URL Inspection reports Google's recorded indexing evidence. Technical crawl observations have separate timestamps.</p>
    {health.data && <details><summary>Worker and scheduler health</summary><pre>{pretty(health.data)}</pre></details>}
    <nav aria-label="Indexing navigation">{sections.map(item => <button key={item} aria-current={section === item ? "page" : undefined} onClick={() => setSection(item)}>{item}</button>)}</nav>
    {(error || report.error || detail.error || links.error || sitemaps.error) && <Status error={error || report.error || detail.error || links.error || sitemaps.error} />}
    {message && <Status>{message}</Status>}
    {section === "Inventory" && <>
      <form className="date-bar" onSubmit={event => { event.preventDefault(); void queue([manual]); }}>
        <label>Inspect URL <input type="url" required value={manual} onChange={event => setManual(event.target.value)} /></label>
        <button disabled={busy}>Queue URL</button>
        <a href={apiBase + root + "/export"}>Export inventory CSV</a>
      </form>
      {report.data && <>
        <label><input type="checkbox" checked={Boolean(report.data.automatic)} disabled={busy} onChange={event => {const enabled=event.target.checked; void mutate(()=>request(root + "/automatic?enabled=" + enabled,{method:"PUT"}),"Inspection schedule updated.");}} /> Automatically inspect eligible URLs</label>
        <p>{report.data.known} known · {report.data.inspected} inspected · {(report.data.coverage*100).toFixed(1)}% coverage · {report.data.stale} stale · {report.data.canonical_conflicts ?? 0} Google canonical conflicts</p>
        <p>{report.data.budget.used}/{report.data.budget.limit} inspections reserved today (Pacific time) · {Object.entries(report.data.queue).map(([key,value]) => key + " " + value).join(" · ") || "Queue empty"}</p>
        {Boolean(report.data.priorities?.length) && <details><summary>Technical investigation priorities</summary><ul>
          {report.data.priorities?.map(item=><li key={item.url}><button onClick={()=>setUrl(item.url)}>{item.url}</button> · {item.reason}</li>)}
        </ul></details>}
        {Boolean(jobs.data?.length) && <details><summary>Recent inspection queue jobs</summary><div className="table-scroll"><table>
          <thead><tr>{["URL","State","Attempts","Eligible after","Last error"].map(value=><th key={value}>{value}</th>)}</tr></thead>
          <tbody>{jobs.data?.map(item=><tr key={item.url}><td><button onClick={()=>setUrl(item.url)}>{item.url}</button></td><td>{item.status}</td><td>{item.attempts}</td><td>{item.available}</td><td>{item.error}</td></tr>)}</tbody>
        </table></div></details>}
        <div className="opportunity-charts">
          <Plot title="Google indexing status distribution" click={index => {setPage(1);setCategory(Object.keys(distribution)[index] ?? "");}} option={{tooltip:{},series:[{type:"pie",data:Object.entries(distribution).map(([name,value])=>({name,value}))}]}} />
          <Plot title="Technical indexability versus Google indexing" click={index=>{setMatrixStatus(Object.keys(report.data!.matrix)[index] || "");setPage(1);}} option={{tooltip:{},xAxis:{type:"value"},yAxis:{type:"category",data:Object.keys(report.data.matrix),axisLabel:{width:132,overflow:"truncate"}},grid:{left:150},series:[{type:"bar",data:Object.values(report.data.matrix)}]}} />
        </div>
        {Boolean(report.data.priorities?.length) && <details><summary>Technical investigation priorities</summary><ul>
          {report.data.priorities?.map(item=><li key={item.url}><button onClick={()=>setUrl(item.url)}>{item.url}</button> · {item.reason}</li>)}
        </ul></details>}
        {Boolean(jobs.data?.length) && <details><summary>Recent inspection queue jobs</summary><div className="table-scroll"><table>
          <thead><tr>{["URL","State","Attempts","Eligible after","Last error"].map(value=><th key={value}>{value}</th>)}</tr></thead>
          <tbody>{jobs.data?.map(item=><tr key={item.url}><td><button onClick={()=>setUrl(item.url)}>{item.url}</button></td><td>{item.status}</td><td>{item.attempts}</td><td>{item.available}</td><td>{item.error}</td></tr>)}</tbody>
        </table></div></details>}
        <div className="opportunity-charts">
          {Boolean(report.data.coverage_history?.length) && <Plot title="Inspected URL coverage over time" option={{tooltip:{trigger:"axis"},xAxis:{type:"category",data:report.data.coverage_history?.map(row=>row[0])},yAxis:{type:"value",name:"Unique URLs"},series:[{type:"line",data:report.data.coverage_history?.map(row=>row[1])}]}} />}
          {Boolean(Object.keys(report.data.sitemap_status || {}).length) && <Plot title="Google indexing status of sitemap URLs" click={index=>{setCategory(Object.keys(report.data?.sitemap_status || {})[index]);setSource("sitemap");setPage(1);}} option={{tooltip:{},series:[{type:"pie",data:Object.entries(report.data.sitemap_status || {}).map(([name,value])=>({name,value}))}]}} />}
        </div>
        {Boolean(report.data.timeline?.length) && <Plot title="Google inspections by date and status" option={{tooltip:{trigger:"axis"},legend:{},xAxis:{type:"category",data:[...new Set(report.data.timeline?.map(row=>row[0]))]},yAxis:{type:"value"},series:[...new Set(report.data.timeline?.map(row=>row[1]))].map(name=>({name,type:"bar",stack:"daily",data:[...new Set(report.data!.timeline?.map(row=>row[0]))].map(day=>report.data!.timeline?.find(row=>row[0]===day && row[1]===name)?.[2] ?? 0)}))}} />}
        <div className="date-bar">
          {source && <button onClick={()=>{setSource("");setPage(1);}}>Clear sitemap membership filter</button>}
          {matrixStatus && <button onClick={()=>{setMatrixStatus("");setPage(1);}}>Clear comparison filter</button>}
          <label><input type="checkbox" checked={canonicalOnly} onChange={event=>{setCanonicalOnly(event.target.checked);setPage(1);}} /> Google canonical conflicts only</label>
          <input aria-label="Filter URL inventory" value={q} onChange={event => {setQ(event.target.value);setPage(1);}} />
          <select aria-label="Google indexing category" value={category} onChange={event => {setCategory(event.target.value);setPage(1);}}><option value="">All indexing categories</option>{Object.keys(distribution).map(item => <option key={item}>{item}</option>)}</select>
          <button disabled={busy || !selected.length} onClick={() => void queue(selected)}>Inspect selected</button>
          <button disabled={busy || !selected.length} onClick={() => void queue(selected,"cancel")}>Cancel selected inspections</button>
        </div>
        <div className="table-scroll"><table><thead><tr>{["Select","URL","Discovery","Google status","Technical indexability","Comparison"].map(name=><th key={name}>{name}</th>)}</tr></thead><tbody>
          {report.data.items.map(item => <tr key={item.url}>
            <td><input type="checkbox" aria-label={"Select " + item.url} checked={selected.includes(item.url)} onChange={event => setSelected(event.target.checked ? [...selected,item.url].slice(-200) : selected.filter(value=>value!==item.url))} /></td>
            <td><button onClick={() => setUrl(item.url)}>{item.url}</button></td><td>{item.sources.join(", ")}</td>
            <td>{item.inspection?.category || "Never inspected"}{item.inspection?.stale ? " (stale)" : ""}</td>
            <td>{item.technical?.indexability || "Unknown"}</td><td>{item.comparison}</td>
          </tr>)}
        </tbody></table></div>
        <div className="date-bar"><button disabled={page===1} onClick={()=>setPage(page-1)}>Previous page</button><span>Page {page}</span><button disabled={page*50>=report.data.total} onClick={()=>setPage(page+1)}>Next page</button></div>
      </>}
    </>}
    {section === "Sitemaps" && <>
      <button disabled={busy} onClick={() => void mutate(() => request(root + "/sitemaps/refresh",{method:"POST"}),"Sitemap refresh crawl queued. Follow progress in Site Audit.")}>Refresh through crawler</button>
      <button disabled={busy} onClick={()=>void mutate(()=>request(root + "/sitemaps/schedule?enabled=true",{method:"PUT"}),"Weekly sitemap monitoring enabled.")}>Enable weekly monitoring</button>
      <button disabled={busy} onClick={()=>void mutate(()=>request(root + "/sitemaps/schedule?enabled=false",{method:"PUT"}),"Weekly sitemap monitoring disabled.")}>Disable weekly monitoring</button>
      {sitemaps.data?.map(document => <details className="audit-detail" key={document.url}><summary>{document.url}</summary><pre>{pretty(document)}</pre><button onClick={()=>{setSitemapUrl(document.url);setSitemapPage(1);}}>Explore URLs</button></details>)}
    </>}
    {section === "Sitemaps" && entries.data && <>
      <h3>{sitemapUrl}</h3><p>{entries.data.total} entries in latest available snapshot</p>
      <div className="table-scroll"><table><thead><tr>{["URL","Sitemap lastmod","Discovery","HTTP","Technical","Google"].map(value=><th key={value}>{value}</th>)}</tr></thead><tbody>
        {entries.data.items.map(item=><tr key={item.url}><td><button onClick={()=>setUrl(item.url)}>{item.url}</button></td><td>{item.lastmod}</td><td>{item.sources.join(", ")}</td><td>{item.technical?.status ?? "—"}</td><td>{item.technical?.indexability ?? "Unknown"}</td><td>{item.inspection?.category ?? "Never inspected"}</td></tr>)}
      </tbody></table></div>
      <button disabled={sitemapPage===1} onClick={()=>setSitemapPage(sitemapPage-1)}>Previous sitemap page</button>
      <button disabled={sitemapPage*50>=entries.data.total} onClick={()=>setSitemapPage(sitemapPage+1)}>Next sitemap page</button>
    </>}
    {section === "Internal links" && links.data && <>
      <p>Coverage at {links.data.crawl || "no completed crawl"} · {links.data.coverage || "coverage unavailable"}. Internal PageRank describes this observed link graph.</p>
      {links.data.pages.length > 0 && <Plot title="Internal linking pages versus Search Console impressions" click={index => setUrl(links.data?.pages[index]?.url || "")} option={{tooltip:{},xAxis:{type:"value",name:"Linking pages"},yAxis:{type:"value",name:"Impressions"},series:[{type:"scatter",data:links.data.pages.map(item=>[item.linking_pages,item.impressions])}]}} />}
      {links.data.pages.some(item=>item.position!=null) && <Plot title="Internal linking pages versus observed position" click={index=>setUrl(links.data?.pages.filter(item=>item.position!=null)[index]?.url || "")} option={{tooltip:{},xAxis:{type:"value",name:"Linking pages"},yAxis:{type:"value",name:"Position",inverse:true},series:[{type:"scatter",data:links.data.pages.filter(item=>item.position!=null).map(item=>[item.linking_pages,item.position!])}]}} />}
      {links.data.suggestions.length > 0 && <Plot title="Internal linking opportunity matrix" click={index=>setUrl(links.data?.suggestions[index]?.target || "")} option={{tooltip:{},xAxis:{type:"value",name:"Target linking pages"},yAxis:{type:"value",name:"Relevance",min:0,max:1},series:[{type:"scatter",data:links.data.suggestions.map(item=>[item.linking_pages,item.relevance])}]}} />}
      <label>Link investigation <select value={linkFlag} onChange={event=>setLinkFlag(event.target.value)}><option value="">Choose an investigation</option>{[...new Set(links.data.pages.flatMap(item=>item.flags || []))].sort().map(flag=><option key={flag}>{flag}</option>)}</select></label>
      {linkFlag && <ul>{links.data.pages.filter(item=>item.flags?.includes(linkFlag)).slice(0,50).map(item=><li key={item.url}><button onClick={()=>setUrl(item.url)}>{item.url}</button> · {item.linking_pages} linking pages · {item.impressions} impressions</li>)}</ul>}
      <div className="table-scroll"><table><thead><tr>{["Source","Target","Suggested anchor","Context","Relevance","Target impressions"].map(name => <th key={name}>{name}</th>)}</tr></thead><tbody>
      {links.data.suggestions.map(item => <tr key={item.source + item.target}><td><button onClick={()=>setUrl(item.source)}>{item.source}</button></td><td><button onClick={()=>setUrl(item.target)}>{item.target}</button></td><td>{item.anchor}</td><td>{item.context.join(", ")}<p>{item.reason}</p><small>{item.existing} · {item.indexability}</small></td><td>{item.relevance.toFixed(2)}</td><td>{item.impressions}</td></tr>)}
      </tbody></table></div>
      {!links.data.suggestions.length && <Status>No supported source-to-target suggestions in this crawl and search period.</Status>}
    </>}
    {url && <article className="audit-detail"><h3>URL investigation</h3><p>{url}</p><button onClick={()=>setUrl("")}>Close investigation</button>
      {detail.data && <>
        <button disabled={busy} onClick={()=>void queue([url])}>Queue reinspection</button>
        {openTrends && <button onClick={()=>openTrends(url)}>Open page trends</button>}
        <p>{detail.data.item.comparison} · Crawl {detail.data.item.technical?.date || "unavailable"} · Inspection {detail.data.item.inspection?.checked_at || "unavailable"}</p>
        <Review key={url + (detail.data.review?.notes || "")} value={detail.data.review} current={detail.data.review_current}
          submit={(status,notes)=>void mutate(()=>request(root + "/review?" + new URLSearchParams({url}),{method:"PUT",body:JSON.stringify({status,notes})}),"Review saved.")} />
        {Boolean(detail.data.review_history?.length) && <details><summary>Review history</summary><pre>{pretty(detail.data.review_history)}</pre></details>}
        <details open><summary>Google inspection history</summary><pre>{pretty({transitions:detail.data.transitions,history:detail.data.history})}</pre></details>
        {detail.data.investigation?.length ? <ul>{detail.data.investigation.map(item=><li key={item}>{item}</li>)}</ul> : null}
        <details><summary>Crawl evidence and findings</summary><pre>{pretty({crawl:detail.data.crawl,findings:detail.data.findings,graph:detail.data.graph,inbound:detail.data.inbound})}</pre></details>
        {Boolean(detail.data.sitemap_history?.length) && <details><summary>Sitemap membership history</summary><pre>{pretty(detail.data.sitemap_history)}</pre></details>}
        <details><summary>Recent Search Console performance</summary><pre>{pretty({metrics:detail.data.search,keywords:detail.data.keywords,preferred:detail.data.preferred,actions:detail.data.actions,cannibalization:detail.data.cannibalization})}</pre></details>
        <Workflow endpoint={path + "/opportunities"} target={{target_type:"page",target:url}} reload={detail.refresh} actionsOnly />
      </>}
    </article>}
  </section>;
}

function Review({value,current,submit}:{value?:{status:string;notes:string};current:boolean;submit:(status:string,notes:string)=>void}) {
  const [status,setStatus] = useState(value?.status || "Open");
  const [notes,setNotes] = useState(value?.notes || "");
  return <form onSubmit={event=>{event.preventDefault();submit(status,notes);}}>
    {value && !current && <p>Evidence has changed since this review.</p>}
    <select aria-label="Indexing review status" value={status} onChange={event=>setStatus(event.target.value)}>{["Open","Investigating","Accepted exception","Resolved"].map(state=><option key={state}>{state}</option>)}</select>
    <input aria-label="Indexing notes" value={notes} maxLength={5000} onChange={event=>setNotes(event.target.value)} />
    <button>Save review</button>
  </form>;
}
