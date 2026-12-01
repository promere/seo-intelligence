import { useEffect, useState, type FormEvent } from "react";
import { apiBase, request } from "./api";
import { errorText, Status, useData } from "./data";
import { Button, Card } from "./components/ui/primitives";
import { Plot, fmt, useJob, metricNames, keys, type Metric } from "./Trends";
import { Workflow } from "./Opportunities";

type Values=Record<Metric,number|null>;
type Cluster={id:string;name:string;description:string;notes:string;importance:number;preferred_page:string;archived:boolean;members:string[];automatic:string[]};
type Point={query:string;xy:number[];impressions:number;language:string;cluster_id:string|null};
type Projection={points:Point[];evaluated:number;unclustered:number;period:string[];duration_ms:number;created:number;changed:number};
type Topic=Cluster&{values:Values;previous:Values|null;observed:number;growth:number|null;new:string[];sustained:boolean;dominant_page:string|null;
  representative:string[];pages:(Values&{page:string})[];opportunity_count:number;opportunity_priority:number|null;hypothetical_clicks:number|null;
  content:{score:number;components:Record<string,number>;findings:string[]}|null;series:(Values&{date:string})[];
  opportunities:{query:string;score:number}[];cannibalization:{query:string;status:string;score:number|null}[];
  member_data:(Values&{query:string;trend:string})[];improving:string[];declining:string[];
  actions:{date:string;target:string;category:string;description:string}[]};
type Report={topics:Topic[];coverage:{days:number;requested:number;complete:boolean};comparison_coverage:{days:number;requested:number};
  page_coverage:{days:number;requested:number};period:string[];comparison_period:string[];duration_ms:number};

function TopicEditor({item,endpoint,clusters,saved}: {item?:Cluster;endpoint:string;clusters:Cluster[];saved:()=>void}) {
  const [status,setStatus]=useState("");
  async function submit(e:FormEvent<HTMLFormElement>,action:string) {
    e.preventDefault();
    const values=new FormData(e.currentTarget), body=Object.fromEntries(values);
    let path=endpoint, method="POST", payload:Record<string,unknown>=body;
    if(action==="topic"){
      path+="/clusters"+(item?"/"+item.id:"");method=item?"PUT":"POST";
      payload={...body,importance:Number(values.get("importance")),archived:values.has("archived")};
    }else if(action==="membership"){
      path+="/membership";method="PUT";payload={query:body.query,cluster_id:body.cluster_id||null,automatic:values.has("automatic")};
    }else{
      path+="/"+action;payload={...body,source:item?.id};
      if(action==="split")payload.queries=String(body.queries).split("\n").map(value=>value.trim()).filter(Boolean);
    }
    try{await request(path,{method,body:JSON.stringify(payload)});setStatus("Topic settings saved.");saved();}
    catch(error){setStatus(errorText(error));}
  }
  return <Card className="form-card"><details open={!item}><summary>{item?"Manage topic":"Create a topic"}</summary>
    <form className="field-grid" onSubmit={e=>void submit(e,"topic")}>
      <label>Name<input name="name" defaultValue={item?.name||""} maxLength={150} required/></label>
      <label>Business importance<input name="importance" type="number" min="1" max="5" defaultValue={item?.importance||3} required/></label>
      <label className="wide">Preferred landing page<input type="url" name="preferred_page" defaultValue={item?.preferred_page||""}/></label>
      <label className="wide">Description<textarea name="description" defaultValue={item?.description||""}/></label>
      <label className="wide">Notes<textarea name="notes" defaultValue={item?.notes||""}/></label>
      {item&&<label className="inline-check"><input type="checkbox" name="archived" defaultChecked={item.archived}/> Archive topic</label>}
      <div className="wide"><Button>Save topic</Button></div>
    </form>
    {item&&!item.archived&&<>
      <form className="field-grid" onSubmit={e=>void submit(e,"membership")}>
        <label>Exact query<input name="query" required list="topic-members"/></label><datalist id="topic-members">{item.members.map(query=><option key={query} value={query}/>)}</datalist>
        <label>Lock membership<select name="cluster_id" defaultValue={item.id}><option value="">Exclude from clustering</option>{clusters.filter(item=>!item.archived).map(cluster=><option key={cluster.id} value={cluster.id}>{cluster.name}</option>)}</select></label>
        <label className="inline-check"><input type="checkbox" name="automatic"/> Release the manual override</label>
        <div><Button>Save assignment</Button></div>
      </form>
      <form className="field-grid" onSubmit={e=>void submit(e,"merge")}>
        <label>Merge selected topic into<select name="destination" required><option value="">Choose destination</option>{clusters.filter(cluster=>!cluster.archived&&cluster.id!==item.id).map(cluster=><option key={cluster.id} value={cluster.id}>{cluster.name}</option>)}</select></label>
        <div><Button>Merge and archive source</Button></div>
      </form>
      <form className="field-grid" onSubmit={e=>void submit(e,"split")}>
        <label>New topic name<input name="name" required maxLength={150}/></label>
        <label>Queries to move, one per line<textarea name="queries" required/></label>
        <div><Button>Split selected queries</Button></div>
      </form>
    </>}
  </details>{status&&<Status>{status}</Status>}</Card>;
}

