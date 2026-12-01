"""Local audit settings, crawl lifecycle and bounded read endpoints."""

import csv
import io
import uuid
from collections import Counter
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select, text, true, update
from sqlalchemy.dialects.sqlite import insert

from app.api.v1.intelligence import Db, project_or_404
from app.api.v1.keywords import _sanitize_csv_cell
from app.crawler.audit import indexability
from app.crawler.network import CrawlBlocked, CrawlConfig, host_name, in_scope, normalize
from app.models.audit import AuditFinding, AuditReview, CrawlRun, CrawlURL
from app.models.gsc import GSCPageDaily

router=APIRouter(prefix="/projects/{project_id}/audit",tags=["site audit"])


class Review(BaseModel):
    status: Literal["Open","Reviewing","Accepted exception","Ignored","Resolved"]
    notes: str = Field("",max_length=5000)


def checked_config(project,config):
    try:
        domain=host_name(project.primary_domain.removeprefix("www."))
        hosts=[host_name(value.removeprefix("*.")) for value in config.allowed_hosts]
        if any(host!=domain and not host.endswith("."+domain) for host in hosts):
            raise CrawlBlocked("A configured host is outside this project's domain.")
        hosts=[("*." if raw.startswith("*.") else "")+value for raw,value in zip(config.allowed_hosts,hosts)]
        starts=[normalize(url,preserve_query=config.preserve_query) for url in config.start_urls]
        if not starts or any(not in_scope(url,hosts) for url in starts):
            raise CrawlBlocked("Start URLs must use a configured project host.")
        if config.title_min>config.title_max or config.description_min>config.description_max:
            raise CrawlBlocked("Metadata length thresholds must be ordered.")
        return config.model_copy(update={"start_urls":list(dict.fromkeys(starts)),"allowed_hosts":list(dict.fromkeys(hosts))})
    except CrawlBlocked as error:
        raise HTTPException(422,str(error)) from error


def project_config(project):
    domain=project.primary_domain.removeprefix("www.")
    default=CrawlConfig(start_urls=["https://"+project.primary_domain+"/"],allowed_hosts=[domain,"www."+domain])
    return CrawlConfig.model_validate(project.settings.get("crawl_config",default.model_dump()))


@router.get("/config")
async def config(project_id:uuid.UUID,db:Db):
    return project_config(await project_or_404(db,project_id))


@router.put("/config")
async def set_config(project_id:uuid.UUID,db:Db,body:CrawlConfig):
    project=await project_or_404(db,project_id)
    config=checked_config(project,body)
    project.settings={**project.settings,"crawl_config":config.model_dump()}
    await db.commit()
    return config


@router.post("/runs")
async def start(project_id:uuid.UUID,db:Db,body:CrawlConfig|None=None):
    project=await project_or_404(db,project_id)
    config=checked_config(project,body or project_config(project))
    # Serialize the existence check and insert on SQLite.
    await db.commit()
    from sqlalchemy import text
    await db.execute(text("BEGIN IMMEDIATE"))
    active=await db.scalar(select(CrawlRun.id).where(CrawlRun.project_id==project_id,
              CrawlRun.status.in_(("queued","running","paused"))).limit(1))
    if active is not None:
        raise HTTPException(409,"This project already has a crawl to run or resume.")
    run=CrawlRun(project_id=project_id,config=config.model_dump())
    db.add(run)
    await db.flush()
    identifier=run.id
    await db.commit()
    return {"id":identifier}


@router.get("/runs")
async def runs(project_id:uuid.UUID,db:Db,page:int=Query(1,ge=1)):
    items=await db.scalars(select(CrawlRun).where(CrawlRun.project_id==project_id)
                         .order_by(CrawlRun.created_at.desc()).offset((page-1)*25).limit(25))
    return [{"id":item.id,"status":item.status,"date":item.created_at,"ended":item.ended_at,
             "starts":item.config.get("start_urls",[]),"counts":item.summary.get("counts",{}),
             "reason":item.summary.get("reason")} for item in items]


