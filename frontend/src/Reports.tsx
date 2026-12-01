import { useState } from "react";
import { apiBase,request } from "./api";
import { errorText,Status,useData } from "./data";
import { Plot } from "./Trends";

type Config={name:string;project_id:string|null;kind:string;start:string|null;end:string|null;automatic:boolean; objectives?:Record<string,number>; sections?:string[]};
type Definition={id:string;name:string;config:Config};
type Job={id:string;status:string;progress:number;parameters:{title:string;start:string;end:string};error?:string};
type ProjectReport={id:string;name:string;property:string;freshness?:string;organic:{coverage:{days:number;requested:number};metrics:Record<string,number>;context:{end:string;metrics:Record<string,number>}[];comparison:unknown;effects:unknown};priorities:{target:string;family:string;findings:{reason:string}[]}[];technical?:unknown;indexing?:unknown;content?:unknown;optimization?:unknown;topics?:unknown;activity?:unknown;configuration?:unknown;keyword_trends?:unknown;page_trends?:unknown;group_trends?:unknown;year_ago?:unknown;opportunities?:unknown;objectives?:unknown;detailed_windows?:unknown};
type Report={title:string;created:string;start:string;end:string;prior:string;prior_end:string;limitations:string[];projects:ProjectReport[]};
const kinds=["weekly","monthly","custom","technical","indexing","content","optimization"];
const blank:Config={name:"",project_id:null,kind:"weekly",start:null,end:null,automatic:false};
const fmt=(value:number|undefined)=>value==null?"Unavailable":new Intl.NumberFormat(undefined,{maximumFractionDigits:2}).format(value);
export default function Reports({projects,project,initialJob=""}:{projects:{id:string;name:string}[];project?:string;initialJob?:string}){
 const [draft,setDraft]=useState({...blank,project_id:project||null});
 const [definition,setDefinition]=useState("");
 const [job,setJob]=useState(initialJob);
 const [artifactTask,setArtifactTask]=useState("");
 const [error,setError]=useState("");
 const [message,setMessage]=useState("");
 const [busy,setBusy]=useState(false);
 const definitions=useData<Definition[]>("/reports/definitions");
 const jobs=useData<Job[]>("/reports/jobs",3000);
 const report=useData<Job&{result?:Report}>(job?"/reports/jobs/"+job:undefined,job?2500:0);
 async function perform(work:()=>Promise<unknown>,text:string){
   setBusy(true);setError("");setMessage("");
   try{await work();definitions.refresh();jobs.refresh();setMessage(text);}
   catch(err){setError(errorText(err));}
   finally{setBusy(false);}
 }
 const artifacts=useData<{id:string;format:string;size:number;created_at:string}[]>(report.data?.status==="completed"?"/reports/jobs/"+job+"/artifacts":undefined,3500);
 const artifactStatus=useData<{status:string;error?:string}>(artifactTask?"/reports/artifacts/tasks/"+artifactTask:undefined,2500);
 const data=report.data?.result;
 return <section className="intelligence-stack"><h2>SEO Reports</h2>
 <p>Saved reports retain their evidence and dates. Portfolio reports show each Search Console property separately.</p>
 {(error||definitions.error||jobs.error||report.error||report.data?.error)&&<Status error={error||definitions.error||jobs.error||report.error||report.data?.error}/>}
 {message&&<Status>{message}</Status>}
 <form className="field-grid" onSubmit={event=>{event.preventDefault();void perform(async()=>{const result=await request<Definition>("/reports/definitions"+(definition?"?definition_id="+definition:""),{method:"PUT",body:JSON.stringify(draft)});setDefinition(result.id);},"Report definition saved.");}}>
  <label>Saved definition <select value={definition} onChange={event=>{const id=event.target.value;setDefinition(id);setDraft(definitions.data?.find(item=>item.id===id)?.config||{...blank,project_id:project||null});}}>
    <option value="">New definition</option>{definitions.data?.map(item=><option key={item.id} value={item.id}>{item.name}</option>)}
  </select></label>
  <label>Name <input required maxLength={120} value={draft.name} onChange={event=>setDraft({...draft,name:event.target.value})}/></label>
  <label>Website <select value={draft.project_id||""} onChange={event=>setDraft({...draft,project_id:event.target.value||null})}><option value="">Portfolio</option>{projects.map(item=><option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
  <label>Report type <select value={draft.kind} onChange={event=>setDraft({...draft,kind:event.target.value,automatic:false})}>{kinds.map(kind=><option key={kind}>{kind}</option>)}</select></label>
  <label>Start date <input type="date" required={draft.kind==="custom"} value={draft.start||""} onChange={event=>setDraft({...draft,start:event.target.value||null,automatic:false})}/></label>
  <label>End date <input type="date" required={draft.kind==="custom"} value={draft.end||""} onChange={event=>setDraft({...draft,end:event.target.value||null,automatic:false})}/></label>
  {["weekly","monthly"].includes(draft.kind)&&!draft.start&&!draft.end&&<label><input type="checkbox" checked={draft.automatic} onChange={event=>setDraft({...draft,automatic:event.target.checked})}/> Generate automatically after the period finalizes</label>}
  {draft.kind==="monthly"&&<fieldset className="wide"><legend>Monthly objectives</legend>
   {["clicks","impressions","ctr","position"].map(name=><label key={name}>{name==="ctr"?"CTR target as a fraction":name+" target"} <input type="number" min={0} step="any" value={draft.objectives?.[name]??""} onChange={event=>{const objectives={...draft.objectives};if(event.target.value) objectives[name]=Number(event.target.value);else delete objectives[name];setDraft({...draft,objectives});}}/></label>)}
  </fieldset>}
  <fieldset className="wide"><legend>Report sections</legend>{["technical","indexing","content","optimization","trends","activity"].map(section=>{
    const all=["technical","indexing","content","optimization","trends","activity"];const enabled=draft.sections??all;
    return <label key={section}><input type="checkbox" checked={enabled.includes(section)} onChange={event=>setDraft({...draft,sections:event.target.checked?[...enabled,section]:enabled.filter(item=>item!==section)})}/>{section}</label>;
  })}</fieldset>
  <button type="button" disabled={!definition||busy} onClick={()=>void perform(async()=>{const created=await request<Definition>("/reports/definitions/"+definition+"/clone",{method:"POST"});setDefinition(created.id);setDraft(created.config);},"Template copied.")}>Copy as template</button>
  <button disabled={busy}>Save definition</button>
  <button type="button" disabled={busy||!definition} onClick={()=>void perform(async()=>{const result=await request<{id:string}>("/reports/definitions/"+definition+"/generate",{method:"POST"});setJob(result.id);},"Report queued in the local worker.")}>Generate saved report</button>
 </form>
 <label>Report history <select value={job} onChange={event=>setJob(event.target.value)}><option value="">Choose a report</option>
  {job&&!jobs.data?.some(item=>item.id===job)&&<option value={job}>Current report</option>}
  {jobs.data?.map(item=><option key={item.id} value={item.id}>{item.parameters.title} · {item.parameters.end} · {item.status}</option>)}</select></label>
 {report.data&&<div className="date-bar"><p role="status">{report.data.status} · {report.data.progress}%</p>
  {["queued","running","cancelled","failed"].includes(report.data.status)&&<button onClick={()=>void perform(async()=>{
    const running=["queued","running"].includes(report.data!.status);
    await request("/reports/jobs/"+job+"/"+(running?"cancel":"retry"),{method:"POST"});report.refresh();
  },"Report job updated.")}>{["queued","running"].includes(report.data.status)?"Cancel report":"Retry report"}</button>}
 </div>}
 {data&&<>
  <h3>{data.title}</h3><p>Generated {data.created.slice(0,16).replace("T"," ")} UTC · {data.start} to {data.end} · Comparison {data.prior} to {data.prior_end}</p>
  <nav aria-label="Report exports">{["markdown","csv","json"].map(format=><a key={format} href={apiBase+"/reports/jobs/"+job+"/export?format="+format}>Download {format.toUpperCase()} </a>)}</nav>
  <div className="date-bar">{["interactive","printable","pdf","xlsx"].map(format=><button key={format} disabled={busy} onClick={()=>void perform(async()=>{const task=await request<{id:string}>("/reports/jobs/"+job+"/artifacts/"+format,{method:"POST"});setArtifactTask(task.id);},"Artifact generation queued.")}>Generate {format.toUpperCase()}</button>)}</div>
  {artifactStatus.data&&<Status error={artifactStatus.data.error}>Artifact {artifactStatus.data.status}</Status>}
  {artifacts.data?.length ? <ul>{artifacts.data.map(item=><li key={item.id}>
    <a target={item.format==="interactive"?"_blank":undefined} rel="noreferrer" href={apiBase+"/reports/artifacts/"+item.id}>{item.format.toUpperCase()} · {item.created_at.slice(0,19)} · {item.size} bytes</a>
    <button onClick={()=>{if(window.confirm("Delete this generated artifact? The saved report will remain."))void perform(async()=>{await request("/reports/artifacts/"+item.id+"?confirm=true",{method:"DELETE"});artifacts.refresh();},"Artifact deleted.");}}>Delete artifact</button>
  </li>)}</ul>:null}
  {data.projects.map(item=><article key={item.id} className="audit-detail"><h4>{item.name}</h4><p>{item.property} · {item.organic.coverage.days}/{item.organic.coverage.requested} covered days · Last fetched {item.freshness?.slice(0,16)||"unavailable"}</p>
    <p>{["clicks","impressions","ctr","position"].map(name=>name+" "+fmt(name==="ctr"&&item.organic.metrics[name]!=null?item.organic.metrics[name]*100:item.organic.metrics[name])+(name==="ctr"&&item.organic.metrics[name]!=null?"%":"")).join(" · ")}</p>
    {item.organic.context.some(period=>period.metrics.clicks!=null)&&<Plot title="Four-week click context" option={{tooltip:{trigger:"axis"},xAxis:{type:"category",data:item.organic.context.map(period=>period.end)},yAxis:{type:"value"},series:[{type:"line",data:item.organic.context.map(period=>period.metrics.clicks??null)}]}}/>}
    <h5>Recommended work</h5><ul>{item.priorities.map(priority=><li key={priority.target+priority.family}>{priority.target} · {priority.findings[0]?.reason}</li>)}</ul>
    {Object.entries({"Organic comparison":{comparison:item.organic.comparison,clickDecomposition:item.organic.effects},"Technical audit":item.technical,"Google indexing":item.indexing,"Content intelligence":item.content,"Topic performance":item.topics,"Optimization actions":item.optimization,"Keyword trends":item.keyword_trends,"Page trends":item.page_trends,"Keyword group trends":item.group_trends,"Prior year":item.year_ago,"Search opportunities":item.opportunities,"Recent activity":item.activity,"Analytical configuration":item.configuration,"Monthly objectives":item.objectives,"Detailed comparison dates":item.detailed_windows}).filter(([,value])=>value!=null).map(([name,value])=><details key={name}><summary>{name}</summary><pre>{JSON.stringify(value,null,2)}</pre></details>)}
  </article>)}
  <h4>Evidence limitations</h4><ul>{data.limitations.map(line=><li key={line}>{line}</li>)}</ul>
 </>}
 </section>;
}
