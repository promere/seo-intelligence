import { useEffect, useState } from "react";
import { request } from "./api";
import { errorText,Status,useData } from "./data";
import { Workflow } from "./Opportunities";
import { Plot } from "./Trends";

type State={status:string;planned:string;implemented:string;evaluation_date:string;delay:number;notes:string;scope:string;topic_or_group:string;related:string[]};
type Action={id:string;target:string;target_type:"page"|"keyword";category:string;action_date:string;description:string;expected_outcome:string;follow_up_date?:string};
type Evaluation={job_id:string;outcome:string;notes:string;created_at:string};
type Row={action:Action;state?:State;outcome?:Evaluation};
type Metric={current:number|null;previous:number|null;change:number|null;reliable:boolean};
type Trend={coverage:{days:number;requested:number;complete:boolean};comparison_coverage:{days:number;requested:number;complete:boolean};findings:{metrics:Record<string,Metric>;effects?:unknown}[]};
type Result={windows:Record<string,string>;target:Trend;property:Trend;changes:unknown;keywords:unknown;interpretation:string};
const statuses=["Proposed","Planned","In progress","Implemented","Awaiting observations","Ready for evaluation","Evaluated","Abandoned"];
const outcomes=["Positive outcome","Negative outcome","Mixed outcome","No meaningful observed change","Insufficient data","Further observation required"];
const empty:State={status:"Proposed",planned:"",implemented:"",evaluation_date:"",delay:2,notes:"",scope:"",topic_or_group:"",related:[]};
const number=(value:number|null|undefined)=>value==null?"—":Number(value.toFixed(3)).toString();

