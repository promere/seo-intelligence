import { lazy, Suspense, useEffect, useState, type FormEvent } from "react";
import { pacificToday, request } from "./api";
import { errorText, Status, useData } from "./data";
import { Button, Card } from "./components/ui/primitives";

const Chart = lazy(() => import("./Chart"));

type Metrics = { clicks: number | null; impressions: number | null; ctr: number | null; position: number | null };
type Peer = { bucket: string | null; segment: string; ctr: number | null; impressions: number; observations: number; queries: number;
  largest_query_share: number | null; reliable: boolean; reason: string | null; excluded_observations: number; fallback?: string };
type Keyword = Metrics & { query: string; score: number; categories: string[]; groups: string[]; score_components: Record<string, number>;
  additional_clicks: number | null; benchmark: Peer; observations: number; comparison_delta: Partial<Metrics>; investigations: string[] };
type PageOpportunity = Metrics & { page: string; score: number; dominant_group: string | null; high_priority_keywords: number;
  additional_clicks: number | null; ctr_lift: number | null; estimated_keywords: number; investigation: string;
  keywords: (Metrics & { query: string; benchmark: Peer; keyword_score: number; additional_clicks: number | null })[] };
type Coverage = { days: number; requested: number; exposure_limited_days: number };
type Config = { weights: Record<string, number> } & Record<string, number | Record<string, number>>;
type Report = { period: [string,string]; benchmark_period: [string,string]; comparison_period: [string,string]; config: Config;
  coverage: Record<string, Coverage>; curve: Record<string, Peer[]>; keywords: Keyword[]; pages: PageOpportunity[] };
type Target = { target_type: "keyword" | "page"; target: string };
type Review = Target & { status: string; notes: string };
type Action = Target & { id: string; action_date: string; description: string; category: string; expected_outcome: string; follow_up_date: string | null };
type Saved = { id: string; created_at: string; period: [string,string] };
const reasons: Record<string,string> = {
  low_ctr:"High impressions, low CTR", first_page:"Near first page", top_three:"Near top three",
  zero_click:"Zero clicks", growing:"Growing", declining:"Declining", strategic:"Strategic",
};
const statusValues = ["new","under review","planned","in progress","completed","dismissed"];
const actionCategories = ["Improve page title","Improve meta description","Expand content","Improve internal linking",
  "Review search intent","Create dedicated landing page","Investigate performance decline", "Investigate unexpected non-indexing", "Review canonical declaration", "Review sitemap membership", "Investigate orphan page", "Fix broken internal link", "Review redirect chain", "Other"];
const pretty = (key: string) => key.replaceAll("_"," ");
const number = new Intl.NumberFormat(undefined,{maximumFractionDigits:2});
const show = (value: number | null | undefined) => value == null ? "—" : number.format(value);
const pct = (value: number | null | undefined) => value == null ? "—" : show(value * 100) + "%";
const metricCells = (item: Metrics) => <><td>{show(item.clicks)}</td><td>{show(item.impressions)}</td><td>{pct(item.ctr)}</td><td>{show(item.position)}</td></>;
const metricHeaders = <><th>Clicks</th><th>Impressions</th><th>CTR</th><th>Observed position</th></>;

function BenchmarkEvidence({ value }: { value: Peer }) {
  return <p className="message">
    {value.reliable ? `Reliable ${pretty(value.segment)} peer CTR ${pct(value.ctr)}` : value.reason}
    {" · "}{show(value.impressions)} impressions · {show(value.observations)} observations · {show(value.queries)} distinct queries
    {value.largest_query_share != null && ` · Largest query share ${pct(value.largest_query_share)}`}
    {value.excluded_observations > 0 && ` · ${value.excluded_observations} observations excluded for this query`}
    {value.fallback && ` · Broader benchmark used because ${value.fallback.toLowerCase()}`}
  </p>;
}

