import { lazy, Suspense, useEffect, useRef, useState, type FormEvent } from "react";
import { apiBase, request, shiftDate } from "./api";
import { Status, errorText, useData } from "./data";
import { Button, Card } from "./components/ui/primitives";

const Chart = lazy(() => import("./Chart"));
export const keys = ["clicks","impressions","ctr","position"] as const;
export type Metric = typeof keys[number];
export const metricNames = {clicks:"Clicks",impressions:"Impressions",ctr:"CTR",position:"Observed position"};
const nf = new Intl.NumberFormat(undefined,{maximumFractionDigits:2});
export const fmt = (value: number | null | undefined, key?: string) => value == null ? "—" : nf.format(key==="ctr"?value*100:value)+(key==="ctr"?"%":"");

export function Plot({title,option,click}: {title:string;option:Parameters<typeof Chart>[0]["option"];click?:(index:number,series:number)=>void}) {
  return <Card className="chart-card"><h2>{title}</h2><Suspense fallback={<Status>Loading chart…</Status>}><Chart label={title}
    option={{tooltip:{trigger:"item",renderMode:"richText"},...option}} onPointClick={click}/></Suspense></Card>;
}

export function useJob(path:string, revisionPath?:string) {
  const [id,setId]=useState("");
  const [error,setError]=useState("");
  const [poll,setPoll]=useState(0);
  const state=useData<{status:string;progress:number;result:unknown;error:string|null}>(id?path+"/"+id:undefined,poll);
  const lastRequest=useRef<{body:unknown;operation?:string}|null>(null);
  const lastRevision=useRef("");
  const revision=useData<{revision:string[]}>(id?revisionPath:undefined,45000);
  useEffect(()=>{if(state.data&&!["queued","running"].includes(state.data.status)) setPoll(0);},[state.data]);
  useEffect(()=>{
    if(!revision.data)return;
    const fingerprint=revision.data.revision.join(":");
    if(lastRevision.current&&lastRevision.current!==fingerprint&&lastRequest.current&&state.data?.status==="completed"){
      const previous=lastRequest.current;
      void submit(previous.body,previous.operation);
    }
    lastRevision.current=fingerprint;
  },[revision.data,state.data?.status]);
  async function submit(body:unknown, operation?:string) {
    try { lastRequest.current={body,operation}; setError(""); setId(""); setPoll(1600); setId((await request<{id:string}>(path+(operation?"/"+operation:""),{method:"POST",body:JSON.stringify(body)})).id); }
    catch(error) {setError(errorText(error));}
  }
  async function control(operation:string) {
    try { await request(path+"/"+id+"/"+operation,{method:"POST"});setPoll(1600);state.refresh(); }
    catch(error) {setError(errorText(error));}
  }
  return {id,error:error||state.error||state.data?.error||"",state:state.data,submit,control};
}

type Entry ={current:number|null;previous:number|null;change:number|null;relative:number|null;classification:string;strength:number|null;reliable:boolean;regression:{slope:number;intercept:number;r_squared:number;persistence:number;relative_residual:number|null;normalized_slope:number|null;cv:number|null}|null};
type Values = Record<Metric,number|null>;
type Finding={target:string;metrics:Record<Metric,Entry>;first:string|null;last:string|null;effects:{impressions:number;ctr:number;net:number}|null;
  series:{date:string;raw:Values;rolling:Values;covered:boolean}[];actions:{date:string;description:string;id:string}[];
  diagnostics:{evidence:string;investigate:string}[]};
type Coverage={days:number;requested:number;first:string|null;last:string|null;empty:number;failed:number;exposure_limited:number;complete:boolean};
type TrendResult={period:string[];comparison_period:string[];coverage:Coverage;comparison_coverage:Coverage;level:string;findings:Finding[];weekly?:{date:string;counts:Record<Metric,{improving:number;declining:number}>}[]};
type Action={id:string;action_date:string;target:string;description:string};
const classes=["Strongly improving","Improving","Stable","Declining","Strongly declining","Emerging","Newly observed","Volatile","No recent observations","Insufficient data"];

