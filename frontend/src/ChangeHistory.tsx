import { useState } from "react";
import { pacificToday,request } from "./api";
import { errorText,Status,useData } from "./data";

type Change={id:string;url:string;category:string;severity:string;observed_at:string;status:string;notes:string;action_id?:string;evidence:{label:string;source:string;page_type?:string;language?:string;version?:{before:string;after:string}}};
type Version={run:string;at:string;http:number;state:string};
export default function ChangeHistory({path,initial="",openContent}:{path:string;initial?:string;openContent?:(url:string)=>void}){
 const root=path+"/changes";
 const [url,setUrl]=useState(initial);
 const [page,setPage]=useState(1);
 const [filters,setFilters]=useState({category:"",severity:"",status:"",start:"",end:"",language:"",page_type:"",action_id:""});
 const [versionUrl,setVersionUrl]=useState(initial);
 const [before,setBefore]=useState("");
 const [after,setAfter]=useState("");
 const [manual,setManual]=useState({url:"",description:"",date:pacificToday()});
 const [choice,setChoice]=useState<Change>();
 const [job,setJob]=useState("");
 const [error,setError]=useState("");
 const [notice,setNotice]=useState("");
 const params=new URLSearchParams(Object.entries({...filters,url,page:String(page)}).filter(([,value])=>value));
 const timeline=useData<{items:Change[];categories:Record<string,number>;pages_changed:number;total:number}>(root+"?"+params,job?3500:0);
 const state=useData<{status:string;progress:number;error?:string}>(job?path+"/trends/jobs/"+job:undefined,2500);
 const versions=useData<Version[]>(versionUrl?root+"/versions?"+new URLSearchParams({url:versionUrl}):undefined);
 const diff=useData<{before:unknown;after:unknown;text_diff:string[]|null;changes:unknown;comparable:boolean}>(versionUrl&&before&&after?root+"/compare?"+new URLSearchParams({url:versionUrl,before,after}):undefined);
 const actions=useData<{id:string;category:string;target:string}[]>(path+"/opportunities/actions");
 async function change(work:()=>Promise<unknown>,message:string){
   setError("");setNotice("");
   try{await work();timeline.refresh();setNotice(message);}catch(err){setError(errorText(err));}
 }
 function inspect(row:Change){
   setChoice(row);setVersionUrl(row.url);setBefore(row.evidence.version?.before||"");setAfter(row.evidence.version?.after||"");
 }
 return <section className="intelligence-stack">
  <h2>Website Change History</h2>
  <p>Only explicit observations enter this timeline. A URL missing from a partial crawl is not evidence of deletion.</p>
  <button onClick={()=>void change(async()=>{const result=await request<{id:string}>(root+"/refresh",{method:"POST"});setJob(result.id);},"Change detection queued.")}>Detect changes in saved evidence</button>
  {state.data&&<p role="status">{state.data.status} · {state.data.progress}%</p>}
  {(error||timeline.error||versions.error||diff.error||state.data?.error)&&<Status error={error||timeline.error||versions.error||diff.error||state.data?.error}/>}
  {notice&&<Status>{notice}</Status>}
  <div className="date-bar"><label>Filter URL <input value={url} onChange={event=>{setUrl(event.target.value);setPage(1);}}/></label>
   {Object.entries(filters).map(([key,value])=><label key={key}>{key.replaceAll("_"," ")} <input type={["start","end"].includes(key)?"date":"text"} value={value} placeholder={key==="action_id"?"Action ID":undefined} onChange={event=>{setFilters({...filters,[key]:event.target.value});setPage(1);}}/></label>)}
  </div>
  <details><summary>Record a website change</summary><form onSubmit={event=>{event.preventDefault();void change(()=>request(root+"/manual",{method:"POST",body:JSON.stringify(manual)}),"Manual observation recorded.");}}>
   <label>URL <input type="url" required value={manual.url} onChange={event=>setManual({...manual,url:event.target.value})}/></label>
   <label>Observation date <input type="date" required value={manual.date} onChange={event=>setManual({...manual,date:event.target.value})}/></label>
   <label>Description <input required value={manual.description} onChange={event=>setManual({...manual,description:event.target.value})}/></label>
   <button>Save observation</button>
  </form></details>
  {timeline.data&&<><p>{timeline.data.total} changes across {timeline.data.pages_changed} pages · {Object.entries(timeline.data.categories).map(([name,total])=>name+" "+total).join(" · ")}</p>
   <div className="table-scroll"><table><thead><tr>{["Date","URL","Observation","Source","Severity","Review"].map(name=><th key={name}>{name}</th>)}</tr></thead><tbody>
    {timeline.data.items.map(item=><tr key={item.id}><td>{item.observed_at.slice(0,10)}</td><td><button onClick={()=>inspect(item)}>{item.url}</button></td><td>{item.evidence.label}</td><td>{item.evidence.source}</td><td>{item.severity}</td><td>{item.status}</td></tr>)}
   </tbody></table></div>
   <div className="date-bar"><button disabled={page===1} onClick={()=>setPage(page-1)}>Previous changes</button><button disabled={page*50>=timeline.data.total} onClick={()=>setPage(page+1)}>Next changes</button></div>
  </>}
  {choice&&<article className="audit-detail"><h3>{choice.evidence.label}</h3><pre>{JSON.stringify(choice.evidence,null,2)}</pre>
   <form onSubmit={event=>{event.preventDefault();void change(()=>request(root+"/"+choice.id+"/review",{method:"PUT",body:JSON.stringify({status:choice.status,notes:choice.notes,action_id:choice.action_id||null})}),"Review saved.");}}>
    <label>Review status <select value={choice.status} onChange={event=>setChoice({...choice,status:event.target.value})}>{["Open","Acknowledged","Investigating","Accepted exception","Resolved"].map(name=><option key={name}>{name}</option>)}</select></label>
    <label>Notes <input value={choice.notes} onChange={event=>setChoice({...choice,notes:event.target.value})}/></label>
    <label>Optimization action <select value={choice.action_id||""} onChange={event=>setChoice({...choice,action_id:event.target.value})}><option value="">No associated action</option>{actions.data?.map(item=><option key={item.id} value={item.id}>{item.category} · {item.target}</option>)}</select></label>
    <button>Save change review</button>
   </form>
  </article>}
  <article className="audit-detail"><h3>Compare page versions</h3>
   <label>Version URL <input type="url" value={versionUrl} onChange={event=>{setVersionUrl(event.target.value);setBefore("");setAfter("");}}/></label>
   {openContent&&versionUrl&&<button onClick={()=>openContent(versionUrl)}>Open content investigation</button>}
   {versions.data&&<div className="date-bar">{[["Earlier snapshot",before,setBefore],["Later snapshot",after,setAfter]].map(([label,value,select])=><label key={String(label)}>{String(label)} <select aria-label={String(label)} value={String(value)} onChange={event=>(select as (s:string)=>void)(event.target.value)}><option value="">Choose snapshot</option>{versions.data?.map(item=><option key={item.run} value={item.run}>{item.at.slice(0,19)} · {item.http||item.state}</option>)}</select></label>)}</div>}
   {diff.data&&<><p>{diff.data.comparable?"Both crawl observations are available.":"Comparable observations are unavailable."}</p>
    <div className="opportunity-charts"><div><h4>Earlier attributes</h4><pre>{JSON.stringify(diff.data.before,null,2)}</pre></div><div><h4>Later attributes</h4><pre>{JSON.stringify(diff.data.after,null,2)}</pre></div></div>
    {diff.data.text_diff&&<pre className="content-diff">{diff.data.text_diff.map((line,index)=><span key={index} className={line.startsWith("+")?"diff-added":line.startsWith("-")?"diff-removed":undefined}>{line+"\n"}</span>)}</pre>}
   </>}
  </article>
 </section>;
}
