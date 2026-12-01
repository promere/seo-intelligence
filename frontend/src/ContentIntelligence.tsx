import { useEffect, useState } from "react";
import { apiBase, request } from "./api";
import { errorText, Status, useData } from "./data";
import { Plot } from "./Trends";

type Row = { url:string; page_type:string; language:string; title:string; main_heading:string; words:number; crawl:string; last_change?:string; technical:string; inspection?:{status:string}; inbound:number; pagerank:number; overlap:number; metrics:{clicks?:number;impressions?:number;ctr?:number;position?:number};groups:string[];topics:{name:string}[];excerpt:string };
type Report = {items:Row[];total:number;run?:string;start:string;end:string;types:string[];languages:string[];duration_ms:number;summary?:{pages:number;overlap:number;exact_pairs:number;declining:number;investigations:Record<string,number>};crawl_coverage:string};
type Job = {id:string;status:string;progress:number;created_at:string};
type Pair = {a:string;b:string;similarity:number;query_overlap:number|null;kinds:string[];queries:string[]};
type Topic = {id:string;name:string;primary?:string;preferred?:string;pages:{url:string;impressions:number;coverage:number;queries:string[];headings:string[]}[]};
type Opportunity = {url:string;query:string;kind:string;score:number;reason:string;evidence:unknown};
type Point = {url:string;words:number;impressions:number|null;position:number|null;queries:{impressions:number;relevance:{score:number}}[]};
type Insights = {pairs:Pair[];topics:Topic[];opportunities:Opportunity[];scatter:Point[]};
type Brief = {id?:string|null;url:string;title:string;body:string;evidence:Record<string,unknown>};
const show = (value: unknown) => JSON.stringify(value,null,2);
const sections = ["Inventory","Similarity","Topics","Opportunities","Briefs","Settings"] as const;
const blankBrief:Brief={url:"",title:"",body:"",evidence:{}};
const pct=(value?:number)=>value==null?"—":(value*100).toFixed(2)+"%";