function Configuration({ config, endpoint, saved }: { config: Config; endpoint: string; saved: () => void }) {
  const [error,setError]=useState("");
  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    const result: Record<string, number | Record<string, number>> = {};
    const weights: Record<string, number> = {};
    for (const [key,value] of values) {
      if (key.startsWith("weight.")) weights[key.slice(7)] = Number(value);
      else result[key] = Number(value);
    }
    try { await request(endpoint + "/config",{method:"PUT",body:JSON.stringify({...result,weights})}); setError(""); saved(); }
    catch (value) { setError(errorText(value)); }
  }
  return <Card className="form-card"><details><summary>Scoring and benchmark settings</summary>
    <form className="field-grid" onSubmit={save}>
      {Object.entries(config).filter((entry): entry is [string,number] => typeof entry[1] === "number").map(([key,value]) =>
        <label key={key}>{pretty(key)}<input name={key} type="number" step="any" defaultValue={value} required /></label>)}
      {Object.entries(config.weights).map(([key,value]) =>
        <label key={key}>{pretty(key)} weight<input name={"weight." + key} type="number" step="any" min="0" max="100" defaultValue={value} required /></label>)}
      <p className="wide">Coverage, impression change, and CTR fractions use decimals. For example, 0.01 CTR is 1 percentage point.</p>
      <div className="wide"><Button>Save settings</Button></div>
    </form>{error && <Status error={error}/>}
  </details></Card>;
}

export function Workflow({ endpoint,target,review,reload,actionsOnly = false }: { endpoint:string;target:Target;review?:Review;reload:()=>void;actionsOnly?:boolean }) {
  const [error,setError]=useState("");
  const [message,setMessage]=useState("");
  async function submit(event:FormEvent<HTMLFormElement>, action:boolean) {
    event.preventDefault();
    const form=event.currentTarget;
    const data=Object.fromEntries(new FormData(form));
    const body={...target,...data,...(action ? {follow_up_date:data.follow_up_date || null} : {})};
    try {
      await request(endpoint+(action?"/actions":"/reviews"),{method:action?"POST":"PUT",body:JSON.stringify(body)});
      setError(""); setMessage(action?"Optimization action recorded.":"Opportunity review saved.");
      if(action) form.reset();
      reload();
    } catch(error) {setError(errorText(error));}
  }
  return <Card className="form-card">
    <h2>{actionsOnly?"Optimization actions":"Opportunity workflow"}</h2>
    {!actionsOnly&&<form className="field-grid" onSubmit={e=>void submit(e,false)}>
      <label>Status<select aria-label="Opportunity status" name="status" defaultValue={review?.status||"new"}>{statusValues.map(value=><option key={value}>{value}</option>)}</select></label>
      <label className="wide">Review notes<textarea name="notes" maxLength={5000} defaultValue={review?.notes||""}/></label>
      <div className="wide"><Button>Save review</Button></div>
    </form>}
    <details><summary>Record an optimization action</summary><form className="field-grid" onSubmit={e=>void submit(e,true)}>
      <label>Action date<input type="date" name="action_date" defaultValue={pacificToday()} required/></label>
      <label>Follow-up date<input type="date" name="follow_up_date"/></label>
      <label className="wide">Category<select name="category">{actionCategories.map(category=><option key={category}>{category}</option>)}</select></label>
      <label className="wide">Description<textarea name="description" maxLength={5000} required/></label>
      <label className="wide">Expected outcome<textarea name="expected_outcome" maxLength={5000}/></label>
      <div className="wide"><Button>Record action</Button></div>
    </form></details>
    {(error||message) && <Status error={error}>{message}</Status>}
  </Card>;
}