export default function Optimization({path,initial="",initialAction="",openContent}:{path:string;initial?:string;initialAction?:string;openContent?:(url:string)=>void}){
 const root=path+"/evaluation";
 const [target,setTarget]=useState(initial);
 const [targetType,setTargetType]=useState<"page"|"keyword">("page");
 const [selected,setSelected]=useState<Row>();
 const [draft,setDraft]=useState<State>(empty);
 const [days,setDays]=useState(28);
 const [job,setJob]=useState("");
 const [outcome,setOutcome]=useState(outcomes[0]);
 const [notes,setNotes]=useState("");
 const [error,setError]=useState("");
 const [notice,setNotice]=useState("");
 const [busy,setBusy]=useState(false);
 const dashboard=useData<{items:Row[];statuses:Record<string,number>;categories:Record<string,number>;outcomes:Record<string,number>}>(root);
 const history=useData<{jobs:{id:string;status:string;created_at:string}[];conclusions:Evaluation[]}>(selected?root+"/"+selected.action.id+"/history":undefined);
 const queued=useData<{status:string;progress:number;result?:Result;error?:string}>(job?path+"/trends/jobs/"+job:undefined,job?2500:0);
 const changes=useData<{items:{id:string;url:string;evidence:{label:string}}[]}>(selected?.action.target_type==="page"?path+"/changes?"+new URLSearchParams({url:selected.action.target}):undefined);
 const topics=useData<{id:string;name:string}[]>(draft.scope==="topic"?path+"/topics/clusters":undefined);
 useEffect(()=>{if(initialAction){const found=dashboard.data?.items.find(row=>row.action.id===initialAction);if(found){setSelected(found);setDraft(found.state?{...empty,...found.state}:empty);}}},[initialAction,dashboard.data]);
 const result=queued.data?.result;
 const measured=result?.target.findings[0]?.metrics;
 async function act(work:()=>Promise<unknown>,message:string){
  setError("");setNotice("");setBusy(true);
  try{await work();dashboard.refresh();history.refresh();setNotice(message);}
  catch(err){setError(errorText(err));}
  finally{setBusy(false);}
 }
 return <section className="intelligence-stack">
  <h2>Optimization Actions</h2>
  <p>Compare observed performance around recorded work. Changes can reflect demand, seasonality, search systems, concurrent edits, and query mix.</p>
  {(error||dashboard.error||history.error||queued.error||queued.data?.error)&&<Status error={error||dashboard.error||history.error||queued.error||queued.data?.error}/>}
  {notice&&<Status>{notice}</Status>}
  <details open={!!initial}><summary>Record an action</summary>
   <label>Target type <select value={targetType} onChange={event=>setTargetType(event.target.value as "page"|"keyword")}><option value="page">Page</option><option value="keyword">Keyword</option></select></label>
   <label>Action target <input value={target} onChange={event=>setTarget(event.target.value)}/></label>
   {target.trim()&&<Workflow endpoint={path+"/opportunities"} target={{target_type:targetType,target:target.trim()}} reload={dashboard.refresh} actionsOnly/>}
  </details>
  {dashboard.data&&<>
   <p>{Object.entries(dashboard.data.statuses).map(([name,total])=>name+" "+total).join(" · ")||"No recorded actions."}</p>
   {dashboard.data.items.length>0&&<div className="opportunity-charts">
    {dashboard.data.items.some(row=>row.state?.implemented)&&<Plot title="Implementation timeline" click={index=>{
      const row=dashboard.data?.items.filter(item=>item.state?.implemented)[index];if(row){setSelected(row);setDraft(row.state?{...empty,...row.state}:empty);setJob("");}
    }} option={{tooltip:{},xAxis:{type:"time"},yAxis:{type:"category",data:["Implemented"]},series:[{type:"scatter",data:dashboard.data.items.filter(row=>row.state?.implemented).map(row=>[row.state!.implemented,"Implemented"])}]}} />}
    {dashboard.data.items.some(row=>row.outcome)&&<Plot title="Evaluation timeline" click={index=>{
      const row=dashboard.data?.items.filter(item=>item.outcome)[index];if(row){setSelected(row);setDraft(row.state?{...empty,...row.state}:empty);setJob(row.outcome!.job_id);}
    }} option={{tooltip:{},xAxis:{type:"time"},yAxis:{type:"category",data:outcomes},series:[{type:"scatter",data:dashboard.data.items.filter(row=>row.outcome).map(row=>[row.outcome!.created_at,row.outcome!.outcome])}]}} />}<Plot title="Actions by category" option={{tooltip:{},series:[{type:"pie",data:Object.entries(dashboard.data.categories).map(([name,value])=>({name,value}))}]}} />
    <Plot title="Evaluation outcomes" option={{tooltip:{},series:[{type:"pie",data:Object.entries(dashboard.data.outcomes).map(([name,value])=>({name,value}))}]}} /></div>}
   <div className="table-scroll"><table><thead><tr>{["Date","Action","Target","Lifecycle","Outcome"].map(name=><th key={name}>{name}</th>)}</tr></thead><tbody>
    {dashboard.data.items.map(row=><tr key={row.action.id}><td>{row.action.action_date}</td><td><button onClick={()=>{setSelected(row);setDraft(row.state?{...empty,...row.state}:empty);setJob("");}}>{row.action.category}</button></td><td>{row.action.target}</td><td>{row.state?.status||"Unclassified legacy action"}</td><td>{row.outcome?.outcome||"—"}</td></tr>)}
   </tbody></table></div>
  </>}
  {selected&&<article className="audit-detail"><h3>{selected.action.category}</h3><p>{selected.action.description}</p><p>{selected.action.expected_outcome}</p>
   {openContent&&selected.action.target_type==="page"&&<button onClick={()=>openContent(selected.action.target)}>Open page investigation</button>}
   <form className="field-grid" onSubmit={event=>{event.preventDefault();void act(()=>request(root+"/"+selected.action.id,{method:"PUT",body:JSON.stringify({...draft,scope:draft.scope||null,planned:draft.planned||null,implemented:draft.implemented||null,evaluation_date:draft.evaluation_date||null})}),"Lifecycle saved.");}}>
    <label>Lifecycle status <select value={draft.status} onChange={event=>setDraft({...draft,status:event.target.value})}>{statuses.map(value=><option key={value}>{value}</option>)}</select></label>
    {(["planned","implemented","evaluation_date"] as const).map(field=><label key={field}>{field.replaceAll("_"," ")} <input type="date" value={draft[field]||""} onChange={event=>setDraft({...draft,[field]:event.target.value})}/></label>)}
    <label>Observation delay in days <input type="number" min={0} max={90} value={draft.delay} onChange={event=>setDraft({...draft,delay:Number(event.target.value)})}/></label>
    <label>Evaluation target <select value={draft.scope||""} onChange={event=>setDraft({...draft,scope:event.target.value})}><option value="">Recorded action target</option><option value="group">Keyword group</option><option value="topic">Keyword cluster</option></select></label>
    {draft.scope==="group"&&<label>Keyword group name <input value={draft.topic_or_group} onChange={event=>setDraft({...draft,topic_or_group:event.target.value})}/></label>}
    {draft.scope==="topic"&&<label>Keyword cluster <select value={draft.topic_or_group} onChange={event=>setDraft({...draft,topic_or_group:event.target.value})}><option value="">Choose topic</option>{Array.isArray(topics.data)&&topics.data.map(item=><option key={item.id} value={item.id}>{item.name}</option>)}</select></label>}
    <label>Notes and related evidence <textarea value={draft.notes} onChange={event=>setDraft({...draft,notes:event.target.value})}/></label>
    <label>Related website changes <select multiple value={draft.related} onChange={event=>setDraft({...draft,related:Array.from(event.currentTarget.selectedOptions,option=>option.value)})}>{changes.data?.items.map(item=><option key={item.id} value={item.id}>{item.evidence.label}</option>)}</select></label>
    <button disabled={busy}>Save lifecycle</button>
   </form>
   <div className="date-bar">
    {[7,14,28,56].map(value=><button key={value} onClick={()=>setDays(value)}>{value} days</button>)}
    <label>Equal-duration window days <input type="number" min={2} max={90} value={days} onChange={event=>setDays(Number(event.target.value))}/></label>
    <button disabled={busy} onClick={()=>void act(async()=>{const queued=await request<{id:string}>(root+"/"+selected.action.id+"/jobs",{method:"POST",body:JSON.stringify({days})});setJob(queued.id);},"Evaluation queued.")}>Evaluate action</button>
    <select aria-label="Saved evaluations" value={job} onChange={event=>setJob(event.target.value)}><option value="">Choose evaluation</option>{job&&!history.data?.jobs.some(item=>item.id===job)&&<option value={job}>Current evaluation</option>}{history.data?.jobs.map(item=><option key={item.id} value={item.id}>{item.created_at.slice(0,16)} · {item.status}</option>)}</select>
   </div>
   {queued.data&&<p role="status">{queued.data.status} · {queued.data.progress}%</p>}
   {result&&<><p>Before {result.windows.compare_start} through {result.windows.compare_end}. After {result.windows.start} through {result.windows.end}.</p>
    <p>Target coverage {result.target.comparison_coverage.days}/{result.target.comparison_coverage.requested} before · {result.target.coverage.days}/{result.target.coverage.requested} after.</p>
    <div className="table-scroll"><table><thead><tr>{["Metric","Before","After","Observed change","Property change"].map(name=><th key={name}>{name}</th>)}</tr></thead><tbody>
     {Object.entries(measured||{}).map(([name,metric])=><tr key={name}><td>{name}</td><td>{result.target.comparison_coverage.complete?number(metric.previous):"—"}</td><td>{result.target.coverage.complete?number(metric.current):"—"}</td><td>{metric.reliable?number(metric.change):"Insufficient data"}</td><td>{number(result.property.findings[0]?.metrics[name]?.change)}</td></tr>)}
    </tbody></table></div>
    {measured&&<div className="opportunity-charts">{["clicks","ctr"].filter(name=>measured[name]?.reliable).map(name=><Plot key={name} title={"Before and after "+name} option={{tooltip:{},xAxis:{type:"category",data:["Before","After"]},yAxis:{type:"value"},series:[{type:"bar",data:[measured[name]?.previous,measured[name]?.current]}]}}/>)}</div>}
    {Boolean(measured?.clicks?.reliable || measured?.ctr?.reliable) && <Plot title="Observed click and CTR changes" option={{tooltip:{},xAxis:{type:"category",data:["Clicks","CTR percentage points"]},yAxis:[{type:"value"},{type:"value"}],series:[{type:"bar",data:[measured?.clicks?.change,null]},{type:"bar",yAxisIndex:1,data:[null,measured?.ctr?.change==null?null:measured.ctr.change*100]}]}} />}
    <p>{result.interpretation}</p><details><summary>Click decomposition and underlying evidence</summary><pre>{JSON.stringify({effects:result.target.findings[0]?.effects,changes:result.changes,keywords:result.keywords},null,2)}</pre></details>
    <form onSubmit={event=>{event.preventDefault();void act(()=>request(root+"/"+selected.action.id+"/conclusions",{method:"POST",body:JSON.stringify({job_id:job,outcome,notes})}),"Conclusion saved.");}}>
     <label>Your conclusion <select value={outcome} onChange={event=>setOutcome(event.target.value)}>{outcomes.map(value=><option key={value}>{value}</option>)}</select></label>
     <label>Evaluation notes <input value={notes} onChange={event=>setNotes(event.target.value)}/></label><button disabled={busy}>Save conclusion</button>
    </form>
   </>}
   {Boolean(history.data?.conclusions.length)&&<details><summary>Conclusion history</summary><ul>{history.data?.conclusions.map((item,index)=><li key={index}>{item.created_at.slice(0,10)} · {item.outcome} · {item.notes}</li>)}</ul></details>}
  </article>}
 </section>;
}