export default function ContentIntelligence({path,initial="",initialBrief="",openTrends,openIndexing,openAudit}:{path:string;initial?:string;initialBrief?:string;openTrends?:(url:string)=>void;openIndexing?:(url:string)=>void;openAudit?:(url:string,run?:string)=>void}) {
  const root=path+"/content";
  const [section,setSection]=useState<typeof sections[number]>(initialBrief?"Briefs":"Inventory");
  const [id,setId]=useState("");
  const [url,setUrl]=useState(initial);
  const [page,setPage]=useState(1);
  const [q,setQ]=useState("");
  const [type,setType]=useState("");
  const [language,setLanguage]=useState("");
  const [sort,setSort]=useState("impressions");
  const [error,setError]=useState("");
  const [message,setMessage]=useState("");
  const [busy,setBusy]=useState(false);
  const [configDraft,setConfigDraft]=useState<string>();
  const [brief,setBrief]=useState<Brief>(blankBrief);
  const [briefLanguage,setBriefLanguage]=useState("en");
  const jobs=useData<Job[]>(root+"/analyses",2500);
  const current=jobs.data?.find(job=>job.id===id) || jobs.data?.[0];
  const filters=new URLSearchParams({q,page:String(page),page_type:type,language,sort,run_id:id});
  const inventory=useData<Report>(root+"/report?"+filters, current?.status==="running" || current?.status==="queued" ? 2500 : 0);
  const insights=useData<Insights>(inventory.data?.run && !["Inventory","Briefs","Settings"].includes(section) ? root+"/insights?run_id="+inventory.data.run : undefined);
  const detail=useData<{page:Row;crawl:string;content:Record<string,unknown>;related:Pair[];opportunities:Opportunity[]}>(url && inventory.data?.run ? root+"/page?"+new URLSearchParams({url,run_id:inventory.data.run}) : undefined);
  const config=useData<Record<string,unknown>>(section==="Settings"?root+"/settings":undefined);
  const briefs=useData<Brief[]>(section==="Briefs"?root+"/briefs":undefined);
  useEffect(()=>{if(initialBrief){const found=briefs.data?.find(item=>item.id===initialBrief);if(found)setBrief(found);}},[initialBrief,briefs.data]);
  async function mutate(action:()=>Promise<unknown>, notice:string) {
    setBusy(true);setError("");setMessage("");
    try {await action();jobs.refresh();inventory.refresh();briefs.refresh();setMessage(notice);}
    catch(err){setError(errorText(err));}
    finally{setBusy(false);}
  }
  const report=inventory.data;
  const selected=insights.data;
  const points=selected?.scatter.filter(point=>point.impressions!=null) ?? [];
  const pairs=selected?.pairs ?? [];
  const relatedUrls=[...new Set(pairs.slice(0,45).flatMap(item=>[item.a,item.b]))];
  return <section className="intelligence-stack">
    <h2>Content Intelligence</h2>
    <p>Findings use extracted HTML and disclosed Search Console observations. Relevance and similarity describe the local model.</p>
    <div className="date-bar">
      <button disabled={busy} onClick={()=>void mutate(async()=>{const job=await request<{id:string}>(root+"/analyses",{method:"POST"});setId(job.id);},"Content analysis queued.")}>Analyze latest crawl</button>
      <select aria-label="Content analysis" value={id} onChange={event=>{setId(event.target.value);setPage(1);setUrl("");}}>
        <option value="">Latest completed report</option>{jobs.data?.map(job=><option key={job.id} value={job.id}>{job.created_at.slice(0,16)} · {job.status}</option>)}
      </select>
      {current && <span role="status">{current.status} · {current.progress}%</span>}
      {current && ["running","queued","failed","cancelled"].includes(current.status) && <button disabled={busy} onClick={()=>void mutate(()=>request(path+"/trends/jobs/"+current.id+"/"+(["running","queued"].includes(current.status)?"cancel":"retry"),{method:"POST"}),"Analysis queue updated.")}>{["running","queued"].includes(current.status)?"Cancel analysis":"Retry analysis"}</button>}
    </div>
    <nav aria-label="Content intelligence views">{sections.map(item=><button aria-current={item===section?"page":undefined} key={item} onClick={()=>setSection(item)}>{item}</button>)}</nav>
    {(error || jobs.error || inventory.error || insights.error || detail.error || config.error || briefs.error) && <Status error={error || jobs.error || inventory.error || insights.error || detail.error || config.error || briefs.error} />}
    {message && <Status>{message}</Status>}
    {report?.summary && <p>{report.summary.pages} pages · {report.summary.overlap} with overlap · {report.summary.exact_pairs} exact duplicate pairs · {report.summary.declining} with fewer clicks in comparable periods · {report.start} to {report.end} · crawl stop condition {report.crawl_coverage}</p>}
    {section==="Inventory" && <>
      {report && !report.run && <Status>Run a content analysis to populate the inventory.</Status>}
      {report?.run && <>
        <div className="date-bar">
          <label>Find page <input value={q} onChange={event=>{setQ(event.target.value);setPage(1);}} /></label>
          <label>Page type <select value={type} onChange={event=>{setType(event.target.value);setPage(1);}}><option value="">All types</option>{report.types.map(name=><option key={name}>{name}</option>)}</select></label>
          <label>Language <select value={language} onChange={event=>{setLanguage(event.target.value);setPage(1);}}><option value="">All languages</option>{report.languages.map(name=><option key={name}>{name}</option>)}</select></label>
          <label>Sort <select value={sort} onChange={event=>{setSort(event.target.value);setPage(1);}}>{["impressions","clicks","ctr","position","words","overlap","inbound","pagerank","url"].map(name=><option key={name}>{name}</option>)}</select></label>
          <a href={apiBase+root+"/export?"+filters}>Export inventory CSV</a>
        </div>
        <div className="table-scroll"><table><thead><tr>{["URL","Type","Language","Title / H1","Words","Crawled","Last observed change","Clicks / impressions","CTR / position","Google / technical","Inbound / PageRank","Overlap"].map(name=><th key={name}>{name}</th>)}</tr></thead><tbody>
          {report.items.map(item=><tr key={item.url}><td><button onClick={()=>setUrl(item.url)}>{item.url}</button></td><td>{item.page_type}</td><td>{item.language}</td><td>{item.title}<br/>{item.main_heading}</td><td>{item.words}</td><td>{item.crawl?.slice(0,10)}</td><td>{item.last_change?.slice(0,10)??"—"}</td><td>{item.metrics.clicks??"—"} / {item.metrics.impressions??"—"}</td><td>{pct(item.metrics.ctr)} / {item.metrics.position?.toFixed(1)??"—"}</td><td>{item.inspection?.status??"Unavailable"} / {item.technical??"Unknown"}</td><td>{item.inbound??"—"} / {item.pagerank?.toFixed(4)??"—"}</td><td>{item.overlap}</td></tr>)}
        </tbody></table></div>
        <div className="date-bar"><button disabled={page===1} onClick={()=>setPage(page-1)}>Previous</button><span>{report.total} matching pages</span><button disabled={page*40>=report.total} onClick={()=>setPage(page+1)}>Next</button></div>
      </>}
    </>}
    {section==="Similarity" && selected && <>
      {relatedUrls.length>0 && <Plot title="Related-page network" click={index=>setUrl(relatedUrls[index]??"")} option={{tooltip:{},series:[{type:"graph",layout:"force",roam:true,data:relatedUrls.map(name=>({name,id:name,symbolSize:14})),links:pairs.slice(0,45).map(item=>({source:item.a,target:item.b,value:item.similarity}))}]}} />}
      <div className="opportunity-charts">
        {relatedUrls.length>0 && <Plot title="Content similarity matrix" click={index=>setUrl(pairs[index]?.a??"")} option={{tooltip:{},xAxis:{type:"category",data:relatedUrls,axisLabel:{show:false}},yAxis:{type:"category",data:relatedUrls,axisLabel:{show:false}},visualMap:{min:0,max:1},series:[{type:"heatmap",data:pairs.slice(0,45).map(item=>[relatedUrls.indexOf(item.a),relatedUrls.indexOf(item.b),item.similarity])}]}} />}
        <Plot title="Word count versus impressions" click={index=>setUrl(points[index]?.url??"")} option={{tooltip:{},xAxis:{type:"value",name:"Words"},yAxis:{type:"value",name:"Impressions"},series:[{type:"scatter",data:points.map(item=>[item.words,item.impressions])}]}} />
        <Plot title="Similarity versus disclosed query overlap" click={index=>setUrl(pairs.filter(item=>item.query_overlap!=null)[index]?.a??"")} option={{tooltip:{},xAxis:{type:"value",name:"Similarity"},yAxis:{type:"value",name:"Query overlap"},series:[{type:"scatter",data:pairs.filter(item=>item.query_overlap!=null).map(item=>[item.similarity,item.query_overlap])}]}} />
        <Plot title="Query relevance versus impressions" click={index=>setUrl(points.filter(item=>item.queries.length)[index]?.url??"")} option={{tooltip:{},xAxis:{type:"value",name:"Relevance"},yAxis:{type:"value",name:"Query impressions"},series:[{type:"scatter",data:points.filter(item=>item.queries.length).map(item=>[item.queries[0].relevance.score,item.queries[0].impressions])}]}} />
        <Plot title="Content relevance versus observed position" click={index=>setUrl(points.filter(item=>item.position!=null&&item.queries.length)[index]?.url??"")} option={{tooltip:{},xAxis:{type:"value",name:"Relevance"},yAxis:{type:"value",name:"Position",inverse:true},series:[{type:"scatter",data:points.filter(item=>item.position!=null&&item.queries.length).map(item=>[item.queries[0].relevance.score,item.position])}]}} />
      </div>
      <ul>{pairs.slice(0,35).map(item=><li key={item.a+item.b}><button onClick={()=>setUrl(item.a)}>{item.a}</button> <button onClick={()=>setUrl(item.b)}>{item.b}</button> {item.kinds.join(", ")} · {pct(item.similarity)}</li>)}</ul>
    </>}
    {section==="Topics" && selected && <>
      {selected.topics.some(topic=>topic.pages.length) && <Plot title="Topic-to-page coverage matrix" click={index=>{
        const row=selected.topics.flatMap(topic=>topic.pages.map(item=>({url:item.url}))).slice(0,150)[index];if(row)setUrl(row.url);
      }} option={{tooltip:{},xAxis:{type:"category",data:[...new Set(selected.topics.flatMap(topic=>topic.pages.map(item=>item.url)))],axisLabel:{show:false}},yAxis:{type:"category",data:selected.topics.map(topic=>topic.name)},visualMap:{min:0,max:1},series:[{type:"heatmap",data:selected.topics.flatMap((topic,index)=>topic.pages.map(item=>[[...new Set(selected.topics.flatMap(t=>t.pages.map(entry=>entry.url)))].indexOf(item.url),index,item.coverage])).slice(0,150)}]}} />}
      {selected.topics.length===0 && <Status>No saved keyword clusters were available for this analysis.</Status>}
      {selected.topics.map(topic=><details key={topic.id}><summary>{topic.name} · {topic.pages.length} related pages</summary><p>Primary {topic.primary||"—"} · Preferred {topic.preferred||"—"}</p><ul>{topic.pages.map(item=><li key={item.url}><button onClick={()=>setUrl(item.url)}>{item.url}</button> · {item.impressions} impressions · {pct(item.coverage)} relevance · {item.queries.join(", ")}<p>{item.headings.join(" · ")}</p></li>)}</ul></details>)}
    </>}
    {section==="Opportunities" && selected && <>
      {selected.opportunities.length>0&&<Plot title="Content opportunities by landing page" click={index=>setUrl(selected.opportunities[index]?.url||"")} option={{tooltip:{},xAxis:{type:"category",data:selected.opportunities.slice(0,18).map(item=>item.url),axisLabel:{show:false}},yAxis:{type:"value",name:"Content priority"},series:[{type:"bar",data:selected.opportunities.slice(0,18).map(item=>item.score)}]}} />}
      <ul>{selected.opportunities.map((item,index)=><li key={item.url+item.kind+index}><button onClick={()=>setUrl(item.url)}>{item.url}</button> · {item.kind} · {item.score}/100 · {item.query}<p>{item.reason}</p></li>)}</ul>
      {!selected.opportunities.length && <Status>No investigations met the configured evidence thresholds.</Status>}
    </>}
    {section==="Settings" && config.data && <form onSubmit={event=>{event.preventDefault();void mutate(()=>request(root+"/settings",{method:"PUT",body:JSON.stringify(JSON.parse(configDraft??show(config.data)))}),"Content settings saved.");}}>
      <label>Content analysis settings<textarea rows={18} value={configDraft??show(config.data)} onChange={event=>setConfigDraft(event.target.value)}/></label>
      <p>Page type rules match URL path substrings. Use classified_urls for an exact manual URL override. retention_days applies to older generated analysis reports, with zero retaining all reports and the newest two always kept.</p><button disabled={busy}>Save content settings</button>
    </form>}
    {section==="Briefs" && <>
      <div><button onClick={()=>setBrief(blankBrief)}>New brief</button>{briefs.data?.map(item=><button key={item.id} onClick={()=>setBrief(item)}>{item.title}</button>)}</div>
      <form className="field-grid" onSubmit={event=>{event.preventDefault();void mutate(async()=>{const saved=await request<{id:string}>(root+"/briefs",{method:"PUT",body:JSON.stringify(brief)});setBrief({...brief,id:saved.id});},"Brief saved.");}}>
        <label>Intended URL <input type="url" value={brief.url} onChange={event=>setBrief({...brief,url:event.target.value})}/></label>
        <label>Topic <input value={brief.title} required onChange={event=>setBrief({...brief,title:event.target.value})}/></label>
        <label>Brief language <select value={briefLanguage} onChange={event=>setBriefLanguage(event.target.value)}><option value="en">English</option><option value="tr">Türkçe</option></select></label>
        <button type="button" disabled={busy} onClick={()=>void mutate(async()=>{const draft=await request<Brief>(root+"/briefs/draft?"+new URLSearchParams({url:brief.url,topic:brief.title,language:briefLanguage}),{method:"POST"});setBrief({...draft,id:brief.id});},"Draft created.")}>Generate local brief</button>
        <label className="wide">Brief text<textarea rows={16} required value={brief.body} onChange={event=>setBrief({...brief,body:event.target.value})}/></label>
        <button disabled={busy}>Save brief</button>{brief.id&&<a href={apiBase+root+"/briefs/"+brief.id+"/export"}>Export Markdown</a>}
      </form>
      {Object.keys(brief.evidence).length>0 && <details className="audit-detail"><summary>Measured evidence</summary><pre>{show(brief.evidence)}</pre></details>}
    </>}
    {url&&<article className="audit-detail"><h3>Page content evidence</h3><p>{url}</p><button onClick={()=>setUrl("")}>Close page evidence</button>
      {openTrends&&<button onClick={()=>openTrends(url)}>Page search trends</button>}
      {openIndexing&&<button onClick={()=>openIndexing(url)}>Google indexing evidence</button>}
      {openAudit&&<button onClick={()=>openAudit(url,detail.data?.crawl)}>Technical audit evidence</button>}
      <button onClick={()=>{setBrief({...blankBrief,url,title:detail.data?.page.title||""});setSection("Briefs");}}>Draft a brief for this page</button>
      {detail.data&&<><p>{detail.data.page.page_type} · {detail.data.page.language} · {detail.data.page.words} words · {detail.data.content?.extraction as string || "Earlier extraction format"}</p>
        <details open><summary>Extracted content and headings</summary><pre>{show({text:detail.data.content?.text,headings:detail.data.content?.heading,intro:detail.data.content?.intro,structuredTypes:detail.data.content?.schema_types})}</pre></details>
        <details><summary>Observed query alignment and associated topics</summary><pre>{show({page:detail.data.page,related:detail.data.related,opportunities:detail.data.opportunities})}</pre></details></>}
    </article>}
  </section>;
}