async def require_run(db,project_id,run_id):
    row=await db.get(CrawlRun,run_id)
    if row is None or row.project_id!=project_id:
        raise HTTPException(404,"Crawl run not found.")
    return row


@router.get("/runs/{run_id}")
async def run_status(project_id:uuid.UUID,run_id:uuid.UUID,db:Db):
    run=await require_run(db,project_id,run_id)
    statement=select(CrawlURL.state,func.count()).where(CrawlURL.run_id==run_id).group_by(CrawlURL.state)
    counts=dict((await db.execute(statement)).all())
    data=run.summary
    return {"id":run.id,"status":run.status,"created":run.created_at,"started":run.started_at,"ended":run.ended_at,
            "counts":counts,"discovered":sum(counts.values()),"limit":run.config["max_urls"],"reason":data.get("reason"),
            "active_seconds":data.get("active_seconds",0),"requests":data.get("requests",0),
            "request_rate":round(data.get("requests",0)/max(data.get("active_seconds",0),1),2),
            "statuses":data.get("statuses",{}),"depth":data.get("depth",{}),"severity":data.get("severity",{}),
            "categories":data.get("categories",{}),"indexability":dict(Counter(data.get("indexability",{}).values())),
            "sitemaps":[{k:v for k,v in doc.items() if k!="entries"} for doc in data.get("sitemaps",[])],"robots":data.get("robots",{}),"anchors":data.get("anchors",[]),
            "sitemap_document_limit":data.get("sitemap_document_limit",False),
            "timing":{name:data.get(name) for name in ("rules_ms","graph_ms","parse_ms")},
            "pagerank":dict(Counter(f"{item['pagerank']:.3f}" for item in data.get("graph",{}).values())),
            "incoming_distribution":dict(Counter(str(min(10,item["linking_pages"])) for item in data.get("graph",{}).values())),
            "potential_orphans":sum(item["potential_orphan"] for item in data.get("graph",{}).values())}


@router.post("/runs/{run_id}/{operation}")
async def control(project_id:uuid.UUID,run_id:uuid.UUID,operation:Literal["pause","resume","cancel","retry"],db:Db):
    run=await require_run(db,project_id,run_id)
    choices={"pause":({"queued","running"},"paused"),"resume":({"paused","failed"},"queued"),
             "cancel":({"queued","running","paused"},"cancelled"),"retry":({"failed","completed","paused","cancelled"},"queued")}
    states,target=choices[operation]
    statement=update(CrawlRun).where(CrawlRun.id==run_id,CrawlRun.status.in_(states))
    changed=await db.execute(statement.values(status=target,ended_at=datetime.now(timezone.utc) if target=="cancelled" else None))
    if changed.rowcount!=1:
        raise HTTPException(409,"Crawl status has changed.")
    if operation=="retry":
        evidence_status=func.json_extract(CrawlURL.evidence,"$.status")
        await db.execute(update(CrawlURL).where(CrawlURL.run_id==run_id,or_(CrawlURL.state=="error",evidence_status>=400))
                         .values(state="queued"))
        run.summary={**run.summary,"active_seconds":0,"reason":None}
    await db.commit()
    return {"status":target}


def page_select(run_id,q,kind,sort,indexability_state="",run=None):
    data=CrawlURL.evidence
    status=func.json_extract(data,"$.status")
    redirects=func.json_array_length(data,"$.redirects")
    query=select(CrawlURL.url,CrawlURL.state,CrawlURL.depth,CrawlURL.source,
                 status.label("status"),func.json_extract(data,"$.final").label("final"),
                 func.json_extract(data,"$.html.title").label("title"),
                 func.json_extract(data,"$.html.language").label("language"),
                 func.json_extract(data,"$.sources").label("sources")).where(CrawlURL.run_id==run_id)
    if q: query=query.where(CrawlURL.url.icontains(q,autoescape=True))
    if kind=="redirect": query=query.where(redirects>0)
    if kind=="error": query=query.where(or_(CrawlURL.state=="error",status>=400))
    if kind=="indexable":
        indexability_state="Technically indexable"
    if indexability_state and run is not None:
        matching=[url for url,state in run.summary.get("indexability",{}).items() if state==indexability_state]
        query=query.where(CrawlURL.url.in_(matching))
    if kind=="sitemap": query=query.where(or_(CrawlURL.source=="sitemap",func.json_extract(data,"$.sources").contains('"sitemap"')))
    if kind in {"queued","robots","excluded"}: query=query.where(CrawlURL.state==kind)
    key={"url":CrawlURL.url,"depth":CrawlURL.depth,"status":status}[sort]
    return query.order_by(key,CrawlURL.url)


