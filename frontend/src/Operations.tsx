import { useState } from "react";
import { request } from "./api";
import { errorText,Status,useData } from "./data";

type Schedule={enabled:boolean;cadence:"hourly"|"daily"|"weekly";hour:number;minute:number;weekday:number;dependency:string};
type Task={key:string;config:Schedule;state:{status?:string;started?:string;success?:string;duration_ms?:number;error?:string;retry_at?:string;result?:unknown};next?:string;jobs:{id:string;status:string;progress:number;error?:string}[]};
type Notice={key:string;status:string;updated_at:string;until?:string;data:{title:string;category:string;severity:string;target:string;evidence:unknown}};
type Health={version:string;frontend:string;backend:string;supervisor:string;process?:{cpu_seconds:number;working_set?:number;peak_working_set?:number};workers:Record<string,{status:string;seconds_since_beat?:number}>;queues:unknown;last:unknown;backup:unknown;integrity:unknown;database:{main_bytes?:number;wal_bytes?:number;tables?:{name:string;bytes:number}[]};backup_bytes:number;report_bytes:number;historical:unknown;analytics_budget:unknown};
type Storage={enabled:boolean;destination:string;[key:string]:boolean|string|number};
type NamedView={id:string;project_id:string|null;name:string;config:Record<string,unknown>};
const views=["Scheduled Tasks","Notifications","System Health","Backups and Retention","Saved Views"] as const;
const json=(value:unknown)=>JSON.stringify(value,null,2);
const mib=(bytes?:number)=>bytes==null?"Unavailable":(bytes/1048576).toFixed(2)+" MiB";
const when=(value?:string)=>value?new Date(value.endsWith("Z")||/[+-]\d\d:\d\d$/.test(value)?value:value+"Z").toLocaleString():"—";
const title=(value:string)=>value.replaceAll("_"," ");