function Evidence({ data, target, openKeyword, navigate }: {
  data:Report; target:Target; openKeyword:(query:string)=>void; navigate:(target:Target)=>void;
}) {
  const keyword=target.target_type==="keyword"?data.keywords.find(item=>item.query===target.target):undefined;
  const page=target.target_type==="page"?data.pages.find(item=>item.page===target.target):undefined;
  return <Card className="form-card" id="opportunity-evidence">
    <div className="section-heading"><h2>{target.target}</h2>
      {keyword && <Button onClick={()=>openKeyword(keyword.query)}>Keyword detail</Button>}</div>
    <p>Evaluation {data.period.join(" to ")} · {data.coverage.evaluation.days}/{data.coverage.evaluation.requested} keyword dates synced · {data.coverage.pages.days}/{data.coverage.pages.requested} query/page dates synced.</p>
    {keyword && <>
      <p>{keyword.categories.map(key=>reasons[key]).join(" · ")} · {show(keyword.observations)} daily observations.</p>
      <BenchmarkEvidence value={keyword.benchmark}/>
      <p>Hypothetical clicks = disclosed impressions × positive peer CTR gap. Estimate {show(keyword.additional_clicks)}.</p>
      <p>Priority {show(keyword.score)} · {Object.entries(keyword.score_components).map(([name,value])=>`${pretty(name)} ${show(value)}`).join(" · ")}.</p>
      {Object.keys(keyword.comparison_delta).length>0 && <p>Previous-period changes · {Object.entries(keyword.comparison_delta).map(([key,value])=>`${pretty(key)} ${key==="ctr"?pct(value):show(value)}`).join(" · ")}.</p>}
      <h3>Suggested investigations</h3><ul>{keyword.investigations.map(text=><li key={text}>{text}</li>)}</ul>
    </>}
    {page && <>
      <p>Priority {show(page.score)} · {page.high_priority_keywords} high-priority keywords · Dominant group {page.dominant_group||"None"}.</p>
      <p>Page score weights associated keyword scores by the page’s query impressions. Hypothetical clicks {show(page.additional_clicks)} from {page.estimated_keywords} of {page.keywords.length} compatible, reliable query/page estimates. Modeled CTR lift {page.ctr_lift==null?"unavailable":show(page.ctr_lift*100)+" percentage points"} across disclosed page impressions.</p>
      <p>{page.investigation}</p>
      <div className="table-scroll"><table><thead><tr><th>Associated keyword</th>{metricHeaders}<th>Page peer CTR</th><th>Hypothetical clicks</th></tr></thead><tbody>
        {page.keywords.map(item=><tr key={item.query}><td><button className="text-button" onClick={()=>navigate({target_type:"keyword",target:item.query})}>{item.query}</button></td>
          {metricCells(item)}<td title={item.benchmark.reason||`${item.benchmark.queries} distinct peer queries`}>{pct(item.benchmark.ctr)}</td><td>{show(item.additional_clicks)}</td></tr>)}
      </tbody></table></div>
    </>}
    <details><summary>Applied thresholds</summary><dl className="opportunity-thresholds">
      {Object.entries(data.config).filter((entry):entry is [string,number]=>typeof entry[1]==="number").map(([key,value])=><div key={key}><dt>{pretty(key)}</dt><dd>{show(value)}</dd></div>)}
    </dl></details>
  </Card>;
}


function Plot({ title, children }: {title:string;children:React.ReactNode}) {
  return <Card className="chart-card"><h2>{title}</h2><Suspense fallback={<Status>Loading chart…</Status>}>{children}</Suspense></Card>;
}

function Curve({ curve }: {curve: Report["curve"]}) {
  const [segment,setSegment]=useState("all");
  const points=curve[segment];
  return <div className="intelligence-stack">
    <label>Benchmark segment<select value={segment} onChange={event=>setSegment(event.target.value)}>
      <option value="all">All queries</option><option value="branded">Branded</option><option value="non-branded">Non-branded</option>
    </select></label>
    <Plot title="Empirical CTR curve by position bucket"><Chart label="Empirical CTR curve by position bucket" option={{
      xAxis:{type:"category",data:points.map(point=>point.bucket)},
      yAxis:{type:"value",name:"CTR %"},tooltip:{trigger:"axis",renderMode:"richText"},
      series:[{type:"line",connectNulls:false,data:points.map(point=>point.ctr==null?null:point.ctr*100)}],
    }}/></Plot>
    {!points.some(point=>point.reliable) && <Status>Insufficient data for a reliable benchmark in this segment.</Status>}
    <Card className="table-card"><div className="table-scroll"><table>
      <thead><tr><th>Position bucket</th><th>CTR</th><th>Impressions</th><th>Observations</th><th>Distinct queries</th><th>Reliability</th></tr></thead>
      <tbody>{points.map(point=><tr key={point.bucket}><td>{point.bucket}</td><td>{pct(point.ctr)}</td><td>{show(point.impressions)}</td>
        <td>{show(point.observations)}</td><td>{show(point.queries)}</td><td>{point.reason||"Reliable"}</td></tr>)}</tbody>
    </table></div></Card>
  </div>;
}