export default function Topics({path,start,end,initialTopic,openKeyword,openCannibalization}: {path:string;start:string;end:string;initialTopic?:string;openKeyword:(query:string)=>void;openCannibalization:(query:string)=>void}) {
  const endpoint=path+"/topics";
  const rebuild=useJob(endpoint+"/jobs");
  const analysis=useJob(endpoint+"/jobs",path+"/trends/revision?"+new URLSearchParams({start,end}));
  const clusters=useData<Cluster[]>(endpoint+"/clusters");
  const oldProjection=useData<Projection|null>(endpoint+"/projection");
  const events=useData<{date:string;action:string;detail:Record<string,unknown>}[]>(endpoint+"/events");
  const config=useData<Record<string,number|string[]>>(endpoint+"/config");
  const [selected,setSelected]=useState(initialTopic||"");
  const [showEditor,setShowEditor]=useState(false);
  const [query,setQuery]=useState("");
  const [order,setOrder]=useState("impressions");
  const [page,setPage]=useState(1);
  const [metric,setMetric]=useState<Metric>("impressions");
  const [granularity,setGranularity]=useState("week");
  const [limit,setLimit]=useState(1000);
  const [message,setMessage]=useState("");
  const [action,setAction]=useState("");
  const current=clusters.data?.find(item=>item.id===selected);
  const result=analysis.state?.result as Report|undefined;
  const projection=(rebuild.state?.result as Projection|undefined)||oldProjection.data;
  const projectionMembers=new Map((clusters.data||[]).filter(item=>!item.archived).flatMap(item=>item.members.map(query=>[query,item] as const)));
  const points=(projection?.points||[]).filter(item=>item.query.toLocaleLowerCase().includes(query.toLocaleLowerCase())&&(!selected||projectionMembers.get(item.query)?.id===selected)).slice(0,limit);
  const byTopic=new Map<string,Point[]>();
  points.forEach(point=>{
    const name=projectionMembers.get(point.query)?.name||"Unclustered";
    byTopic.set(name,[...(byTopic.get(name)||[]),point]);
  });
  const groups=[...byTopic.entries()];
  const topics=(result?.topics||[]).filter(item=>item.name.toLocaleLowerCase().includes(query.toLocaleLowerCase())).sort((a,b)=>
    order==="growth"?(b.growth??-Infinity)-(a.growth??-Infinity):order==="score"?(b.content?.score??-Infinity)-(a.content?.score??-Infinity):(b.values.impressions||0)-(a.values.impressions||0));
  const detail=topics.find(item=>item.id===selected&&item.member_data.length);
  function refresh(){clusters.refresh();events.refresh();oldProjection.refresh();}
  useEffectOnCompletion(rebuild.state?.status,refresh);
  async function queue(kind:"report"|"rebuild",target:string) {
    const jobs=kind==="rebuild"?rebuild:analysis;
    await jobs.submit({start,end,cluster_id:target||null,granularity},kind);
  }
  useEffect(()=>{if(initialTopic&&start&&end&&start<=end)void queue("report",initialTopic);},[]);
  const urls=Array.from(new Set(topics.slice(0,12).flatMap(item=>item.pages.slice(0,3).map(page=>page.page)))).slice(0,15);
  const matrix=topics.slice(0,12).flatMap((item,y)=>item.pages.flatMap(page=>urls.includes(page.page)?[[urls.indexOf(page.page),y,page.impressions||0]]:[]));
  const coords = groups.map(([name,items])=>({name,type:"scatter",data:items.map(point=>({name:point.query,value:[...point.xy,point.impressions],query:point.query})),
    symbolSize:(value:number[])=>Math.max(6,Math.min(18,Math.log1p(value[2])*2.4))}));
  return <div className="intelligence-stack">
    <Card className="form-card"><div className="field-grid">
      <label>Topic<select value={selected} onChange={e=>{setSelected(e.target.value);setPage(1);setAction("");}}><option value="">All active topics</option>{clusters.data?.map(item=><option key={item.id} value={item.id}>{item.name}{item.archived?" (archived)":""}</option>)}</select></label>
      <label>Reporting interval<select value={granularity} onChange={e=>setGranularity(e.target.value)}><option value="day">Daily</option><option value="week">Weekly</option><option value="month">Monthly</option></select></label>
      <label>Search topics and keywords<input type="search" value={query} onChange={e=>{setQuery(e.target.value);setPage(1);}}/></label>
      <label>Plot sample<select value={limit} onChange={e=>setLimit(Number(e.target.value))}><option>250</option><option>1000</option><option>3500</option><option>6000</option></select></label>
    </div><div className="actions">
      <Button onClick={()=>void queue("rebuild","")}>Rebuild clusters</Button>
      <Button onClick={()=>void queue("report",selected)}>Run topic report</Button>
      <Button onClick={()=>setShowEditor(!showEditor)}>{showEditor?"Close management":current?"Manage selected topic":"Create a topic"}</Button>
    </div>
    {[["Clustering",rebuild],["Report",analysis]].map(([label,job])=>{const value=job as typeof rebuild;return value.id?<div className="actions" key={String(label)}>
      <Status error={value.error}>{String(label)} · {value.state?.status||"queued"} · {value.state?.progress||0}%</Status>
      {["queued","running"].includes(value.state?.status||"")&&<Button onClick={()=>void value.control("cancel")}>Cancel</Button>}
      {["failed","cancelled"].includes(value.state?.status||"")&&<Button onClick={()=>void value.control("retry")}>Retry</Button>}
    </div>:null;})}
    </Card>
    {showEditor&&<TopicEditor key={current?.id||"new"} item={current} endpoint={endpoint} clusters={clusters.data||[]} saved={refresh}/>}
    {config.data&&<Card className="form-card"><details><summary>Clustering and content-analysis settings</summary>
      <form className="field-grid" onSubmit={e=>{
        e.preventDefault();const values=Array.from(new FormData(e.currentTarget),([name,value])=>[name,name==="stopwords"?String(value).split(",").map(word=>word.trim()).filter(Boolean):Number(value)]);
        void request(endpoint+"/config",{method:"PUT",body:JSON.stringify(Object.fromEntries(values))}).then(()=>{setMessage("Settings saved.");config.refresh();},error=>setMessage(errorText(error)));
      }}>{Object.entries(config.data).map(([key,value])=><label key={key}>{key.replaceAll("_"," ")}<input name={key} type={Array.isArray(value)?"text":"number"} step="any" defaultValue={Array.isArray(value)?value.join(", "):value}/></label>)}<div className="wide"><Button>Save settings</Button></div></form>
      {message&&<Status>{message}</Status>}
      <p>Scheduled rebuild days set to zero disables automatic rebuilds.</p>
    </details></Card>}
    {projection&&<><p>{projection.evaluated} queries evaluated · {projection.unclustered} unclustered · {fmt(projection.duration_ms)} ms. Nearby points indicate approximate textual similarity. The projection can distort distances.</p>
      {points.length>0&&<Plot title="Keyword similarity map" option={{xAxis:{type:"value",name:"Projection 1"},yAxis:{type:"value",name:"Projection 2"},dataZoom:[{type:"inside"}],series:coords}}
        click={(index,group)=>{const point=groups[group]?.[1][index];if(point)openKeyword(point.query);}}/>}
    </>}
    {result&&<>
      <p>{result.period.join(" to ")} · {result.coverage.days}/{result.coverage.requested} keyword dates · Comparison {result.comparison_coverage.days}/{result.comparison_coverage.requested} dates · {result.page_coverage.days}/{result.page_coverage.requested} query/page dates.
      {" "}Topic metrics cover disclosed queries. Based on data currently synced.</p>
      <label>Topic sort<select value={order} onChange={e=>{setOrder(e.target.value);setPage(1);}}><option value="impressions">Impressions</option><option value="growth">Growth</option><option value="score">Content opportunity</option></select></label>
      <Card className="table-card"><div className="section-heading"><h2>Topic performance</h2><a href={apiBase+endpoint+"/jobs/"+analysis.id+"/export?"+new URLSearchParams({q:query,order})}>Export filtered CSV</a></div>
        <div className="table-scroll"><table><thead><tr><th>Topic</th><th>Keywords</th><th>Clicks</th><th>Impressions</th><th>CTR</th><th>Observed position</th><th>Impression growth</th><th>Opportunity count</th><th>Content score</th></tr></thead>
          <tbody>{topics.slice((page-1)*25,page*25).map(item=><tr key={item.id}><td><button className="text-button" onClick={()=>{setSelected(item.id);void queue("report",item.id);}}>{item.name}</button></td>
            <td>{item.observed}/{item.members.length}</td><td>{fmt(item.values.clicks)}</td><td>{fmt(item.values.impressions)}</td><td>{fmt(item.values.ctr,"ctr")}</td><td>{fmt(item.values.position)}</td>
            <td>{fmt(item.growth,"ctr")}</td><td>{item.opportunity_count}</td><td>{fmt(item.content?.score)}</td></tr>)}</tbody></table></div>
        <div className="table-footer"><span>{topics.length} topics</span><div><Button disabled={page===1} onClick={()=>setPage(page-1)}>Previous</Button><Button disabled={page*25>=topics.length} onClick={()=>setPage(page+1)}>Next</Button></div></div>
      </Card>
      {detail&&<><Card className="form-card"><h2>{detail.name}</h2><p>{detail.description} {detail.notes}</p><p>Representative queries {detail.representative.join(" · ")}.</p>
        <p>Dominant landing page {detail.dominant_page||"unavailable"} · Preferred {detail.preferred_page||"unassigned"} · New observations {detail.new.length} · Improving {detail.improving.length} · Declining {detail.declining.length}.</p>
        <p>Opportunity priority {fmt(detail.opportunity_priority)} · Hypothetical clicks {fmt(detail.hypothetical_clicks)} from eligible keyword estimates.</p>
        {detail.previous&&<p>Previous period · {keys.map(key=>metricNames[key]+" "+fmt(detail.previous?.[key],key)).join(" · ")}.</p>}
        {detail.content?<><h3>Preliminary content investigations</h3>{detail.content.findings.map(value=><p key={value}>{value}.</p>)}<p>Score components {Object.entries(detail.content.components).map(([key,value])=>key.replaceAll("_"," ")+" "+fmt(value)).join(" · ")}. Based on disclosed observations and URLs.</p>
          <Button onClick={()=>setAction(detail.preferred_page||detail.dominant_page||detail.representative[0]||"")}>Record an optimization action</Button></>:<p>Insufficient evidence for preliminary content recommendations.</p>}
        {action&&<Workflow key={action} endpoint={path+"/opportunities"} target={{target_type:action.startsWith("http")?"page":"keyword",target:action}} actionsOnly review={undefined} reload={()=>{}}/>}
        {detail.actions.map((item,index)=><p key={index}>{item.date} · {item.target} · {item.category} · {item.description}</p>)}
      </Card>
      <label>Topic trend metric<select value={metric} onChange={e=>setMetric(e.target.value as Metric)}>{keys.map(key=><option key={key} value={key}>{metricNames[key]}</option>)}</select></label>
      <Plot title="Topic performance history" option={{xAxis:{type:"category",data:detail.series.map(row=>row.date)},yAxis:{type:"value",inverse:metric==="position"},
        dataZoom:[{type:"inside"}],series:[{type:"line",connectNulls:false,data:detail.series.map(row=>row[metric]==null?null:row[metric]!*(metric==="ctr"?100:1))}]}}/>
      <Card className="table-card"><h2>Members and associated pages</h2><div className="table-scroll"><table><thead><tr><th>Keyword</th><th>Clicks</th><th>Impressions</th><th>CTR</th><th>Observed position</th><th>Trend</th></tr></thead>
        <tbody>{detail.member_data.slice(0,100).map(item=><tr key={item.query}><td><button className="text-button" onClick={()=>openKeyword(item.query)}>{item.query}</button></td>
          <td>{fmt(item.clicks)}</td><td>{fmt(item.impressions)}</td><td>{fmt(item.ctr,"ctr")}</td><td>{fmt(item.position)}</td><td>{item.trend}</td></tr>)}</tbody></table></div>
        <ul>{detail.pages.map(item=><li key={item.page}>{item.page} · {fmt(item.impressions)} disclosed page impressions</li>)}</ul>
        {detail.cannibalization.map(item=><p key={item.query}><button className="text-button" onClick={()=>openCannibalization(item.query)}>{item.query} · {item.status}</button></p>)}
      </Card></>}
      {topics.length>0&&<div className="opportunity-charts">
        <Plot title="Topic performance treemap" option={{series:[{type:"treemap",roam:false,nodeClick:false,breadcrumb:{show:false},
          data:topics.map(item=>({name:item.name,value:item.values.impressions||0}))}]}} click={index=>{if(topics[index])void queue("report",topics[index].id).then(()=>setSelected(topics[index].id));}}/>
        {[["Topic growth versus impressions","growth"],["Topic CTR versus observed position","ctr"]].map(([title,key])=>{
          const rows=topics.filter(item=>key==="growth"?item.growth!=null&&(item.values.impressions||0)>0:item.values.ctr!=null&&item.values.position!=null);
          return rows.length?<Plot key={title} title={title} option={{xAxis:{type:key==="growth"?"log":"value",name:key==="growth"?"Impressions":"CTR %"},yAxis:{type:"value",inverse:key==="ctr",name:key==="growth"?"Growth %":"Observed position"},
            series:[{type:"scatter",data:rows.map(item=>({name:item.name,value:key==="growth"?[item.values.impressions,item.growth!*100]:[item.values.ctr!*100,item.values.position]}))}]}}
            click={index=>{setSelected(rows[index].id);void queue("report",rows[index].id);}}/>:null;
        })}
        {matrix.length>0&&<Plot title="Topic-to-page relationship matrix" option={{grid:{left:90,bottom:95},xAxis:{type:"category",data:urls,axisLabel:{width:75,overflow:"truncate",rotate:30}},yAxis:{type:"category",data:topics.slice(0,12).map(item=>item.name),axisLabel:{width:80,overflow:"truncate"}},
          visualMap:{min:0,max:Math.max(1,...matrix.map(row=>row[2])),show:false},series:[{type:"heatmap",data:matrix}]}}
          click={index=>{const id=topics[matrix[index][1]].id;setSelected(id);void queue("report",id);}}/>}
        {[[topics.map(item=>({name:item.name,value:item.members.length})),"Cluster size distribution"],[topics.map(item=>({name:item.name,value:item.opportunity_count})),"Topic opportunity distribution"],
          [topics.filter(item=>(item.growth||0)>0).map(item=>({name:item.name,value:item.growth!*100})),"Top growing topics"],
          [topics.filter(item=>(item.growth||0)<0).map(item=>({name:item.name,value:item.growth!*100})),"Top declining topics"]].map(([source,title])=>{
          const data=(source as {name:string;value:number}[]).sort((a,b)=>Math.abs(b.value)-Math.abs(a.value)).slice(0,10);
          return data.length?<Plot key={String(title)} title={String(title)} option={{grid:{left:120},xAxis:{type:"value"},yAxis:{type:"category",data:data.map(item=>item.name),axisLabel:{width:110,overflow:"truncate"}},series:[{type:"bar",data:data.map(item=>item.value)}]}}/>:null;
        })}
      </div>}
    </>}
    <Card className="form-card"><details><summary>Topic change history</summary><ul>{events.data?.map((item,index)=><li key={index}>{item.date.slice(0,10)} · {item.action} · {Object.values(item.detail).join(" · ")}</li>)}</ul></details></Card>
  </div>;
}

function useEffectOnCompletion(status:string|undefined,refresh:()=>void) {
  useEffect(()=>{if(status==="completed")refresh();},[status]);
}
