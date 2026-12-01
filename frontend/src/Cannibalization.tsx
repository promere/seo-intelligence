import { useEffect, useState, type FormEvent } from "react";
import { apiBase, pacificToday, request } from "./api";
import { Status, errorText, useData } from "./data";
import { Button, Card } from "./components/ui/primitives";
import { Workflow } from "./Opportunities";
import { Plot, fmt, useJob } from "./Trends";

type Values = { clicks:number|null;impressions:number|null;ctr:number|null;position:number|null };
type Page = Values & {page:string;impression_share:number|null;click_share:number|null;days:number};
type Finding = {query:string;totals:Values;pages:Page[];groups:string[];dominant:string|null;preferred:string|null;preferred_conflict:boolean;
  overlap_days:number;observed_days:number;switches:number;persistence:number|null;fragmentation:number;click_fragmentation:number|null;
  status:string;score:number|null;contributions:Record<string,number>;switch_ctr_difference:number|null;similar_url_patterns:boolean;
  competing_pages:number;investigation:string;timeline:{date:string;dominant:string|null;state:string;changed:boolean;totals:Values;pages:Record<string,Values>}[]};
type Result = {findings:Finding[];period:string[];coverage:{days:number;requested:number;complete:boolean;exposure_limited_days:number};config:Record<string,number|Record<string,number>>};
type Review={query:string;status:string;notes:string;follow_up:string|null};
type Assignment={id:string;scope:string;target:string;page:string;effective_date:string;notes:string};
const reviews=["New","Under investigation","Accepted normal behavior","Action planned","In progress","Resolved","Dismissed"];

function Detail({item,endpoint,existing,refresh,openKeyword}: {item:Finding;endpoint:string;existing?:Review;refresh:()=>void;openKeyword:(value:string)=>void}) {
  const [selected,setSelected]=useState(item.pages.slice(0,6).map(row=>row.page));
  const [metric,setMetric]=useState("impressions");
  const [message,setMessage]=useState("");
  function save(event:FormEvent<HTMLFormElement>){
    event.preventDefault();
    const data=Object.fromEntries(new FormData(event.currentTarget));
    void request(endpoint+"/reviews",{method:"PUT",body:JSON.stringify({query:item.query,...data,follow_up:data.follow_up||null})})
      .then(()=>{setMessage("Review saved.");refresh();},error=>setMessage(errorText(error)));
  }
  const timeline=item.timeline;
  const pageLabels=item.pages.map(page=>page.page);
  return <>
    <Card className="form-card"><div className="section-heading"><h2>{item.query}</h2><Button onClick={()=>openKeyword(item.query)}>Keyword detail</Button></div>
      <p>{item.status} · Confidence {fmt(item.score)} · {item.competing_pages} material pages · {item.overlap_days} overlap days · {item.switches} switches · Persistence {fmt(item.persistence,"ctr")}.</p>
      <p>Dominant URL {item.dominant||"unavailable or tied"} · Preferred URL {item.preferred||"unassigned"}.</p>
      <p>Weights contributed {Object.entries(item.contributions).map(([key,value])=>key.replaceAll("_"," ")+" "+fmt(value)).join(" · ")}.</p>
      <p>Impression fragmentation {fmt(item.fragmentation,"ctr")} · Click fragmentation {fmt(item.click_fragmentation,"ctr")}
      {item.switch_ctr_difference!=null&&" · CTR difference on switch intervals "+fmt(item.switch_ctr_difference,"ctr")}{item.similar_url_patterns&&" · Similar URL directory patterns"}. {item.investigation}</p>
      <p>Shares use disclosed query/page totals. Search Console evidence supports investigation of possible URL overlap.</p>
    </Card>
    <Card className="table-card"><div className="table-scroll"><table><thead><tr><th>Compare URL</th><th>Clicks</th><th>Impressions</th><th>CTR</th><th>Observed position</th><th>Impression share</th><th>Click share</th></tr></thead>
      <tbody>{item.pages.map(row=><tr key={row.page}><td><label className="inline-check"><input type="checkbox" checked={selected.includes(row.page)} onChange={e=>setSelected(e.target.checked?[...selected,row.page]:selected.filter(page=>page!==row.page))}/>{row.page}</label></td>
        <td>{fmt(row.clicks)}</td><td>{fmt(row.impressions)}</td><td>{fmt(row.ctr,"ctr")}</td><td>{fmt(row.position)}</td><td>{fmt(row.impression_share,"ctr")}</td><td>{fmt(row.click_share,"ctr")}</td></tr>)}</tbody></table></div></Card>
    <label>Landing page chart<select value={metric} onChange={e=>setMetric(e.target.value)}><option value="impressions">Impression share</option><option value="clicks">Click share</option><option value="position">Observed position</option></select></label>
    <Plot title={metric==="position"?"Observed position by page":metric==="clicks"?"Disclosed click shares":"Disclosed impression shares"} option={{
      grid:{left:55,top:30,bottom:65},xAxis:{type:"category",data:timeline.map(row=>row.date)},yAxis:{type:"value",inverse:metric==="position",name:metric==="position"?"Position":"Share (%)"},dataZoom:[{type:"inside"},{type:"slider",bottom:10,height:16}],
      series:selected.map(page=>({type:"line",name:page,connectNulls:false,stack:metric==="position"?undefined:"share",areaStyle:metric==="position"?undefined:{},
        data:timeline.map(row=>{const current=row.pages[page]?.[metric as keyof Values], total=row.totals[metric as keyof Values];return current==null?null:metric==="position"?current:total?100*current/total:null;})})),
    }}/>
    <Plot title="Dominant landing page timeline" option={{xAxis:{type:"category",data:timeline.map(row=>row.date)},yAxis:{type:"category",data:[...pageLabels,"Tie","No evidence"]},
      dataZoom:[{type:"inside"}],series:[{type:"scatter",data:timeline.map(row=>({name:row.changed?"Switch":row.state,value:[row.date,row.dominant||(row.state==="tie"?"Tie":"No evidence")]}))}]}}/>
    <Plot title="Total disclosed query performance" option={{xAxis:{type:"category",data:timeline.map(row=>row.date)},yAxis:{type:"value"},legend:{show:true},
      series:["clicks","impressions"].map(key=>({name:key,type:"line",connectNulls:false,data:timeline.map(row=>row.totals[key as keyof Values])}))}}/>
    <Card className="form-card"><h2>Finding review</h2><form className="field-grid" onSubmit={save}>
      <label>Finding status<select name="status" defaultValue={existing?.status||"New"}>{reviews.map(status=><option key={status}>{status}</option>)}</select></label>
      <label>Follow-up date<input type="date" name="follow_up" defaultValue={existing?.follow_up||""}/></label>
      <label className="wide">Notes<textarea name="notes" defaultValue={existing?.notes||""}/></label><div className="wide"><Button>Save finding review</Button></div>
    </form>{message&&<Status>{message}</Status>}</Card>
  </>;
}