function Scatter({ items, title, kind, select }: {
  items:Keyword[];title:string;kind:"ctr"|"position"|"peer";select:(item:Keyword)=>void;
}) {
  const points=items.filter(item=>kind==="peer" ? item.benchmark.ctr!=null && item.ctr!=null :
    item.impressions!=null && item.impressions>0 && item[kind]!=null).slice(0,500);
  const names = kind==="peer" ? ["Benchmark CTR %","Actual CTR %"] :
    ["Impressions (log scale)",kind==="position"?"Observed position":"CTR %"];
  if (!points.length) return <Card className="form-card"><h2>{title}</h2><p>Insufficient observations to plot.</p></Card>;
  return <Plot title={title}><Chart label={title} onPointClick={index=>{if(points[index]) select(points[index]);}} option={{
    grid:{top:30,bottom:64,left:64,right:24},
    xAxis:{type:kind==="peer"?"value":"log",name:names[0],nameLocation:"middle",nameGap:34},
    yAxis:{type:"value",name:names[1],inverse:kind==="position"},tooltip:{trigger:"item",renderMode:"richText"},
    dataZoom:[{type:"inside"}],series:[{type:"scatter",symbolSize:10,data:points.map(item=>({name:item.query,value:[
      kind==="peer" ? item.benchmark.ctr!*100 : item.impressions,
      kind==="position" ? item.position : item.ctr!*100,
    ]}))}],
  }}/></Plot>;
}

function Bar({ title, points, click }: {title:string;points:{name:string;value:number}[];click?:(index:number)=>void}) {
  if (!points.length) return <Card className="form-card"><h2>{title}</h2><p>Insufficient observations to plot.</p></Card>;
  return <Plot title={title}><Chart label={title} onPointClick={click} option={{
    grid:{top:15,bottom:30,right:26,left:140},
    xAxis:{type:"value"},yAxis:{type:"category",inverse:true,data:points.map(point=>point.name),axisLabel:{width:125,overflow:"truncate"}},
    tooltip:{trigger:"item",renderMode:"richText"},series:[{type:"bar",data:points.map(point=>({name:point.name,value:point.value}))}],
  }}/></Plot>;
}

function History({ endpoint, selected, select, actions, reload, reviewFor }: {endpoint:string;selected:string;select:(id:string)=>void;actions:Action[];reload:()=>void;reviewFor:(item:Target)=>Review|undefined}) {
  const [offset,setOffset]=useState(0);
  const saved=useData<Saved[]>(endpoint+"/history?offset="+offset);
  const [manualTarget,setManualTarget]=useState<Target|null>(null);
  function selectTarget(event:FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values=new FormData(event.currentTarget);
    const target=String(values.get("target")).trim();
    if(target) setManualTarget({target_type:values.get("target_type")==="page"?"page":"keyword",target});
  }
  return <div className="intelligence-stack">
    <Card className="form-card"><h2>Analysis history</h2>
      <div className="actions"><Button disabled={!selected} onClick={()=>select("")}>Return to live analysis</Button>
        <Button disabled={!offset} onClick={()=>setOffset(Math.max(0,offset-25))}>Previous</Button>
        <Button disabled={(saved.data?.length||0)<25} onClick={()=>setOffset(offset+25)}>Next</Button></div>
      {saved.error && <Status error={saved.error}/>}
      {saved.data?.length ? <ul>{saved.data.map(item=><li key={item.id}><button className="text-button" onClick={()=>select(item.id)}>
        {item.period.join(" to ")} · Saved {new Date(item.created_at).toLocaleString()}{item.id===selected&&" · Open"}
      </button></li>)}</ul> : <p>No saved analyses on this page.</p>}
    </Card>
    <Card className="form-card"><h2>Choose an action target</h2>
      <form className="field-grid" onSubmit={selectTarget}>
        <label>Target type<select name="target_type"><option value="keyword">Keyword</option><option value="page">Landing page</option></select></label>
        <label>Keyword or page URL<input name="target" required maxLength={2048}/></label>
        <div className="wide"><Button>Open action form</Button></div>
      </form>
    </Card>
    {manualTarget&&<Workflow key={manualTarget.target_type+manualTarget.target} endpoint={endpoint} target={manualTarget} review={reviewFor(manualTarget)} reload={reload}/>}
    <Card className="table-card"><h2>Recorded optimization actions</h2>
      <div className="table-scroll"><table><thead><tr><th>Date</th><th>Target</th><th>Category</th><th>Description</th><th>Expected outcome</th><th>Follow-up</th></tr></thead>
        <tbody>{actions.map(item=><tr key={item.id}><td>{item.action_date}</td><td>{item.target}</td><td>{item.category}</td><td>{item.description}</td><td>{item.expected_outcome}</td><td>{item.follow_up_date||"—"}</td></tr>)}</tbody>
      </table></div>
    </Card>
  </div>;
}