export default function Operations({project,capture,load}:{project?:string;capture:()=>Record<string,unknown>;load:(view:NamedView)=>void}){
 const [view,setView]=useState<typeof views[number]>("Scheduled Tasks");
 const [draft,setDraft]=useState<Task>();
 const [notice,setNotice]=useState<Notice>();
 const [noticeStatus,setNoticeStatus]=useState("Acknowledged");
 const [noticeDays,setNoticeDays]=useState(7);
 const [notes,setNotes]=useState("");
 const [error,setError]=useState("");
 const [message,setMessage]=useState("");
 const [policy,setPolicy]=useState<string>();
 const [delivery,setDelivery]=useState<string>();
 const [storage,setStorage]=useState<string>();
 const [preview,setPreview]=useState(false);
 const [selectedView,setSelectedView]=useState<NamedView>();
 const [viewDraft,setViewDraft]=useState("");
 const [name,setName]=useState("");
 const [latency,setLatency]=useState<number>();
 const tasks=useData<Task[]>(view==="Scheduled Tasks"?"/operations/tasks":undefined,5000);
 const notices=useData<Notice[]>(view==="Notifications"?"/notifications"+(project?"?project_id="+project:""):undefined,12000);
 const events=useData<unknown[]>(notice?"/notifications/"+notice.key+"/history":undefined);
 const projectPolicy=useData<Record<string,unknown>>(view==="Notifications"&&project?"/notifications/projects/"+project+"/settings":undefined);
 const deliveryPolicy=useData<Record<string,unknown>>(view==="Notifications"?"/notifications/delivery":undefined);
 const health=useData<Health>(view==="System Health"?"/operations/health":undefined,15000);
 const settings=useData<Storage>(view==="Backups and Retention"?"/operations/storage/settings":undefined);
 const backup=useData<{name:string;bytes:number;date:string}[]>(view==="Backups and Retention"?"/operations/backups":undefined,10000);
 const retention=useData<{items:{category:string;key:string;date:string;estimated_bytes:number}[];estimated_bytes:number;protected:string[]}>(preview&&view==="Backups and Retention"?"/operations/retention/preview":undefined);
 const saved=useData<NamedView[]>(view==="Saved Views"?"/views":undefined);
 async function mutate(work:()=>Promise<unknown>,success:string){
   setError("");setMessage("");
   try{await work();tasks.refresh();notices.refresh();events.refresh();settings.refresh();retention.refresh();backup.refresh();saved.refresh();setMessage(success);}
   catch(err){setError(errorText(err));}
 }
 const h=health.data;
 return <section className="intelligence-stack"><h2>Local Operations</h2>
 <nav aria-label="Operations views">{views.map(item=><button key={item} onClick={()=>setView(item)} aria-current={item===view?"page":undefined}>{item}</button>)}</nav>
 {(error||tasks.error||notices.error||health.error||settings.error||backup.error||saved.error||retention.error)&&<Status error={error||tasks.error||notices.error||health.error||settings.error||backup.error||saved.error||retention.error}/>}
 {message&&<Status>{message}</Status>}
 {view==="Scheduled Tasks"&&<>
  <p>Timestamps use your browser time zone. Workers resume eligible tasks when the laptop and application are running.</p>
  <div className="table-scroll"><table><thead><tr>{["Task","Schedule","State","Last attempt / success","Next eligible","Duration","Dependency"].map(label=><th key={label}>{label}</th>)}</tr></thead><tbody>
  {tasks.data?.map(item=><tr key={item.key}><td><button onClick={()=>setDraft(item)}>{title(item.key)}</button></td><td>{item.config.enabled?item.config.cadence:"Disabled"}</td><td>{item.state.status||"Waiting"}{item.state.error&&" · "+item.state.error}</td><td>{when(item.state.started)} / {when(item.state.success)}</td><td>{when(item.state.retry_at||item.next)}</td><td>{item.state.duration_ms??"—"} ms</td><td>{item.config.dependency}</td></tr>)}
  </tbody></table></div>
  {draft&&<article className="audit-detail"><h3>{title(draft.key)}</h3>
   <form onSubmit={event=>{event.preventDefault();void mutate(()=>request("/operations/tasks/"+draft.key,{method:"PUT",body:JSON.stringify(draft.config)}),"Schedule saved.");}}>
    <label><input type="checkbox" checked={draft.config.enabled} onChange={event=>setDraft({...draft,config:{...draft.config,enabled:event.target.checked}})}/> Enabled</label>
    <label>Cadence <select value={draft.config.cadence} onChange={event=>setDraft({...draft,config:{...draft.config,cadence:event.target.value as Schedule["cadence"]}})}>{["hourly","daily","weekly"].map(value=><option key={value}>{value}</option>)}</select></label>
    {(["hour","minute","weekday"] as const).map(key=><label key={key}>{key} <input type="number" min={0} max={key==="hour"?23:key==="minute"?59:6} value={draft.config[key]} onChange={event=>setDraft({...draft,config:{...draft.config,[key]:Number(event.target.value)}})}/></label>)}
    <button>Save schedule</button>
   </form>
   {draft.key!=="retention"&&<button onClick={()=>void mutate(()=>request("/operations/tasks/"+draft.key+"/run",{method:"POST"}),"Task requested.")}>Run task now</button>}
   <pre>{json(tasks.data?.find(item=>item.key===draft.key)?.jobs||[])}</pre>
  </article>}
 </>}
 {view==="Notifications"&&<>
  <div className="table-scroll"><table><thead><tr>{["Date","Alert","Severity","Status"].map(label=><th key={label}>{label}</th>)}</tr></thead><tbody>{notices.data?.map(item=><tr key={item.key}><td>{when(item.updated_at)}</td><td><button onClick={()=>{setNotice(item);setNotes("");}}>{item.data.title}</button></td><td>{item.data.severity}</td><td>{item.status}</td></tr>)}</tbody></table></div>
  {notice&&<article className="audit-detail"><h3>{notice.data.title}</h3><pre>{json(notice.data.evidence)}</pre>
   <form onSubmit={event=>{event.preventDefault();void mutate(()=>request("/notifications/"+notice.key+"/decision",{method:"PUT",body:JSON.stringify({status:noticeStatus,days:noticeDays,notes})}),"Notification updated.");}}>
    <label>Notification status <select value={noticeStatus} onChange={event=>setNoticeStatus(event.target.value)}>{["Open","Acknowledged","Snoozed","Dismissed","Resolved"].map(value=><option key={value}>{value}</option>)}</select></label>
    {noticeStatus==="Snoozed"&&<label>Snooze days <input type="number" min={1} max={90} value={noticeDays} onChange={event=>setNoticeDays(Number(event.target.value))}/></label>}
    <label>Notes <input value={notes} onChange={event=>setNotes(event.target.value)}/></label><button>Save notification decision</button>
   </form><details><summary>Notification history</summary><pre>{json(events.data)}</pre></details>
  </article>}
  {projectPolicy.data&&<form onSubmit={event=>{event.preventDefault();void mutate(async()=>{await request("/notifications/projects/"+project+"/settings",{method:"PUT",body:JSON.stringify(JSON.parse(policy??json(projectPolicy.data)))});projectPolicy.refresh();},"Alert settings saved.");}}>
   <label>Project alert thresholds<textarea rows={10} value={policy??json(projectPolicy.data)} onChange={event=>setPolicy(event.target.value)}/></label><button>Save alert settings</button>
  </form>}
  {deliveryPolicy.data&&<details><summary>External notification delivery</summary>
   <p>Delivery is disabled by default. Set destination credentials in the local service environment before enabling it. The browser never reads those credentials.</p>
   <form onSubmit={event=>{event.preventDefault();const value=JSON.parse(delivery??json(deliveryPolicy.data));if(value.enabled&&!window.confirm("Enable external delivery with the locally configured destinations?"))return;void mutate(()=>request("/notifications/delivery",{method:"PUT",body:JSON.stringify(value)}),"Delivery settings saved.");}}>
    <label>Digest and quiet hours<textarea rows={10} value={delivery??json(deliveryPolicy.data)} onChange={event=>setDelivery(event.target.value)}/></label><button>Save delivery settings</button>
   </form>
  </details>}
 </>}
 {view==="System Health"&&h&&<>
  <p>Version {h.version} · Backend {h.backend} · Frontend {h.frontend} · Supervisor {h.supervisor}</p>
  {h.process&&<p>Backend working set {mib(h.process.working_set)} · Peak {mib(h.process.peak_working_set)} · CPU time {h.process.cpu_seconds} s</p>}
  <div className="date-bar"><span>Database {mib(h.database.main_bytes)}</span><span>WAL {mib(h.database.wal_bytes)}</span><span>Backups {mib(h.backup_bytes)}</span><span>Report artifacts {mib(h.report_bytes)}</span></div>
  <button onClick={()=>{const start=performance.now();void request("/operations/health").then(()=>setLatency(performance.now()-start)).catch(err=>setError(errorText(err)));}}>Measure health response</button>
  {latency!=null&&<p>{latency.toFixed(1)} ms through the local frontend</p>}
  <ul>{Object.entries(h.workers).map(([key,state])=><li key={key}>{title(key)} · {state.status} · {state.seconds_since_beat??"—"} s</li>)}</ul>
  {Object.entries({"Queue states":h.queues,"Last successful work":h.last,"Last scheduled backup":h.backup,"Integrity and checkpoint":h.integrity,"Historical imports and quota":{jobs:h.historical,budget:h.analytics_budget},"Major database tables":h.database.tables}).map(([name,value])=><details className="audit-detail" key={name}><summary>{name}</summary><pre>{json(value)}</pre></details>)}
 </>}
 {view==="Backups and Retention"&&<>
  <div className="date-bar"><button onClick={()=>void mutate(()=>request("/operations/tasks/backup/run",{method:"POST"}),"Online backup queued.")}>Create online backup</button><button onClick={()=>void mutate(()=>request("/operations/tasks/integrity/run",{method:"POST"}),"Integrity checks queued.")}>Run integrity checks</button><button onClick={()=>{setPreview(true);retention.refresh();}}>Preview retention</button></div>
  <ul>{backup.data?.slice(0,30).map(item=><li key={item.name}>{item.name} · {mib(item.bytes)} <button onClick={()=>void mutate(()=>request("/operations/backups/"+item.name+"/verify",{method:"POST"}),"Backup integrity verified.")}>Verify backup</button></li>)}</ul>
  {settings.data&&<form onSubmit={event=>{event.preventDefault();void mutate(async()=>{const value=JSON.parse(storage??json(settings.data));if(value.enabled&&!window.confirm("Enable the configured retention policy?"))return;await request("/operations/storage/settings",{method:"PUT",body:JSON.stringify(value)});},"Storage policy saved.");}}>
   <label>Storage and retention policy<textarea rows={14} value={storage??json(settings.data)} onChange={event=>setStorage(event.target.value)}/></label><button>Save storage policy</button>
  </form>}
  {retention.data&&<article className="audit-detail"><h3>Retention dry run</h3><p>{retention.data.items.length} eligible items · {mib(retention.data.estimated_bytes)} estimated savings</p>
    <p>Protected {retention.data.protected.join(" · ")}</p><pre>{json(retention.data.items)}</pre>
    <button disabled={!settings.data?.enabled} onClick={()=>{if(window.confirm("Apply the enabled policy to eligible items?"))void mutate(()=>request("/operations/retention/apply?confirm=true",{method:"POST"}),"Retention applied.");}}>Apply retention</button>
  </article>}
 </>}
 {view==="Saved Views"&&<>
  <ul>{saved.data?.map(item=><li key={item.id}><button onClick={()=>load(item)}>{item.name}</button> <button onClick={()=>{setSelectedView(item);setName(item.name);setViewDraft(json(item.config));}}>Edit</button>
     <button onClick={()=>{if(window.confirm("Delete this saved view?"))void mutate(()=>request("/views/"+item.id+"?confirm=true",{method:"DELETE"}),"View deleted.");}}>Delete view</button></li>)}</ul>
  <form onSubmit={event=>{event.preventDefault();void mutate(async()=>{await request("/views"+(selectedView?"?view_id="+selectedView.id:""),{method:"PUT",body:JSON.stringify({name,project_id:selectedView?.project_id??project??null,config:selectedView?JSON.parse(viewDraft):capture()})});setSelectedView(undefined);setName("");},"View saved.");}}>
   <label>Saved view name <input required value={name} onChange={event=>setName(event.target.value)}/></label>{selectedView&&<label>Saved view configuration<textarea rows={8} value={viewDraft} onChange={event=>setViewDraft(event.target.value)}/></label>}<button>{selectedView?"Save edited view":"Save current filters and dates"}</button>
  </form>
 </>}
 </section>;
}