function Evidence({item,keyName}: {item:Finding;keyName:Metric}) {
  const [show,setShow]=useState(["raw","rolling","line","actions"]);
  const stat=item.metrics[keyName].regression;
  const scale=keyName==="ctr"?100:1;
  const points=item.series;
  const current=item.metrics[keyName];
  const valid = points.filter(row=>row.raw[keyName]!=null);
  const labels = points.map(row=>row.date);
  const weekdays=["Sun","Mon","Tue","Wed","Thu","Fri","Sat"].map((label,index)=>{
    const rows=valid.filter(point=>new Date(point.date+"T00:00:00Z").getUTCDay()===index);
    if(!rows.length) return {name:label,value:null};
    const impressions=rows.reduce((total,row)=>total+(row.raw.impressions||0),0);
    const clicks=rows.reduce((total,row)=>total+(row.raw.clicks||0),0);
    const positioned=rows.filter(row=>row.raw.position!=null);
    const positionWeight=positioned.reduce((total,row)=>total+(row.raw.impressions||0),0);
    const value=keyName==="ctr"?impressions?clicks/impressions*100:null:keyName==="position"?positionWeight?positioned.reduce((total,row)=>total+row.raw.position!*(row.raw.impressions||0),0)/positionWeight:null:keyName==="clicks"?clicks:impressions;
    return {name:label,value};
  });
  const monthly = Array.from(new Set(valid.map(point=>point.date.slice(0,7)))).map(month=>{
    const rows=valid.filter(point=>point.date.startsWith(month));
    const impressions=rows.reduce((sum,row)=>sum+(row.raw.impressions||0),0);
    const clicks=rows.reduce((sum,row)=>sum+(row.raw.clicks||0),0);
    const positioned=rows.filter(row=>row.raw.position!=null);
    const weight=positioned.reduce((sum,row)=>sum+(row.raw.impressions||0),0);
    return {month,observed:rows.length,value:keyName==="ctr"?impressions?clicks/impressions:null:
      keyName==="position"?weight?positioned.reduce((sum,row)=>sum+row.raw.position!*(row.raw.impressions||0),0)/weight:null:
      keyName==="clicks"?clicks:impressions};
  });
  const heatmap = points.flatMap((row,index)=>row.raw[keyName]==null?[]:[[index%7,Math.floor(index/7),row.raw[keyName]!*scale]]);
  return <>
    <Card className="form-card"><h2>{item.target}</h2><p>First observed {item.first||"unavailable"} · Last observed in the analyzed window {item.last||"unavailable"}.</p>
      <div className="table-scroll"><table><thead><tr><th>Metric</th><th>Current</th><th>Previous</th><th>Change</th><th>Relative</th><th>Classification</th><th>Strength</th></tr></thead>
      <tbody>{keys.map(key=>{const value=item.metrics[key];return <tr key={key}><td>{metricNames[key]}</td><td>{fmt(value.current,key)}</td><td>{fmt(value.previous,key)}</td><td>{fmt(value.change,key)}</td><td>{fmt(value.relative,"ctr")}</td><td>{value.classification}</td><td>{fmt(value.strength)}</td></tr>})}</tbody></table></div>
      {stat&&<p>Observed slope {fmt(stat.slope,keyName)} per day · Normalized slope {fmt(stat.normalized_slope,"ctr")} · R² {fmt(stat.r_squared)} · Persistence {fmt(stat.persistence,"ctr")} · Relative residual {fmt(stat.relative_residual,"ctr")} · CV {fmt(stat.cv,"ctr")}.</p>}
      {item.diagnostics.map(({evidence,investigate})=><p key={evidence}><strong>{evidence}.</strong> {investigate}</p>)}
      <div className="actions">{["raw","rolling","line","actions"].map(name=><label className="inline-check" key={name}><input type="checkbox" checked={show.includes(name)}
        onChange={event=>setShow(event.target.checked?[...show,name]:show.filter(value=>value!==name))}/>{({raw:"Raw observations",rolling:"Rolling metrics",line:"Trend line",actions:"Optimization annotations"})[name]}</label>)}</div>
    </Card>
    {Boolean(points.length)&&<div className="opportunity-charts">
      <Plot title={metricNames[keyName]+" over time"} option={{grid:{left:55,right:24,bottom:70,top:35},legend:{show:true},xAxis:{type:"category",data:labels},yAxis:{type:"value",inverse:keyName==="position",scale:true},
        tooltip:{trigger:"axis",renderMode:"richText"},dataZoom:[{type:"inside"},{type:"slider",bottom:4,height:15}],series:[
          ...(show.includes("raw")?[{type:"line",name:"Raw",connectNulls:false,data:points.map(row=>row.raw[keyName]==null?null:row.raw[keyName]!*scale)}]:[]),
          ...(show.includes("rolling")?[{type:"line",name:"Rolling",connectNulls:false,data:points.map(row=>row.rolling[keyName]==null?null:row.rolling[keyName]!*scale)}]:[]),
          ...(show.includes("line")&&stat&&current.reliable?[{type:"line",name:"Trend line",showSymbol:false,lineStyle:{type:"dashed"},data:points.map((_,index)=>(stat.intercept+stat.slope*index)*scale)}]:[]),
          ...(show.includes("actions")&&item.actions.length?[{type:"line",name:"Actions",data:[],markLine:{symbol:"none",label:{show:false},data:item.actions.filter(action=>labels.includes(action.date)).map(action=>({name:action.description,xAxis:action.date}))}}]:[]),
        ]}}/>
      <Plot title="Observed performance by weekday" option={{xAxis:{type:"category",data:weekdays.map(row=>row.name)},yAxis:{type:"value",inverse:keyName==="position"},series:[{type:"bar",data:weekdays}]}}/>
    </div>}
    {Boolean(heatmap.length)&&<Plot title="Weekly performance heatmap" option={{
      xAxis:{type:"category",data:points.slice(0,7).map(row=>new Date(row.date+"T00:00:00Z").toLocaleDateString(undefined,{weekday:"short",timeZone:"UTC"}))},
      yAxis:{type:"category",inverse:true,data:points.filter((_,index)=>index%7===0).map(row=>row.date)},
      visualMap:{min:0,max:Math.max(1,...heatmap.map(row=>row[2])),bottom:0,calculable:true,orient:"horizontal"},
      grid:{left:100,bottom:60},series:[{type:"heatmap",data:heatmap}],
    }}/>}
    {Boolean(monthly.length)&&<Card className="table-card"><h2>Monthly observed performance</h2><p>Monthly totals can cover a partial month. Recurrence cannot be inferred from this comparison.</p>
      <table><thead><tr><th>Month</th><th>Observed days</th><th>{metricNames[keyName]}</th></tr></thead><tbody>{monthly.map(row=><tr key={row.month}><td>{row.month}</td><td>{row.observed}</td><td>{fmt(row.value,keyName)}</td></tr>)}</tbody></table></Card>}
    {item.effects&&<Plot title="Click-change decomposition" option={{xAxis:{type:"category",data:["Impression effect","CTR effect","Observed change"]},yAxis:{type:"value",name:"Clicks"},
      tooltip:{trigger:"axis",renderMode:"richText"},series:[
       {type:"bar",stack:"positive",itemStyle:{color:"transparent"},data:[0,Math.max(0,Math.min(item.effects.impressions,item.effects.net)),0]},
       {type:"bar",stack:"positive",data:[Math.max(0,item.effects.impressions),Math.max(0,item.effects.net)-Math.max(0,Math.min(item.effects.impressions,item.effects.net)),Math.max(0,item.effects.net)]},
       {type:"bar",stack:"negative",itemStyle:{color:"transparent"},data:[0,Math.min(0,Math.max(item.effects.impressions,item.effects.net)),0]},
       {type:"bar",stack:"negative",data:[Math.min(0,item.effects.impressions),Math.min(0,item.effects.net)-Math.min(0,Math.max(item.effects.impressions,item.effects.net)),Math.min(0,item.effects.net)]},
     ]}}/>}
    {item.effects&&<p>Impression effect {fmt(item.effects.impressions)} clicks · CTR effect {fmt(item.effects.ctr)} clicks · Net {fmt(item.effects.net)} clicks. The components describe arithmetic changes.</p>}
  </>;
}

