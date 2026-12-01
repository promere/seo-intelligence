"""Comparable observed changes and bounded plain-text version diffs."""

import asyncio
from difflib import unified_diff
from hashlib import sha256
from urllib.parse import urlsplit

from fastapi.encoders import jsonable_encoder
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert

from app.crawler.network import in_scope
from app.analytics.content import ContentConfig, page_type
from app.models.audit import CrawlRun, CrawlURL
from app.models.content import WebsiteChange
from app.models.indexing import Inspection


def observed_snapshot(url, state, evidence, coverage=None, hosts=None):
    host=(urlsplit(url).hostname or "").removeprefix("www.")
    hosts=hosts or [host,"www."+host]
    status=evidence.get("status")
    if state=="robots":
        return {"url":url,"status":None,"access":"robots-blocked","final":evidence.get("final")}
    if not status or status>=500 or status in {408,429}:
        return None
    html=evidence.get("html") or {}
    return {"url":url,"status":status,"final":evidence.get("final") or url,
        "access":coverage,"redirects":bool(evidence.get("redirects")),
        "title":html.get("title"),"description":html.get("description"),"headings":html.get("heading") or [],
        "canonical":html.get("canonical") or [],"robots":[html.get("robots"),html.get("named_robots"),html.get("x_robots")],
        "hreflang":html.get("hreflang") or [],"schema":html.get("schema_types") or [],
        "structured":html.get("jsonld") or [],"fingerprint":html.get("fingerprint"),"words":html.get("words"),
        "text":html.get("text") or "", "extractor":html.get("extractor",1),"truncated":html.get("truncated",False),
        "language":html.get("language") or "",
        "links":sorted({(link["url"],link.get("anchor") or "") for link in html.get("links",[]) if link.get("url") and in_scope(link["url"],hosts)
                        and (link.get("location") or "") not in {"nav","footer","header","aside"}})}


def compare(before,after):
    if not before or not after:
        return []
    events=[]
    def add(label,category,severity,keys):
        events.append({"label":label,"category":category,"severity":severity,"before":{k:before.get(k) for k in keys},
                       "after":{k:after.get(k) for k in keys}})
    old=before["status"]
    new=after["status"]
    if old!=new:
        severity="Warning" if new in {404,410,401,403} and old and old<400 else "Notice"
        add("HTTP response changed","Technical",severity,["status"])
    if before.get("access")!=after.get("access") and (before.get("access") and after.get("access")):
        severity="Warning" if before["access"]=="Technically indexable" else "Notice"
        add("Observed indexability changed","Technical",severity,["access"])
    if before.get("final")!=after.get("final") or before.get("redirects")!=after.get("redirects"):
        add("Redirect destination changed","Technical","Warning",["final","redirects"])
    if not (old and new and 200<=old<300 and 200<=new<300 and not before.get("redirects") and not after.get("redirects")):
        return events
    for key,label,category in (("title","Title changed","Content"),("description","Meta description changed","Content"),
            ("headings","Heading structure changed","Content"),("canonical","Canonical changed","Technical"),
            ("robots","Robots directives changed","Technical"),("hreflang","Hreflang relationships changed","Technical"),
            ("structured","Structured data changed","Technical")):
        if before[key]!=after[key]:
            if key=="headings" and before["extractor"]!=after["extractor"]:
                events.append({"label":"Heading extraction differs across parser revisions","identity_label":label,
                    "category":"Extraction","severity":"Informational",
                    "before":{"extractor":before["extractor"],"headings":before["headings"]},
                    "after":{"extractor":after["extractor"],"headings":after["headings"]}})
                continue
            if key=="structured":
                # Keep only a fingerprint and a count for potentially large JSON-LD.
                events.append({"label":label,"category":category,"severity":"Notice",
                    "before":{"records":len(before[key]),"hash":sha256(str(before[key]).encode()).hexdigest()},
                    "after":{"records":len(after[key]),"hash":sha256(str(after[key]).encode()).hexdigest()}})
            else:
                add(label,category,"Warning" if key in {"canonical","robots"} else "Notice",[key])
    if before["extractor"]==after["extractor"] and not before["truncated"] and not after["truncated"]:
        if before["fingerprint"]!=after["fingerprint"] and before["words"] and after["words"]:
            a,b=set(before["text"].casefold().split()),set(after["text"].casefold().split())
            drift=1-len(a&b)/max(1,len(a|b))
            delta=after["words"]-before["words"]
            if abs(delta)>=max(25,before["words"]*.15) or drift>=.30:
                label="Main content reduced" if delta<-25 else "Main content expanded" if delta>25 else "Main content replaced"
                add(label,"Content","Warning" if delta<=-before["words"]*.4 else "Notice",["words","fingerprint"])
        added=sorted(set(after["links"])-set(before["links"]))
        removed=sorted(set(before["links"])-set(after["links"]))
        if added or removed:
            events.append({"label":"Internal link observations changed","category":"Links","severity":"Notice",
                            "before":{"removed":removed[:35],"count":len(removed)},
                            "after":{"added":added[:35],"count":len(added)}})
    return events