export default function Cannibalization({path,start,end,initial,openKeyword}: {path:string;start:string;end:string;initial?:string;openKeyword:(value:string)=>void}) {
  const endpoint=path+"/cannibalization", job=useJob(endpoint+"/jobs",path+"/trends/revision?"+new URLSearchParams({start,end}));
  const [query,setQuery]=useState(initial||"");
  const [granularity,setGranularity]=useState("day");
  const [mode,setMode]=useState("impressions");
  const [filter,setFilter]=useState("");
  const [evidence,setEvidence]=useState("");
  const [minimum,setMinimum]=useState(0);
  const [sort,setSort]=useState("score");
  const [page,setPage]=useState(1);
  const [historical,setHistorical]=useState("");
  const [feedback,setFeedback]=useState("");
  const config=useData<Result["config"]>(endpoint+"/config");
  const review=useData<Review[]>(endpoint+"/reviews");
  const assignments=useData<Assignment[]>(endpoint+"/assignments");
  const history=useData<{id:string;created_at:string;parameters:{start:string;end:string;query:string}}[]>(endpoint+"/history");
  const old=useData<{result:Result}>(historical?endpoint+"/jobs/"+historical:undefined);
  const result=(historical?old.data?.result:job.state?.result) as Result|undefined;
  function run(value:string){
    setQuery(value);setHistorical("");setPage(1);
    void job.submit({start,end,query:value,granularity,mode}).then(history.refresh);
  }
  useEffect(()=>{if(initial&&start&&end&&start<=end)run(initial);},[]);
  const findings=(result?.findings||[]).filter(item=>item.query.toLocaleLowerCase().includes(filter.toLocaleLowerCase())&&
    (!evidence||item.status===evidence)&&(item.score||0)>=minimum).sort((a,b)=>sort==="impressions"?
      (b.totals.impressions||0)-(a.totals.impressions||0):sort==="switches"?b.switches-a.switches:(b.score||0)-(a.score||0));
  const details=findings[0]?.timeline.length?findings[0]:null;
  const samples=findings.slice(0,500);
  const highlighted=samples.slice(0,12);
  const urls=Array.from(new Set(highlighted.flatMap(item=>item.pages.slice(0,3).map(value=>value.page)))).slice(0,14);
  const matrix=highlighted.flatMap((item,y)=>item.pages.flatMap(page=>urls.includes(page.page)?[[urls.indexOf(page.page),y,(page.impression_share||0)*100]]:[]));
  const pageCount:Record<string,number>={},groupCount:Record<string,number>={};
  findings.filter(item=>["Potential cannibalization","Stronger evidence"].includes(item.status)).forEach(item=>{
    item.pages.slice(0,3).forEach(value=>{pageCount[value.page]=(pageCount[value.page]||0)+1;});
    item.groups.forEach(group=>{groupCount[group]=(groupCount[group]||0)+1;});
  });
  const params=new URLSearchParams({q:filter,status:evidence,minimum:String(minimum),sort});
  return <div className="intelligence-stack"><Card className="form-card">
    <form className="field-grid" onSubmit={e=>{e.preventDefault();run(query);}}>
      <label>Exact query (optional)<input value={query} onChange={e=>setQuery(e.target.value)}/></label>
      <label>Reporting interval<select value={granularity} onChange={e=>setGranularity(e.target.value)}><option value="day">Daily</option><option value="week">Weekly</option><option value="month">Monthly</option></select></label>
      <label>Dominance metric<select value={mode} onChange={e=>setMode(e.target.value)}><option value="impressions">Impressions</option><option value="clicks">Clicks</option><option value="position">Observed position</option></select></label>
      <label>Finding history<select value={historical} onChange={e=>setHistorical(e.target.value)} onFocus={history.refresh}><option value="">Current analysis</option>{history.data?.map(item=><option key={item.id} value={item.id}>{item.parameters.start} to {item.parameters.end} · {item.parameters.query||"All queries"} · {new Date(item.created_at).toLocaleString()}</option>)}</select></label>
      <div className="actions wide"><Button>Analyze cannibalization</Button>{["queued","running"].includes(job.state?.status||"")&&<Button type="button" onClick={()=>void job.control("cancel")}>Cancel</Button>}
      {["failed","cancelled"].includes(job.state?.status||"")&&<Button type="button" onClick={()=>void job.control("retry")}>Retry</Button>}</div>
    </form>{job.error&&<Status error={job.error}/>} {job.id&&<Status>{job.state?.status||"queued"} · {job.state?.progress||0}%</Status>}
    </Card>
    <Card className="form-card"><details><summary>Preferred landing pages</summary>
      <form className="field-grid" onSubmit={e=>{
        e.preventDefault();const body=Object.fromEntries(new FormData(e.currentTarget));void request(endpoint+"/assignments",{method:"POST",body:JSON.stringify(body)})
         .then(()=>{setFeedback("Preferred-page assignment recorded. Run analysis to see the updated evidence.");assignments.refresh();},error=>setFeedback(errorText(error)));
      }}>
        <label>Scope<select name="scope"><option value="keyword">Keyword</option><option value="group">Keyword group</option></select></label>
        <label>Query or group name<input name="target" defaultValue={query} required/></label>
        <label>Page URL (empty clears assignment)<input type="url" name="page"/></label>
        <label>Effective date<input type="date" name="effective_date" defaultValue={pacificToday()} required/></label>
        <label className="wide">Assignment notes<textarea name="notes"/></label><div className="wide"><Button>Record assignment</Button></div>
      </form><ul>{assignments.data?.slice(0,25).map(item=><li key={item.id}>{item.effective_date} · {item.scope} · {item.target} · {item.page||"Cleared"} · {item.notes}</li>)}</ul>
    </details>{feedback&&<Status>{feedback}</Status>}</Card>
    {config.data&&<Card className="form-card"><details><summary>Evidence thresholds and weights</summary>
      <form className="field-grid" onSubmit={e=>{
        e.preventDefault();const values=new FormData(e.currentTarget);const fields:Record<string,number>={},weights:Record<string,number>={};
        for(const [key,value] of values){ if(key.startsWith("weight.")) weights[key.slice(7)]=Number(value);else fields[key]=Number(value); }
        void request(endpoint+"/config",{method:"PUT",body:JSON.stringify({...fields,weights})}).then(()=>{config.refresh();setFeedback("Thresholds saved.");},error=>setFeedback(errorText(error)));
      }}>{Object.entries(config.data).flatMap(([key,value])=>typeof value==="number"?[[key,value]]:Object.entries(value).map(([name,weight])=>["weight."+name,weight])).map(([key,value])=>
        <label key={key}>{String(key).replaceAll("_"," ")}<input type="number" name={String(key)} step="any" defaultValue={value} required/></label>)}<div className="wide"><Button>Save thresholds</Button></div></form>
    </details></Card>}
    {result&&<>
      <p>{result.period.join(" to ")} · {result.coverage.days}/{result.coverage.requested} partitions · {result.coverage.exposure_limited_days} truncated days. {result.coverage.complete?"":"Incomplete coverage limits the evidence."}</p>
      <div className="metric-grid">{[
        ["Multi-page queries",result.findings.filter(item=>item.pages.length>1).length],
        ["Potential findings",result.findings.filter(item=>item.status==="Potential cannibalization").length],
        ["Stronger evidence",result.findings.filter(item=>item.status==="Stronger evidence").length],
        ["Preferred-page conflicts",result.findings.filter(item=>item.preferred_conflict).length],
        ["Under investigation",review.data?.filter(item=>item.status==="Under investigation").length||0],
        ["Resolved",review.data?.filter(item=>item.status==="Resolved").length||0],
      ].map(([label,value])=><Card className="metric" key={label}><span>{label}</span><strong>{value}</strong></Card>)}</div>
      {details ? <><Detail key={details.query} item={details} endpoint={endpoint} existing={review.data?.find(value=>value.query===details.query)}
        refresh={review.refresh} openKeyword={openKeyword}/><Workflow key={"action-"+details.query} endpoint={path+"/opportunities"} target={{target_type:"keyword",target:details.query}}
        actionsOnly review={undefined} reload={()=>{}}/></> : <>
        <div className="field-grid">
          <label>Filter queries<input type="search" value={filter} onChange={e=>{setFilter(e.target.value);setPage(1);}}/></label>
          <label>Evidence<select value={evidence} onChange={e=>{setEvidence(e.target.value);setPage(1);}}><option value="">All</option>{["Insufficient evidence","Normal multi-page visibility","Potential cannibalization","Stronger evidence"].map(value=><option key={value}>{value}</option>)}</select></label>
          <label>Minimum confidence<input type="number" min="0" max="100" value={minimum} onChange={e=>{setMinimum(Number(e.target.value));setPage(1);}}/></label>
          <label>Sort<select value={sort} onChange={e=>setSort(e.target.value)}><option value="score">Confidence</option><option value="switches">Switches</option><option value="impressions">Impressions</option></select></label>
        </div>
        <Card className="table-card"><div className="section-heading"><h2>Query/page findings</h2><a href={apiBase+endpoint+"/jobs/"+(historical||job.id)+"/export?"+params}>Export filtered CSV</a></div>
          <div className="table-scroll"><table><thead><tr><th>Query</th><th>Evidence</th><th>Confidence</th><th>Disclosed impressions</th><th>Switches</th><th>Review</th></tr></thead>
          <tbody>{findings.slice((page-1)*25,page*25).map(item=><tr key={item.query}><td><button className="text-button" onClick={()=>run(item.query)}>{item.query}</button></td>
            <td>{item.status}</td><td>{fmt(item.score)}</td><td>{fmt(item.totals.impressions)}</td><td>{item.switches}</td><td>{review.data?.find(value=>value.query===item.query)?.status||"New"}</td></tr>)}</tbody></table></div>
          <div className="table-footer"><span>{findings.length} results</span><div><Button disabled={page===1} onClick={()=>setPage(page-1)}>Previous</Button><Button disabled={page*25>=findings.length} onClick={()=>setPage(page+1)}>Next</Button></div></div>
        </Card>
        <div className="opportunity-charts">
          {samples.length>0&&<Plot title="Impression fragmentation versus switching" option={{xAxis:{type:"value",name:"Fragmentation (%)"},yAxis:{type:"value",name:"Switches"},
            series:[{type:"scatter",data:samples.map(item=>({name:item.query,value:[item.fragmentation*100,item.switches]}))}]}} click={index=>run(samples[index].query)}/>}
          {matrix.length>0&&<Plot title="Query versus landing page relationship matrix" option={{grid:{left:90,bottom:90},xAxis:{type:"category",data:urls,axisLabel:{width:85,overflow:"truncate",rotate:30}},
            yAxis:{type:"category",data:highlighted.map(item=>item.query),axisLabel:{width:85,overflow:"truncate"}},visualMap:{min:0,max:100,show:false},series:[{type:"heatmap",data:matrix}]}}
            click={index=>run(highlighted[matrix[index][1]].query)}/>}
          <Plot title="Confidence distribution" option={{xAxis:{type:"category",data:["0–19","20–39","40–59","60–79","80–100"]},yAxis:{type:"value"},
            series:[{type:"bar",data:[0,20,40,60,80].map(min=>findings.filter(item=>item.score!=null&&item.score>=min&&(min===80||item.score<min+20)).length)}]}}/>
          {[[pageCount,"Frequently competing landing pages"],[groupCount,"Potential findings by keyword group"]].map(([counts,label])=>{
            const values=Object.entries(counts).sort((a,b)=>b[1]-a[1]).slice(0,10);
            return values.length?<Plot key={String(label)} title={String(label)} option={{grid:{left:125},xAxis:{type:"value"},yAxis:{type:"category",data:values.map(row=>row[0]),axisLabel:{width:110,overflow:"truncate"}},series:[{type:"bar",data:values.map(row=>row[1])}]}}/>:null;
          })}
        </div>
      </>}
    </>}
  </div>;
}