export default function Trends({path,start,end,initial,openKeyword}: {path:string;start:string;end:string;initial?:{level:string;target:string};openKeyword:(query:string)=>void}) {
  const job=useJob(path+"/trends/jobs",path+"/trends/revision?"+new URLSearchParams({start,end}));
  const config=useData<Record<string,number>>(path+"/trends/config");
  const actions=useData<Action[]>(path+"/opportunities/actions");
  const groups=useData<{name:string}[]>(path+"/intelligence/groups");
  const [level,setLevel]=useState(initial?.level||"keyword");
  const [target,setTarget]=useState(initial?.target||"");
  const [metric,setMetric]=useState<Metric>("clicks");
  const [q,setQ]=useState("");
  const [classification,setClassification]=useState("");
  const [order,setOrder]=useState("absolute");
  const [descending,setDescending]=useState(true);
  const [page,setPage]=useState(1);
  const [comparison,setComparison]=useState("previous");
  const lastSelection=useRef<Record<string,unknown>>({});
  const [visible,setVisible]=useState(true);
  const [feedback,setFeedback]=useState("");
  useEffect(()=>{
    if(initial&&start&&end&&start<=end) {
      const payload={level:initial.level,target:initial.target,start,end};
      lastSelection.current=payload;
      void job.submit(payload);
    }
  },[]);
  const result=job.state?.result as TrendResult|undefined;
  function analyze(e:FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const values=new FormData(e.currentTarget);
    const before=String(values.get("compare_start")||"");
    const after=String(values.get("compare_end")||"");
    const year = (date:string) => (Number(date.slice(0,4))-1)+ (date.slice(4)==="-02-29"?"-02-28":date.slice(4));
    const details=comparison==="year"?{compare_start:year(start),compare_end:shiftDate(year(start),(Date.parse(end)-Date.parse(start))/86400000)}:
      comparison==="custom"?{compare_start:before,compare_end:after}:{};
    const payload={level,target,start,end,rolling:Number(values.get("rolling")),average:values.has("average"),
      action_id:values.get("action")||null,action_days:Number(values.get("action_days")),delay:Number(values.get("delay")),...details};
    lastSelection.current=payload;
    void job.submit(payload);
    setPage(1);
  }
  function inspect(value:string) {
    setTarget(value);
    void job.submit({...lastSelection.current,start,end,level,target:value,action_id:null});
  }
  const ordered=(result?.findings||[]).filter(item=>item.target.toLocaleLowerCase().includes(q.toLocaleLowerCase())&&
    (!classification||item.metrics[metric].classification===classification)).sort((a,b)=>{
      const key=order==="relative"?"relative":"change",x=a.metrics[metric][key],y=b.metrics[metric][key];
      return x==null?1:y==null?-1:(descending?-1:1)*(x-y);
    });
  const chartable=ordered.filter(item=>item.metrics.position.change!=null&&item.metrics.impressions.change!=null).slice(0,500);
  const exportParams=new URLSearchParams({q,metric,classification,order,descending:String(descending)});
  return <div className="intelligence-stack">
    <Card className="form-card"><form className="field-grid" onSubmit={analyze}>
      <label>Level<select value={level} onChange={e=>{setLevel(e.target.value);setTarget("");}}><option value="keyword">Keywords</option><option value="page">Landing pages</option><option value="group">Keyword groups</option><option value="property">Property</option></select></label>
      {level!=="property"&&<label>Exact target (optional)<input value={target} onChange={e=>setTarget(e.target.value)} list={level==="group"?"trend-groups":undefined}/><datalist id="trend-groups">{groups.data?.map(group=><option key={group.name} value={group.name}/>)}</datalist></label>}
      <label>Comparison<select value={comparison} onChange={e=>setComparison(e.target.value)}><option value="previous">Previous equal period</option><option value="year">Prior year</option><option value="custom">Custom equal period</option></select></label>
      {comparison==="custom"&&<><label>Comparison start<input type="date" name="compare_start" required/></label><label>Comparison end<input type="date" name="compare_end" required/></label></>}
      <label>Rolling days<select name="rolling"><option>7</option><option>14</option><option>28</option></select></label>
      <label className="inline-check"><input type="checkbox" name="average"/> Daily averages instead of totals</label>
      <label>Optimization action<select name="action"><option value="">Use selected dates</option>{actions.data?.map(item=><option key={item.id} value={item.id}>{item.action_date} · {item.target} · {item.description}</option>)}</select></label>
      <label>Days before and after<input type="number" name="action_days" min="2" max="90" defaultValue="14" required/></label>
      <label>Observation delay (days)<input type="number" name="delay" min="0" max="56" defaultValue="2" required/></label>
      <div className="actions wide"><Button>Run trend analysis</Button>{job.state?.status==="running"||job.state?.status==="queued"?<Button type="button" onClick={()=>void job.control("cancel")}>Cancel</Button>:null}{["failed","cancelled"].includes(job.state?.status||"")&&<Button type="button" onClick={()=>void job.control("retry")}>Retry</Button>}</div>
    </form>{job.error&&<Status error={job.error}/>} {job.id&&<Status>{job.state?.status||"queued"} · {job.state?.progress||0}%</Status>}</Card>
    {config.data&&<Card className="form-card"><details><summary>Trend thresholds</summary><form className="field-grid" onSubmit={e=>{
      e.preventDefault();const body=Object.fromEntries(Array.from(new FormData(e.currentTarget),([key,value])=>[key,Number(value)]));
      void request(path+"/trends/config",{method:"PUT",body:JSON.stringify(body)}).then(()=>{setFeedback("Thresholds saved.");config.refresh();},error=>setFeedback(errorText(error)));
    }}>{Object.entries(config.data).map(([key,value])=><label key={key}>{key.replaceAll("_"," ")}<input type="number" name={key} step="any" defaultValue={value} required/></label>)}<div className="wide"><Button>Save thresholds</Button></div></form>{feedback&&<Status>{feedback}</Status>}</details></Card>}
    {result&&<>
      <p>Evaluation {result.period.join(" to ")} · {result.coverage.days}/{result.coverage.requested} synced dates · {result.coverage.empty} successful empty dates · {result.coverage.failed} failed dates · {result.coverage.exposure_limited} exposure-limited dates.
      {" "}Comparison {result.comparison_period.join(" to ")} · {result.comparison_coverage.days}/{result.comparison_coverage.requested} dates. {result.coverage.complete&&result.comparison_coverage.complete?"":"Partial coverage. Comparisons are withheld."}</p>
      <p>Observed position is from Search Console. Query disclosure and incomplete imports can create gaps. Action timing does not establish causation.</p>
      <div className="field-grid">
        <label>Metric<select value={metric} onChange={e=>{setMetric(e.target.value as Metric);setPage(1);}}>{keys.map(key=><option value={key} key={key}>{metricNames[key]}</option>)}</select></label>
        <label>Search<input type="search" value={q} onChange={e=>{setQ(e.target.value);setPage(1);}}/></label>
        <label>Classification<select value={classification} onChange={e=>{setClassification(e.target.value);setPage(1);}}><option value="">All</option>{classes.map(label=><option key={label}>{label}</option>)}</select></label>
        <label>Order<select value={order} onChange={e=>setOrder(e.target.value)}><option value="absolute">Absolute change</option><option value="relative">Relative change</option></select></label>
        <label className="inline-check"><input type="checkbox" checked={descending} onChange={e=>setDescending(e.target.checked)}/>Largest increases first</label>
        <label className="inline-check"><input type="checkbox" checked={visible} onChange={e=>setVisible(e.target.checked)}/>Show period values</label>
      </div>
      {result.findings.length>1&&<div className="metric-grid">{[
        ["Improving",ordered.filter(item=>["Improving","Strongly improving"].includes(item.metrics[metric].classification)).length],
        ["Declining",ordered.filter(item=>["Declining","Strongly declining"].includes(item.metrics[metric].classification)).length],
        ["Emerging",ordered.filter(item=>item.metrics.impressions.classification==="Emerging").length],
        ["Volatile",ordered.filter(item=>item.metrics[metric].classification==="Volatile").length],
      ].map(([name,count])=><Card className="metric" key={name}><span>{name} {result.level==="page"?"pages":result.level==="group"?"groups":"keywords"}</span><strong>{count}</strong></Card>)}</div>}
      {(result.level==="property"||result.findings.length===1)&&result.findings[0]&&<Evidence item={result.findings[0]} keyName={metric}/>}
      {Boolean(chartable.length)&&<div className="opportunity-charts">{[["Observed position versus impression change","position","impressions"],["Impression versus CTR change","impressions","ctr"]].map(([label,x,y])=><Plot key={label} title={label}
        option={{xAxis:{type:"value",name:metricNames[x as Metric]},yAxis:{type:"value",name:metricNames[y as Metric]},series:[{type:"scatter",data:chartable.map(item=>({name:item.target,value:[item.metrics[x as Metric].change,item.metrics[y as Metric].change]}))}]}}
        click={index=>inspect(chartable[index].target)}/>)}</div>}
      {Boolean(result.weekly?.length)&&<Plot title="Improving and declining keywords over time" option={{
        xAxis:{type:"category",data:result.weekly!.map(item=>item.date)},yAxis:{type:"value",name:"Keywords"},legend:{show:true},
        series:(["improving","declining"] as const).map(key=>({type:"line",name:key,data:result.weekly!.map(item=>item.counts[metric][key])})),
      }}/>}
      {ordered.some(item=>item.metrics[metric].strength!=null&&item.metrics[metric].regression?.relative_residual!=null)&&
        <Plot title="Trend strength versus residual volatility" option={{xAxis:{type:"value",name:"Strength"},yAxis:{type:"value",name:"Relative residual"},
          series:[{type:"scatter",data:ordered.filter(item=>item.metrics[metric].strength!=null&&item.metrics[metric].regression?.relative_residual!=null).slice(0,500)
            .map(item=>({name:item.target,value:[item.metrics[metric].strength,item.metrics[metric].regression?.relative_residual]}))}]}}/>}
      {result.level==="page"&&ordered.some(item=>item.metrics.clicks.change!=null)&&(()=>{
        const pages=ordered.filter(item=>item.metrics.clicks.change!=null).sort((a,b)=>Math.abs(b.metrics.clicks.change!)-Math.abs(a.metrics.clicks.change!)).slice(0,10);
        return <Plot title="Largest gaining and losing landing pages" option={{grid:{left:130},xAxis:{type:"value",name:"Click change"},
          yAxis:{type:"category",data:pages.map(item=>item.target),axisLabel:{width:120,overflow:"truncate"}},
          series:[{type:"bar",data:pages.map(item=>item.metrics.clicks.change)}]}} click={index=>inspect(pages[index].target)}/>;
      })()}
      <Card className="table-card"><div className="section-heading"><h2>Ranked changes</h2><a href={apiBase+path+"/trends/jobs/"+job.id+"/export?"+exportParams}>Export filtered CSV</a></div>
        <div className="table-scroll"><table><thead><tr><th>Target</th>{visible&&<><th>Current</th><th>Previous</th></>}<th>Change</th><th>Relative</th><th>Classification</th><th>Strength</th></tr></thead>
          <tbody>{ordered.slice((page-1)*25,page*25).map(item=>{const value=item.metrics[metric];return <tr key={item.target}><td><button className="text-button" onClick={()=>inspect(item.target)}>{item.target}</button>
            {result.level==="keyword"&&<button className="text-button" onClick={()=>openKeyword(item.target)}>Keyword detail</button>}</td>
            {visible&&<><td>{fmt(value.current,metric)}</td><td>{fmt(value.previous,metric)}</td></>}<td>{fmt(value.change,metric)}</td><td>{fmt(value.relative,"ctr")}</td><td>{value.classification}</td><td>{fmt(value.strength)}</td></tr>})}</tbody></table></div>
        <div className="table-footer"><span>{ordered.length} results · Choose a target and run the analysis for details.</span><div><Button disabled={page===1} onClick={()=>setPage(page-1)}>Previous</Button><Button disabled={page*25>=ordered.length} onClick={()=>setPage(page+1)}>Next</Button></div></div>
      </Card>
    </>}
  </div>;
}