Kind=Literal["all","redirect","error","indexable","sitemap","queued","robots","excluded"]
Sort=Literal["url","depth","status"]


def filter_architecture(query,run,investigation):
    if not investigation:
        return query
    conditions={
        "orphans":lambda row:row["potential_orphan"],
        "weak":lambda row:row["linking_pages"]<=run.config["weak_links"],
        "deep":lambda row:row["reachable_depth"] is not None and row["reachable_depth"]>=run.config["deep_level"],
        "dead_ends":lambda row:row["dead_end"],
        "broken_links":lambda row:row["broken_outgoing"]>0,
        "redirecting_links":lambda row:row["redirecting_outgoing"]>0,
    }
    if investigation not in conditions:
        raise HTTPException(422,"Unknown architecture investigation.")
    return query.where(CrawlURL.url.in_([url for url,row in run.summary.get("graph",{}).items() if conditions[investigation](row)]))


@router.get("/runs/{run_id}/pages")
async def pages(project_id:uuid.UUID,run_id:uuid.UUID,db:Db,q:str=Query("",max_length=250),
                kind:Kind="all",sort:Sort="url",page:int=Query(1,ge=1),investigation:str="",indexability_state:str=""):
    run=await require_run(db,project_id,run_id)
    query=filter_architecture(page_select(run_id,q,kind,sort,indexability_state,run),run,investigation)
    total=await db.scalar(select(func.count()).select_from(query.order_by(None).subquery()))
    items=(await db.execute(query.offset((page-1)*50).limit(50))).mappings().all()
    return {"items":[{**row,"indexability":run.summary.get("indexability",{}).get(row["url"]),
                      "graph":run.summary.get("graph",{}).get(row["url"])} for row in items],"total":total}


@router.get("/runs/{run_id}/page")
async def page_detail(project_id:uuid.UUID,run_id:uuid.UUID,url:str,db:Db):
    run=await require_run(db,project_id,run_id)
    item=await db.get(CrawlURL,(run_id,url))
    if not item: raise HTTPException(404,"URL was not discovered in this crawl.")
    edges=func.json_each(CrawlURL.evidence,"$.html.links").table_valued("key","value",joins_implicitly=True)
    matches=(await db.execute(select(CrawlURL.url,edges.c.value).select_from(CrawlURL,edges)
        .where(CrawlURL.run_id==run_id,func.json_extract(edges.c.value,"$.url")==url).limit(500))).all()
    import json
    incoming=[{"source":source,**json.loads(value)} for source,value in matches]
    history=(await db.execute(select(CrawlURL.run_id,CrawlURL.fetched_at,func.json_extract(CrawlURL.evidence,"$.status"),CrawlURL.state)
              .join(CrawlRun,CrawlRun.id==CrawlURL.run_id).where(CrawlRun.project_id==project_id,CrawlURL.url==url)
              .order_by(CrawlRun.created_at.desc()).limit(25))).all()
    gsc=await db.scalar(select(GSCPageDaily.page).where(GSCPageDaily.project_id==project_id,
            GSCPageDaily.page.in_(list(set([url,item.evidence.get("final",url)])))).order_by((GSCPageDaily.page==url).desc()).limit(1))
    from app.workers.text_retention import hydrate
    hydrated=await hydrate(db,item.evidence)
    return {"url":url,"original":item.original,"source":item.source,"state":item.state,"depth":item.depth,"discovered":item.discovered_at,
            "fetched":item.fetched_at,"evidence":hydrated,"incoming":incoming,
            "indexability":run.summary.get("indexability",{}).get(url) or indexability({"state":item.state,"url":url,"evidence":item.evidence}),
            "graph":run.summary.get("graph",{}).get(url),"search_console_page":gsc,
            "broken_incoming":run.summary.get("broken_incoming",{}).get(url,0),"redirecting_incoming":run.summary.get("redirecting_incoming",{}).get(url,0),
            "history":[{"run_id":a,"fetched":b,"status":c,"state":d} for a,b,c,d in history]}


