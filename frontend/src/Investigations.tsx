import { useState } from "react";
import { request } from "./api";
import { errorText,Status,useData } from "./data";

type Finding={source:string;target:string;family:string;reason:string;quality:string;priority?:number|string;evidence?:unknown};
type Item={id:string;target:string;family:string;sources:string[];findings:Finding[];status:string;notes:string};
const statuses=["Open","Investigating","Planned","Accepted exception","Resolved"];
export default function Investigations({path,open,record}:{path:string;open:(source:string,target:string)=>void;record:(target:string)=>void}) {
 const root=path+"/investigations";
 const [job,setJob]=useState("");
 const [filter,setFilter]=useState("");
 const [state,setState]=useState("");
 const [selected,setSelected]=useState<Item>();
 const [error,setError]=useState("");
 const [notice,setNotice]=useState("");
 const data=useData<{items:Item[];snapshot?:string}>(root,job?4000:0);
 const progress=useData<{status:string;progress:number;error?:string}>(job?path+"/trends/jobs/"+job:undefined,2500);
 async function mutate(work:()=>Promise<unknown>,message:string) {
  setError("");setNotice("");
  try{await work();data.refresh();setNotice(message);}catch(err){setError(errorText(err));}
 }
 const rows=data.data?.items.filter(item=>(!filter||item.sources.includes(filter))&&(!state||item.status===state))||[];
 return <section className="intelligence-stack">
  <h2>SEO Investigations</h2>
  <p>Each source retains its original evidence and priority scale. Related findings for the same target are grouped.</p>
  <button onClick={()=>void mutate(async()=>{const result=await request<{id:string}>(root+"/refresh",{method:"POST"});setJob(result.id);},"Investigation refresh queued.")}>Refresh investigation queue</button>
  {(error||data.error||progress.data?.error)&&<Status error={error||data.error||progress.data?.error}/>}
  {notice&&<Status>{notice}</Status>}
  {progress.data&&<p role="status">{progress.data.status} · {progress.data.progress}%</p>}
  {data.data?.snapshot&&<p>Snapshot {data.data.snapshot.slice(0,16)} · {rows.length} matching investigations</p>}
  <div className="date-bar"><label>Source <select value={filter} onChange={event=>setFilter(event.target.value)}><option value="">All sources</option>{[...new Set(data.data?.items.flatMap(item=>item.sources)??[])].sort().map(name=><option key={name}>{name}</option>)}</select></label>
   <label>Investigation status <select value={state} onChange={event=>setState(event.target.value)}><option value="">All statuses</option>{statuses.map(name=><option key={name}>{name}</option>)}</select></label>
  </div>
  <div className="table-scroll"><table><thead><tr>{["Target","Investigation","Sources","Status"].map(name=><th key={name}>{name}</th>)}</tr></thead><tbody>{rows.slice(0,150).map(item=><tr key={item.id}><td><button onClick={()=>setSelected(item)}>{item.target}</button></td><td>{item.family}</td><td>{item.sources.join(", ")}</td><td>{item.status}</td></tr>)}</tbody></table></div>
  {selected&&<article className="audit-detail"><h3>{selected.family}</h3><p>{selected.target}</p>
   <button onClick={()=>record(selected.target)}>Record optimization action</button>
   <form onSubmit={event=>{event.preventDefault();void mutate(()=>request(root+"/"+selected.id,{method:"PUT",body:JSON.stringify({status:selected.status,notes:selected.notes})}),"Investigation review saved.");}}>
    <label>Review <select value={selected.status} onChange={event=>setSelected({...selected,status:event.target.value})}>{statuses.map(name=><option key={name}>{name}</option>)}</select></label>
    <label>Notes <input maxLength={5000} value={selected.notes} onChange={event=>setSelected({...selected,notes:event.target.value})}/></label><button>Save review</button>
   </form>
   {selected.findings.map((item,index)=><details key={index}><summary>{item.source} · {item.reason}</summary><p>{item.quality}{item.priority!=null&&" · Source priority "+item.priority}</p><button onClick={()=>open(item.source,item.target)}>Open source evidence</button><pre>{JSON.stringify(item.evidence,null,2)}</pre></details>)}
  </article>}
 </section>;
}