export default function Opportunities({ path,range,openKeyword,initial }: {path:string;range:string;initial?:{target:string;scope:"keyword"|"page"};openKeyword:(query:string)=>void}) {
  const endpoint=path+"/opportunities";
  const [section,setSection]=useState(initial?.scope==="page"?"Landing pages":"Keywords");
  const [target,setTarget]=useState<Target|null>(null);
  const [history,setHistory]=useState("");
  const [group,setGroup]=useState("");
  const [category,setCategory]=useState("");
  const [search,setSearch]=useState(initial?.target||"");
  const [tablePage,setTablePage]=useState(1);
  const [filterStatus,setFilterStatus]=useState("");
  const [message,setMessage]=useState("");
  const [error,setError]=useState("");
  const config=useData<Config>(endpoint+"/config");
  const reviews=useData<Review[]>(endpoint+"/reviews");
  const actions=useData<Action[]>(endpoint+"/actions");
  const revision=useData<{revision:string}>(history?undefined:endpoint+"/revision?"+range,45000);
  const report=useData<Report>(history?endpoint+"/history/"+history:endpoint+"?"+range);
  const [seenRevision,setSeenRevision]=useState("");
  useEffect(()=>{
    const latest=revision.data?.revision;
    if(latest&&latest!==seenRevision) {
      if(seenRevision) report.refresh();
      setSeenRevision(latest);
    }
  },[revision.data?.revision,seenRevision,report.refresh]);
  const data=report.data;
  const state=(item:Target)=>reviews.data?.find(row=>row.target_type===item.target_type&&row.target===item.target);
  function navigate(next:Target) {
    setTarget(next);
    requestAnimationFrame(()=>document.getElementById("opportunity-evidence")?.scrollIntoView({block:"nearest"}));
  }
  const keywordTarget=(item:Keyword)=>({target_type:"keyword" as const,target:item.query});
  const pageTarget=(item:PageOpportunity)=>({target_type:"page" as const,target:item.page});
  const selectKeyword=(item:Keyword)=>navigate(keywordTarget(item));
  const selectPage=(item:PageOpportunity)=>navigate(pageTarget(item));
  const setFilter=(setter:(value:string)=>void,value:string)=>{setter(value);setTablePage(1);};
  async function save() {
    try { await request(endpoint+"/history?"+range,{method:"POST"});setError("");setMessage("Analysis saved to history."); }
    catch(error) {setError(errorText(error));}
  }
  if (report.error||!data) return <Status error={report.error}>Analyzing finalized Search Console observations…</Status>;
  const groups=[...new Set(data.keywords.flatMap(item=>item.groups))].sort();
  const keywordRows=data.keywords.filter(item=>(!category||item.categories.includes(category))&&(!group||item.groups.includes(group))
    &&item.query.toLocaleLowerCase().includes(search.toLocaleLowerCase())&&(!filterStatus||(state(keywordTarget(item))?.status||"new")===filterStatus));
  const pageRows=data.pages.filter(item=>item.page.toLocaleLowerCase().includes(search.toLocaleLowerCase())
    &&(!group||item.dominant_group===group)&&(!filterStatus||(state(pageTarget(item))?.status||"new")===filterStatus));
  const topKeywords=keywordRows.filter(item=>(item.additional_clicks||0)>0).sort((a,b)=>b.additional_clicks!-a.additional_clicks!).slice(0,10);
  const topPages=pageRows.filter(item=>(item.additional_clicks||0)>0).sort((a,b)=>b.additional_clicks!-a.additional_clicks!).slice(0,10);
  const scoreBuckets=[0,20,40,60,80].map(value=>({name:`${value}–${value===80?100:value+19}`,
    value:keywordRows.filter(item=>item.score>=value&&(value===80||item.score<value+20)).length}));
  const groupsByCount=groups.map(name=>({name,value:keywordRows.filter(item=>item.groups.includes(name)).length})).filter(item=>item.value>0)
    .sort((a,b)=>b.value-a.value).slice(0,12);
  const statusCounts=statusValues.map(value=>({name:value,value:keywordRows.filter(item=>(state(keywordTarget(item))?.status||"new")===value).length}));
  const selectedReview=target?state(target):undefined;
  const totalRows=section==="Keywords"?keywordRows.length:pageRows.length;
  return <div className="intelligence-stack">
    <Card className="form-card"><div className="section-heading">
      <div><h2>{history?"Saved opportunity analysis":"Live opportunity analysis"}</h2><p>Evaluated {data.period.join(" to ")} · Benchmark {data.benchmark_period.join(" to ")}.</p></div>
      <div className="actions">{history ? <Button onClick={()=>setHistory("")}>Return to live analysis</Button> :
        <><Button onClick={report.refresh}>Recalculate</Button><Button onClick={()=>void save()}>Save analysis</Button></>}</div>
    </div>
    <p>Evaluation coverage {data.coverage.evaluation.days}/{data.coverage.evaluation.requested} dates · Benchmark coverage {data.coverage.benchmark.days}/{data.coverage.benchmark.requested} dates.</p>
    {Object.values(data.coverage).some(item=>item.days<item.requested||item.exposure_limited_days>0)&&<p>Some windows are incomplete or truncated. Applicable estimates and comparisons are withheld.</p>}
    <p>Hypothetical clicks are internal estimates from disclosed observations. Keyword, page and overlapping group estimates describe shared evidence.</p>
    {(error||message)&&<Status error={error}>{message}</Status>}</Card>
    <div className="actions" aria-label="Opportunity views">{["Keywords","Landing pages","Benchmarks","History"].map(item=>
      <Button key={item} aria-pressed={item===section} onClick={()=>{setSection(item);setTablePage(1);}}>{item}</Button>)}</div>
    {section==="Benchmarks"&&<><Curve curve={data.curve}/><p>Positions round to the nearest integer, with exact halves rounded up. Candidate estimates exclude their own query.</p>
      {config.data&&!history&&<Configuration key={JSON.stringify(config.data)} config={config.data} endpoint={endpoint} saved={()=>{config.refresh();report.refresh();}}/>}</>}
    {section==="History"&&<History endpoint={endpoint} selected={history} select={setHistory} actions={actions.data||[]} reviewFor={state} reload={()=>{actions.refresh();reviews.refresh();}}/>}
    {(section==="Keywords"||section==="Landing pages")&&<Card className="form-card">
      <div className="field-grid">
        <label>Search<input type="search" value={search} onChange={e=>setFilter(setSearch,e.target.value)}/></label>
        <label>Group<select value={group} onChange={e=>setFilter(setGroup,e.target.value)}><option value="">All groups</option>{groups.map(item=><option key={item}>{item}</option>)}</select></label>
        {section==="Keywords"&&<label>Category<select value={category} onChange={e=>setFilter(setCategory,e.target.value)}><option value="">All categories</option>{Object.entries(reasons).map(([key,label])=><option key={key} value={key}>{label}</option>)}</select></label>}
        <label>Workflow status<select value={filterStatus} onChange={e=>setFilter(setFilterStatus,e.target.value)}><option value="">All statuses</option>{statusValues.map(item=><option key={item}>{item}</option>)}</select></label>
      </div>
    </Card>}
    {section==="Keywords"&&<>
      <div className="metric-grid">
        <Card className="metric"><span>Keyword opportunities</span><strong>{show(keywordRows.length)}</strong></Card>
        <Card className="metric"><span>High priority</span><strong>{show(keywordRows.filter(item=>item.score>=Number(data.config.high_priority)).length)}</strong></Card>
        {Object.entries(reasons).map(([key,label])=><Card key={key} className="metric"><span>{label}</span><strong>{show(keywordRows.filter(item=>item.categories.includes(key)).length)}</strong></Card>)}
      </div>
      <div className="table-scroll"><table><thead><tr><th>Keyword</th><th>Priority</th>{metricHeaders}<th>Hypothetical clicks</th><th>Status</th></tr></thead><tbody>
        {keywordRows.slice((tablePage-1)*25,tablePage*25).map(item=><tr key={item.query}><td><button className="text-button" onClick={()=>selectKeyword(item)}>{item.query}</button></td>
          <td>{show(item.score)}</td>{metricCells(item)}<td>{show(item.additional_clicks)}</td><td>{state(keywordTarget(item))?.status||"new"}</td></tr>)}
      </tbody></table></div>
    </>}
    {section==="Landing pages"&&<>
      <p>Page metrics reflect disclosed query/page rows. The page visibility and keyword visibility estimates overlap.</p>
      <div className="table-scroll"><table><thead><tr><th>Landing page</th><th>Priority</th>{metricHeaders}<th>Hypothetical clicks</th><th>CTR lift</th><th>High priority keywords</th><th>Dominant group</th></tr></thead><tbody>
        {pageRows.slice((tablePage-1)*25,tablePage*25).map(item=><tr key={item.page}><td><button className="text-button" onClick={()=>selectPage(item)}>{item.page}</button></td>
          <td>{show(item.score)}</td>{metricCells(item)}<td>{show(item.additional_clicks)}</td><td>{pct(item.ctr_lift)}</td><td>{item.high_priority_keywords}</td><td>{item.dominant_group||"—"}</td></tr>)}
      </tbody></table></div>
    </>}
    {(section==="Keywords"||section==="Landing pages")&&<div className="table-footer"><span>{show(totalRows)} results</span>
      <div className="actions"><Button disabled={tablePage===1} onClick={()=>setTablePage(tablePage-1)}>Previous</Button>
      <Button disabled={tablePage*25>=totalRows} onClick={()=>setTablePage(tablePage+1)}>Next</Button></div></div>}
    {target&&(section==="Keywords"||section==="Landing pages")&&<>
      <Evidence data={data} target={target} openKeyword={openKeyword} navigate={navigate}/>
      <Workflow key={target.target_type+target.target} endpoint={endpoint} target={target} review={selectedReview} reload={()=>{reviews.refresh(); actions.refresh();}}/>
    </>}
    {section==="Keywords"&&<div className="opportunity-charts">
      <Scatter title="Actual CTR versus benchmark CTR" items={keywordRows} kind="peer" select={selectKeyword}/>
      <Scatter title="Impressions versus CTR" items={keywordRows} kind="ctr" select={selectKeyword}/>
      <Scatter title="Impressions versus observed position" items={keywordRows} kind="position" select={selectKeyword}/>
      <Bar title="Opportunity score distribution" points={scoreBuckets}/>
      <Bar title="Top keywords by hypothetical clicks" points={topKeywords.map(item=>({name:item.query,value:item.additional_clicks!}))} click={index=>{if(topKeywords[index])selectKeyword(topKeywords[index]);}}/>
      <Bar title="Opportunity distribution by keyword group" points={groupsByCount} click={index=>{if(groupsByCount[index])setFilter(setGroup,groupsByCount[index].name);}}/>
      <Bar title="Action status distribution" points={statusCounts} click={index=>{if(statusCounts[index])setFilter(setFilterStatus,statusCounts[index].name);}}/>
    </div>}
    {section==="Landing pages"&&<Bar title="Top landing pages by improvement potential" points={topPages.map(item=>({name:item.page,value:item.additional_clicks!}))} click={index=>{if(topPages[index])selectPage(topPages[index]);}}/>}
  </div>;
}
