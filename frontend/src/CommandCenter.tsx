import { useState } from "react";
import { request } from "./api";
import { errorText,Status,useData } from "./data";
import { Plot } from "./Trends";

type Finding={source:string;reason:string;quality:string;priority?:string|number;evidence?:unknown};
type Priority={id:string;project:string;website:string;target:string;family:string;sources:string[];status:string;notes:string;impressions?:number;important?:boolean;detected?:string;findings:Finding[]};
type Card={id:string;name:string;domain:string;property:string;period:string[];performance:{period:{clicks?:number;impressions?:number;ctr?:number;position?:number};deltas?:{clicks?:number;impressions?:number}};crawl?:string;inspection?:string;sync?:string;shortlist:Priority[];trend:{date:string;clicks:number}[];content_investigations:Record<string,number>;pending_actions:number;workers:Record<string,{status:string}>};
type Event={project:string;at:string;category:string;summary:string;target?:string};
const fmt=(n?:number)=>n==null?"Unavailable":new Intl.NumberFormat(undefined,{maximumFractionDigits:2}).format(n);

export default function CommandCenter({project,open,select,record}:{project?:string;open:(module:string,target:string)=>void;select:(project:string)=>void;record:(target:string)=>void}){
 const [view,setView]=useState("Summary");
 const [category,setCategory]=useState("");
 const [since,setSince]=useState(false);
 const [reviewed,setReviewed]=useState(false);
 const [selection,setSelection]=useState<Priority>();
 const [status,setStatus]=useState("Acknowledged");
 const [notes,setNotes]=useState("");
 const [days,setDays]=useState(7);
 const [shortlist,setShortlist]=useState(7);
 const [message,setMessage]=useState("");
 const [error,setError]=useState("");
 const [previous]=useState(()=>localStorage.getItem("seo-command-reviewed")||"");
 const scope:Record<string,string>=project?{project_id:project}:{};
 const cards=useData<Card[]>("/command?"+new URLSearchParams(scope));
 const queue=useData<Priority[]>(view==="Today's priorities"?"/command/priorities?"+new URLSearchParams({...scope,reviewed:String(reviewed)}):undefined);
 const activity=useData<Event[]>(view==="Recent activity"?"/command/activity?"+new URLSearchParams({...scope,category,since:since?previous:""}):undefined);
 async function change(work:()=>Promise<unknown>,text:string){
   setError("");setMessage("");
   try{await work();cards.refresh();queue.refresh();setMessage(text);}catch(err){setError(errorText(err));}
 }
 function see(item:Priority){setSelection(item);setStatus(item.status==="Open"?"Acknowledged":item.status);setNotes(item.notes);}
 function action(item:Priority,module:string){
   if(item.project!==project)select(item.project);
   if(module==="Record action")record(item.target);else open(module,item.target);
 }
 return <section className="intelligence-stack">
   <h2>SEO Command Center</h2>
   <nav aria-label="Command center views">{["Summary","Today's priorities","Recent activity"].map(name=><button key={name} aria-current={name===view?"page":undefined} onClick={()=>{setView(name);setSelection(undefined);}}>{name}</button>)}</nav>
   {(error||cards.error||queue.error||activity.error)&&<Status error={error||cards.error||queue.error||activity.error}/>}
   {message&&<Status>{message}</Status>}
   {view==="Summary"&&cards.data?.map(card=><article key={card.id} className="audit-detail">
     <h3>{card.name}</h3><p>{card.property} · {card.period.join(" to ")}</p>
     <div className="date-bar"><span>Clicks {fmt(card.performance.period.clicks)}</span><span>Impressions {fmt(card.performance.period.impressions)}</span>
       <span>CTR {card.performance.period.ctr==null?"Unavailable":fmt(card.performance.period.ctr*100)+"%"}</span><span>Observed position {fmt(card.performance.period.position)}</span></div>
     {card.performance.deltas&&<p>Observed click change {fmt(card.performance.deltas.clicks)} · Impression change {fmt(card.performance.deltas.impressions)}</p>}
     {!!card.trend?.length&&<Plot title={card.name+" weekly clicks"} option={{tooltip:{trigger:"axis"},xAxis:{type:"category",data:card.trend.map(point=>point.date)},yAxis:{type:"value"},series:[{type:"line",data:card.trend.map(point=>point.clicks)}]}}/>}
     <p>{card.pending_actions??0} active optimization actions · {Object.values(card.content_investigations||{}).reduce((a,b)=>a+b,0)} content investigations in the saved report</p>
     <p>Last sync {card.sync?.slice(0,16)||"unavailable"} · Crawl {card.crawl?.slice(0,10)||"unavailable"} · Inspection {card.inspection?.slice(0,10)||"unavailable"}</p>
     <p>{Object.entries(card.workers).map(([name,worker])=>name.replaceAll("_"," ")+" "+worker.status).join(" · ")}</p>
     {card.id!==project&&<button onClick={()=>select(card.id)}>Open {card.name} overview</button>}
     <ul>{card.shortlist.map(item=><li key={item.id}><button onClick={()=>see(item)}>{item.family}</button> · {item.target}</li>)}</ul>
     {!card.shortlist.length&&<p>No active priorities qualified for this shortlist.</p>}
     {project===card.id&&<form className="date-bar" onSubmit={event=>{event.preventDefault();void change(()=>request("/command/projects/"+card.id+"/settings",{method:"PUT",body:JSON.stringify({shortlist})}),"Shortlist preference saved.");}}>
       <label>Shortlist size <input type="number" min={3} max={15} value={shortlist} onChange={event=>setShortlist(Number(event.target.value))}/></label><button>Save shortlist size</button>
     </form>}
   </article>)}
   {view==="Today's priorities"&&<>
     <label><input type="checkbox" checked={reviewed} onChange={event=>setReviewed(event.target.checked)}/> Include reviewed priorities</label>
     <div className="table-scroll"><table><thead><tr>{["Website","Priority","Target","Source","Status","Detected"].map(name=><th key={name}>{name}</th>)}</tr></thead><tbody>
      {queue.data?.map(item=><tr key={item.project+item.id}><td>{item.website}</td><td><button onClick={()=>see(item)}>{item.family}</button></td><td>{item.target}</td><td>{item.sources.join(", ")}</td><td>{item.status}</td><td>{item.detected?.slice(0,10)||"—"}</td></tr>)}
     </tbody></table></div>
   </>}
   {view==="Recent activity"&&<>
     <label>Activity category <select value={category} onChange={event=>setCategory(event.target.value)}><option value="">All categories</option>{["Synchronization","Site Audit","Indexing","Change History","Optimization Actions","Background jobs","Opportunities","Reports"].map(name=><option key={name}>{name}</option>)}</select></label>
     {previous&&<label><input type="checkbox" checked={since} onChange={event=>setSince(event.target.checked)}/> Since my last review</label>}
     <button onClick={()=>{localStorage.setItem("seo-command-reviewed",new Date().toISOString());setMessage("Current activity marked as reviewed.");}}>Mark activity reviewed</button>
     <ul>{activity.data?.map((item,index)=><li key={index}>{item.at.slice(0,16).replace("T"," ")} · {cards.data?.find(card=>card.id===item.project)?.name||item.project} · {item.category} · {item.summary} {item.target&&<button onClick={()=>{if(project!==item.project)select(item.project);open(item.category,item.target!);}}>{item.target}</button>}</li>)}</ul>
   </>}
   {selection&&<article className="audit-detail">
     <h3>{selection.family}</h3><p>{selection.website} · {selection.target}</p>{Boolean(selection.impressions)&&<p>{fmt(selection.impressions)} disclosed page impressions over 28 finalized days{selection.important&&" · Preferred landing page"}</p>}
     {selection.findings.map((finding,index)=><details key={index} open={index===0}><summary>{finding.source} · {finding.reason}</summary>
       <p>{finding.quality}{finding.priority!=null&&" · Source priority "+finding.priority}</p>
       <button onClick={()=>action(selection,finding.source)}>Open source evidence</button><pre>{JSON.stringify(finding.evidence,null,2)}</pre>
     </details>)}
     <button onClick={()=>action(selection,"Record action")}>Record optimization action</button>
     <form onSubmit={event=>{event.preventDefault();void change(()=>request("/command/projects/"+selection.project+"/priorities/"+selection.id,{method:"PUT",body:JSON.stringify({status,notes,days})}),"Priority decision saved.");}}>
       <label>Decision <select value={status} onChange={event=>setStatus(event.target.value)}>{["Open","Acknowledged","Deferred","Dismissed","Planned"].map(item=><option key={item}>{item}</option>)}</select></label>
       {status==="Deferred"&&<label>Defer days <input type="number" min={1} max={90} value={days} onChange={event=>setDays(Number(event.target.value))}/></label>}
       <label>Notes <input maxLength={3000} value={notes} onChange={event=>setNotes(event.target.value)}/></label><button>Save decision</button>
     </form>
   </article>}
 </section>;
}