@router.get("/runs/{run_id}/graph")
async def graph(project_id:uuid.UUID,run_id:uuid.UUID,db:Db,q:str=Query("",max_length=250),
                focus:str="",language:str="",status:int|None=None,max_depth:int=Query(30,ge=0,le=30)):
    run=await require_run(db,project_id,run_id)
    metrics=run.summary.get("graph",{})
    if not metrics: return {"nodes":[],"edges":[],"eligible":0}
    data=CrawlURL.evidence
    query=select(CrawlURL.url,CrawlURL.depth,func.json_extract(data,"$.html.language").label("lang"),
                 func.json_extract(data,"$.status").label("code"),func.json_extract(data,"$.html.links").label("links")).where(
                 CrawlURL.run_id==run_id,CrawlURL.depth<=max_depth,func.json_extract(data,"$.html").is_not(None))
    if q: query=query.where(CrawlURL.url.icontains(q,autoescape=True))
    if language: query=query.where(func.json_extract(data,"$.html.language").startswith(language,autoescape=True))
    if status: query=query.where(func.json_extract(data,"$.status")==status)
    details=(await db.execute(query.order_by(CrawlURL.depth,CrawlURL.url))).all()
    import json
    urls={row.url for row in details if row.url in metrics}
    edges=[]
    for row in details:
        if row.url not in urls: continue
        for link in json.loads(row.links or "[]"):
            if link["url"] in urls:
                edges.append((row.url,link["url"]))
    if focus:
        chosen={focus}|{target if source==focus else source for source,target in edges if focus in (source,target)}
    else:
        chosen=set(sorted(urls,key=lambda url:(-metrics[url]["pagerank"],url))[:150])
    selected=set(sorted(chosen & urls,key=lambda url:(url!=focus,-metrics[url]["pagerank"],url))[:150])
    return {"nodes":[{"url":row.url,"depth":row.depth,"language":row.lang,"status":row.code,**metrics[row.url]}
                     for row in details if row.url in selected],
            "edges":[{"source":source,"target":target} for source,target in sorted(set(edges)) if source in selected and target in selected][:500],
            "eligible":len(urls)}


def issues_query(project_id,run_id,q,severity,status):
    review=AuditReview
    finding=AuditFinding
    state=func.coalesce(review.status,"Open")
    rows=select(finding, state.label("review_status"), func.coalesce(review.notes,"").label("notes")).outerjoin(
         review,(review.project_id==project_id)&(review.issue_id==finding.issue_id)).where(finding.run_id==run_id)
    if q: rows=rows.where(or_(finding.url.icontains(q,autoescape=True),finding.rule.icontains(q,autoescape=True)))
    if severity: rows=rows.where(finding.severity==severity)
    if status: rows=rows.where(state==status)
    from sqlalchemy import case
    return rows.order_by(case({"Critical":0,"Warning":1,"Notice":2},value=finding.severity,else_=3),finding.url,finding.rule)


@router.get("/runs/{run_id}/issues")
async def issues(project_id:uuid.UUID,run_id:uuid.UUID,db:Db,q:str=Query("",max_length=250),
                severity:str="",status:str="",page:int=Query(1,ge=1)):
    run=await require_run(db,project_id,run_id)
    query=issues_query(project_id,run_id,q,severity,status)
    total=await db.scalar(select(func.count()).select_from(query.order_by(None).subquery()))
    rows=(await db.execute(query.offset((page-1)*50).limit(50))).all()
    return {"items":[{key:getattr(item,key) for key in ("issue_id","url","rule","category","severity","evidence")}
                     |{"status":state,"notes":notes,"detected":run.ended_at} for item,state,notes in rows],"total":total}


