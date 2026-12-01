import {useEffect,useState} from "react";
import {useData} from "./data";
type Result={project:string;module:string;target:string;label:string;id?:string};
export default function GlobalSearch({project,open}:{project?:string;open:(result:Result)=>void}){
 const [query,setQuery]=useState("");
 const [term,setTerm]=useState("");
 useEffect(()=>{const timer=window.setTimeout(()=>setTerm(query.trim()),250);return ()=>clearTimeout(timer);},[query]);
 const result=useData<Result[]>(term.length>=2?"/search?"+new URLSearchParams({q:term,...(project?{project_id:project}:{})}):undefined);
 return <div className="global-search"><label>Search intelligence <input type="search" maxLength={150} value={query} onChange={event=>setQuery(event.target.value)}/></label>
 {query.length>=2&&result.data&&<ul aria-label="Search results">{result.data.slice(0,20).map((item,index)=><li key={index}><button onClick={()=>{setQuery("");open(item);}}>{item.label}</button><small>{item.module}</small></li>)}{!result.data.length&&<li>No matches</li>}</ul>}
 </div>;
}
