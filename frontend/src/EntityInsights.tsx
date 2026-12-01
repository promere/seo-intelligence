import { useData, Status } from "./data";
import { Button, Card } from "./components/ui/primitives";
import { fmt } from "./Trends";

type Related = { related:{value:string;impressions:number}[];groups:string[];topics:{id:string;name:string}[];
  preferred:{scope:string;target:string;page:string;effective:string}[];
  actions:{date:string;category:string;description:string;follow_up:string|null}[] };

export default function EntityInsights({path,level,target,start,end,openKeyword,openPage,openTopic,openCannibalization,openOpportunity,openInvestigation}: {
  path:string;level:"keyword"|"page";target:string;start:string;end:string;openKeyword:(value:string)=>void;
  openPage:(value:string)=>void;openTopic:(id:string)=>void;openCannibalization:(query:string)=>void;
  openOpportunity:(target:string,scope:"keyword"|"page")=>void;
  openInvestigation?:(module:string,url:string)=>void;
}) {
  const {data,error}=useData<Related>(start&&end&&target?path+"/trends/relations?"+new URLSearchParams({level,target,start,end}):undefined);
  if(error||!data)return <Status error={error}>Loading related insights…</Status>;
  return <Card className="form-card"><h2>Related search intelligence</h2>
    {data.groups.length>0&&<p>Keyword groups {data.groups.join(" · ")}.</p>}
    {data.topics.length>0&&<div className="actions">{data.topics.map(item=><Button key={item.id} onClick={()=>openTopic(item.id)}>{item.name}</Button>)}</div>}
    <div className="actions"><Button onClick={()=>openOpportunity(target,level)}>Related opportunities</Button>
      {level==="keyword"&&<Button onClick={()=>openCannibalization(target)}>Cannibalization evidence</Button>}</div>
    {level==="page" && openInvestigation && <nav aria-label="Page investigation reports">
      {["Site Audit","Indexing","Content Intelligence","Change History","Optimization Actions"].map(module=><button key={module} onClick={()=>openInvestigation(module,target)}>{module}</button>)}
    </nav>}
    <details><summary>{level==="keyword"?"Related landing pages":"Associated keywords"}</summary>
      <ul>{data.related.map(item=><li key={item.value}><button className="text-button" onClick={()=>level==="keyword"?openPage(item.value):openKeyword(item.value)}>{item.value}</button>
        {" · "}{fmt(item.impressions)} disclosed query/page impressions {level==="page"&&<button className="text-button" onClick={()=>openCannibalization(item.value)}>Cannibalization</button>}</li>)}</ul>
    </details>
    {data.preferred.length>0&&<details><summary>Preferred-page assignments</summary><ul>{data.preferred.map(item=><li key={item.scope+item.target}>{item.effective} · {item.target} · {item.page}</li>)}</ul></details>}
    {data.actions.length>0&&<details><summary>Optimization history</summary><ul>{data.actions.map((item,index)=><li key={index}>{item.date} · {item.category} · {item.description}
      {item.follow_up&&" · Follow-up "+item.follow_up}</li>)}</ul></details>}
  </Card>;
}