def version_diff(before,after):
    text_diff=None
    if before and after and before.get("extractor")==after.get("extractor") and not (before.get("truncated") or after.get("truncated")):
        text_diff=list(unified_diff(before["text"][:24000].split(),after["text"][:24000].split(),
                                   fromfile="Earlier snapshot",tofile="Later snapshot",n=5))[:400]
    def small(row):
        return {key:value for key,value in row.items() if key not in {"text","links","structured"}} if row else None
    return {"before":small(before),"after":small(after),"text_diff":text_diff,"changes":compare(before,after)}


async def persist_batch(db,rows):
    for start in range(0,len(rows),100):
        statement=insert(WebsiteChange.__table__)
        await db.execute(statement.on_conflict_do_update(
            index_elements=["project_id","id"], set_={"category":statement.excluded.category,
                "severity":statement.excluded.severity,"evidence":statement.excluded.evidence}),rows[start:start+100])
        await db.commit()


def stored(project_id,url,at,source,event,origin,version=None):
    identifier=sha256(f"{source}\0{url}\0{origin}\0{event.get('identity_label',event['label'])}".encode()).hexdigest()
    return {"id":identifier,"project_id":project_id,"url":url,"category":event["category"],"severity":event["severity"],
            "observed_at":at,"evidence":jsonable_encoder({**event,"source":source,"version":version}),"status":"Open","notes":""}


async def detect(db,project_id,params):
    runs=list(await db.scalars(select(CrawlRun).where(CrawlRun.project_id==project_id,CrawlRun.status=="completed")
                               .order_by(CrawlRun.created_at)))
    config=ContentConfig.model_validate(params.get("config",{}))
    from app.models.analysis import AnalysisJob
    job_id=params.get("job_id")
    previous={}
    prior_maps={}
    written=0
    for run in runs:
        if job_id:
            job=await db.get(AnalysisJob,job_id,populate_existing=True)
            if not job or job.status!="running":
                return None
        rows=[]
        for document in run.summary.get("sitemaps",[]):
            if document.get("kind")!="urlset" or document.get("error") or "entries" not in document:
                continue
            latest={entry["url"] for entry in document["entries"]}
            earlier=prior_maps.get(document["url"])
            if earlier is not None:
                for members,label in ((latest-earlier,"Sitemap URL added"),(earlier-latest,"Sitemap URL removed")):
                    for url in sorted(members):
                        rows.append(stored(project_id,url,run.ended_at or run.created_at,"Sitemap",
                            {"label":label,"category":"Sitemap","severity":"Notice","document":document["url"]},run.id))
            prior_maps[document["url"]]=latest
        if not run.config.get("sitemap_only"):
            stream=await db.stream_scalars(select(CrawlURL).where(CrawlURL.run_id==run.id).execution_options(yield_per=32))
            async for record in stream:
                from app.workers.text_retention import hydrate
                after=observed_snapshot(record.url,record.state,await hydrate(db,record.evidence),run.summary.get("indexability",{}).get(record.url),run.config.get("allowed_hosts"))
                if after is None:
                    continue
                before=previous.get(record.url)
                if before:
                    old_id,old=before
                    events=await asyncio.to_thread(compare,old,after)
                    for event in events:
                        event["language"]=after.get("language") or old.get("language")
                        event["page_type"]=page_type(record.url,record.evidence.get("html") or {},config)
                        rows.append(stored(project_id,record.url,record.fetched_at or run.ended_at or run.created_at,
                                           "Technical crawl",event,run.id,{"before":old_id,"after":str(run.id)}))
                elif after.get("status")==200 and not after.get("redirects"):
                    event={"label":"First observed successful page","category":"Discovery","severity":"Informational",
                           "language":after.get("language"),"page_type":page_type(record.url,record.evidence.get("html") or {},config)}
                    rows.append(stored(project_id,record.url,record.fetched_at or run.ended_at or run.created_at,
                                       "Technical crawl",event,run.id))
                previous[record.url]=(str(run.id),after)
        await db.commit()
        await persist_batch(db,rows)
        written+=len(rows)
    prior_google={}
    rows=[]
    for item in await db.scalars(select(Inspection).where(Inspection.project_id==project_id).order_by(Inspection.id)):
        fields=item.response.get("indexStatusResult") or {}
        current={key:fields.get(key) for key in ("coverageState","verdict","googleCanonical","robotsTxtState","indexingState","pageFetchState")}
        current["category"]=item.category
        older=prior_google.get(item.url)
        if older and current!=older:
            rows.append(stored(project_id,item.url,item.checked_at,"Google URL Inspection",
                {"label":"Recorded Google indexing evidence changed","category":"Indexing",
                 "severity":"Warning" if older["category"]=="Indexed" and current["category"]!="Indexed" else "Notice",
                 "before":older,"after":current},item.id))
        prior_google[item.url]=current
    await db.commit()
    await persist_batch(db,rows)
    return {"observed_candidates":written+len(rows),"runs":len(runs)}