@router.put("/reviews/{issue_id}")
async def review(project_id:uuid.UUID,issue_id:str,db:Db,body:Review):
    found=await db.scalar(select(AuditFinding.issue_id).join(CrawlRun,CrawlRun.id==AuditFinding.run_id)
                         .where(CrawlRun.project_id==project_id,AuditFinding.issue_id==issue_id).limit(1))
    if not found: raise HTTPException(404,"Audit finding not found.")
    table=AuditReview.__table__
    stmt=insert(table).values(project_id=project_id,issue_id=issue_id,**body.model_dump())
    await db.execute(stmt.on_conflict_do_update(index_elements=[table.c.project_id,table.c.issue_id],set_=body.model_dump()))
    await db.commit()
    return body


@router.get("/runs/{run_id}/export/{report}")
async def export(project_id:uuid.UUID,run_id:uuid.UUID,report:Literal["pages","issues","links"],db:Db,
                 q:str=Query("",max_length=250),kind:Kind="all",sort:Sort="url",severity:str="",status:str="",destination:str="",investigation:str="",indexability_state:str=""):
    run=await require_run(db,project_id,run_id)
    stream=io.StringIO()
    writer=csv.writer(stream)
    if report=="pages":
        writer.writerow(["URL","State","HTTP status","Depth","Source","Final URL","Indexability","Title"])
        for row in (await db.execute(filter_architecture(page_select(run_id,q,kind,sort,indexability_state,run),run,investigation))).mappings():
            writer.writerow([_sanitize_csv_cell(row["url"]),row["state"],row["status"],row["depth"],row["source"],
                             _sanitize_csv_cell(row["final"]),run.summary.get("indexability",{}).get(row["url"]),_sanitize_csv_cell(row["title"])])
    elif report=="issues":
        writer.writerow(["URL","Rule","Category","Severity","Review","Notes","Recommended action"])
        for item,state,notes in (await db.execute(issues_query(project_id,run_id,q,severity,status))).all():
            writer.writerow([_sanitize_csv_cell(item.url),item.rule,item.category,item.severity,state,
                             _sanitize_csv_cell(notes),_sanitize_csv_cell(item.evidence["recommendation"])])
    else:
        writer.writerow(["Source","Destination","Anchor","Location","Rel","HTTP status","Final URL"])
        import json
        edges=func.json_each(CrawlURL.evidence,"$.html.links").table_valued("key","value",joins_implicitly=True)
        link_url=func.json_extract(edges.c.value,"$.url")
        from sqlalchemy.orm import aliased
        target=aliased(CrawlURL)
        columns=select(CrawlURL.url,edges.c.value,func.json_extract(target.evidence,"$.status"),
                       func.json_extract(target.evidence,"$.final")).select_from(CrawlURL).join(edges,true()).outerjoin(
                       target,(target.run_id==run_id)&(target.url==link_url)).where(CrawlURL.run_id==run_id,link_url.is_not(None))
        if destination: columns=columns.where(link_url==destination)
        columns=columns.limit(25000)
        from app.crawler.network import in_scope
        for source,value,code,final in (await db.execute(columns)).all():
            link=json.loads(value)
            if not in_scope(link["url"],run.config["allowed_hosts"]) or "/cdn-cgi/" in link["url"] or q.lower() not in (source+" "+link["url"]).lower():
                continue
            writer.writerow([_sanitize_csv_cell(source),_sanitize_csv_cell(link["url"]),_sanitize_csv_cell(link["anchor"]),
                             link["location"]," ".join(link["rel"]),code,_sanitize_csv_cell(final)])
    return Response("\ufeff"+stream.getvalue(),media_type="text/csv",
                    headers={"Content-Disposition":f'attachment; filename="audit-{report}.csv"'})
