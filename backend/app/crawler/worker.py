"""Separate native crawler worker with a persistent frontier and bounded fetches."""

import asyncio
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import monotonic, perf_counter
from urllib.parse import urljoin, urlsplit

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.engine import make_url

from app.core.config import settings
from app.core.database import async_session_factory
from app.core.logging import logger
from app.crawler.audit import RULES, audit
from app.crawler.extract import extract, robots_allowed, robots_rules, sitemap
from app.crawler.network import (PRODUCT, REDIRECTS, CrawlBlocked, CrawlConfig, exclusion,
                                 http_get, in_scope, normalize)
from app.models.audit import AuditFinding, CrawlRun, CrawlURL
from app.models.gsc import GSCPageDaily
from app.models.project import Project
from app.workers.heartbeat import heartbeat
from app.workers.process_lock import process_lock


def now():
    return datetime.now(timezone.utc)


class Fetcher:
    def __init__(self, config, request=None):
        self.config=config
        self.request=request or http_get
        self.locks={}
        self.last={}
        self.robot_locks={}
        self.robots={}
        self.request_count=0

    async def hop(self,url,limit):
        host=urlsplit(url).hostname
        lock=self.locks.setdefault(host,asyncio.Lock())
        async with lock:
            interval=1/self.config.requests_per_second
            wait=self.last.get(host,0)+interval-monotonic()
            if wait>0:
                await asyncio.sleep(wait)
            self.last[host]=monotonic()
            self.request_count+=1
            return await asyncio.to_thread(self.request,url,self.config,limit)

    async def robot(self,url):
        origin=urlsplit(url)
        key=f"{origin.scheme}://{origin.netloc}"
        lock=self.robot_locks.setdefault(key,asyncio.Lock())
        async with lock:
            if key in self.robots:
                return self.robots[key]
            result,body=await self.fetch(key+"/robots.txt",False,512_000)
            code=result.get("status")
            if code and 200<=code<300:
                rules,documents=robots_rules(body.decode("utf-8-sig","replace"),PRODUCT)
            elif code in (404,410):
                rules,documents=[],[]
            else:
                rules,documents=[(False,"/")],[]
            self.robots[key]={"rules":rules,"sitemaps":documents,"status":code,"error":result.get("error")}
            return self.robots[key]

    async def fetch(self,url,guard=True,limit=None):
        current=url
        hops=[]
        seen={url}
        retries=0
        started=monotonic()
        def output(**evidence):
            return {"requested":url,"final":current,"redirects":hops,"retries":retries,
                    "duration_ms":round((monotonic()-started)*1000,1),**evidence}
        for _ in range(self.config.max_redirects+1):
            if not in_scope(current,self.config.allowed_hosts):
                return output(error="Redirect outside configured hosts",outcome="excluded"),b""
            if guard and self.config.obey_robots:
                policy=await self.robot(current)
                path=urlsplit(current)
                resource=path.path+("?"+path.query if path.query else "")
                if not robots_allowed(resource,policy["rules"]):
                    return output(error="Blocked by robots.txt",outcome="robots"),b""
            for attempt in range(self.config.retries+1):
                try:
                    status,headers,body,response_ms,size=await self.hop(current,limit)
                except CrawlBlocked as error:
                    return output(error=str(error),outcome="excluded"),b""
                except (OSError,ValueError,EOFError) as error:
                    if attempt>=self.config.retries:
                        return output(error=f"Network or response failure ({type(error).__name__})",outcome="error"),b""
                else:
                    if status not in {500,502,503,504} or attempt>=self.config.retries:
                        break
                    if headers.get("retry-after"):
                        # Never retry a server that explicitly asks us to wait.
                        break
                retries+=1
                await asyncio.sleep(2**attempt)
            if status not in REDIRECTS:
                return output(status=status,headers=headers,response_ms=response_ms,bytes=size,
                              content_type=headers.get("content-type",""),outcome="fetched"),body
            location=headers.get("location")
            try:
                target=normalize(location,current,self.config.preserve_query)
            except CrawlBlocked:
                return output(status=status,error="Invalid redirect destination",outcome="error"),b""
            hops.append({"url":current,"status":status,"destination":target})
            if target in seen:
                return output(status=status,error="Redirect loop",outcome="error"),b""
            if not in_scope(target,self.config.allowed_hosts):
                return output(status=status,error="Redirect outside configured hosts",outcome="excluded"),b""
            if guard:
                reason=exclusion(target,self.config,0)
                if reason:
                    return output(status=status,error=reason,outcome="excluded"),b""
            seen.add(target)
            current=target
        return output(error="Redirect hop limit",outcome="error"),b""


async def add_discoveries(session,run_id,config,entries,limit=None):
    existing=int(await session.scalar(select(func.count()).select_from(CrawlURL).where(CrawlURL.run_id==run_id)) or 0)
    limit=config.max_urls if limit is None else limit
    candidates={}
    for original,base,source,depth,metadata in entries:
        try:
            url=normalize(original,base,config.preserve_query)
        except CrawlBlocked:
            continue
        if not in_scope(url,config.allowed_hosts):
            continue
        item=candidates.setdefault(url,{"run_id":run_id,"url":url,"original":original,"source":source,"depth":depth,
                    "state":"queued","evidence":{"sources":[]}})
        evidence=item["evidence"]
        if source not in evidence["sources"]: evidence["sources"].append(source)
        evidence.update(metadata)
        reason=exclusion(url,config,depth)
        if reason:
            item["state"]="excluded"
            evidence["error"]=reason
    for start in range(0,len(candidates),300):
        urls=list(candidates)[start:start+300]
        rows=list(await session.scalars(select(CrawlURL).where(CrawlURL.run_id==run_id,CrawlURL.url.in_(urls))))
        current={row.url:row for row in rows}
        fresh=[]
        for url in urls:
            item=candidates[url]
            row=current.get(url)
            if row:
                evidence=dict(row.evidence)
                evidence["sources"]=sorted(set([row.source,*evidence.get("sources",[]),*item["evidence"]["sources"]]))
                if "sitemap_lastmod" in item["evidence"]:
                    evidence["sitemap_lastmod"]=item["evidence"]["sitemap_lastmod"]
                row.evidence=evidence
                if item["depth"]<row.depth:
                    row.depth=item["depth"]
                    if row.state=="excluded" and evidence.get("error")=="Depth limit":
                        row.state="queued"
            elif existing<limit:
                fresh.append(item);existing+=1
        if fresh:
            await session.execute(insert(CrawlURL.__table__),fresh)
    return existing


async def initialize(session,run,fetcher,should_stop,deadline):
    config=fetcher.config
    initial=[(url,None,"start",0,{}) for url in config.start_urls]
    # Leave capacity for navigation so a large sitemap or Search Console history
    # cannot consume the entire frontier before the start URLs are fetched.
    seed_limit=config.max_urls if not config.links else min(config.max_urls,max(len(initial),config.max_urls//2))
    if config.search_console:
        landed=list(await session.scalars(select(GSCPageDaily.page).where(GSCPageDaily.project_id==run.project_id)
                       .group_by(GSCPageDaily.page).order_by(func.sum(GSCPageDaily.impressions).desc()).limit(config.max_urls)))
        initial.extend((url,None,"search_console",0,{}) for url in landed)
    await add_discoveries(session,run.id,config,initial,limit=seed_limit)
    await session.commit()
    documents=[]
    if config.sitemaps:
        frontier=[]
        for seed in config.start_urls:
            policy=await fetcher.robot(seed)
            locations=policy["sitemaps"] or [urljoin(seed,"/sitemap.xml")]
            frontier.extend((location,seed,0) for location in locations)
        seen,entries_seen=set(),set()
        while frontier and len(seen)<config.max_sitemaps and not should_stop.is_set() and monotonic()<deadline:
            current=await session.scalar(select(CrawlRun.status).where(CrawlRun.id==run.id))
            await session.commit()
            if current!="running": break
            raw,base,depth=frontier.pop(0)
            try:
                url=normalize(raw,base,False)
                if not in_scope(url,config.allowed_hosts) or url in seen or depth>3: continue
            except CrawlBlocked:
                continue
            seen.add(url)
            evidence,body=await fetcher.fetch(url,True,2_000_000)
            document={"url":url,"status":evidence.get("status"),"error":evidence.get("error"),"urls":0,"duplicates":0}
            try:
                if document["status"]!=200: raise CrawlBlocked(document["error"] or "Sitemap did not return HTTP 200.")
                kind,entries=await asyncio.to_thread(sitemap,body)
                document["kind"]=kind
                document["redirects"]=evidence.get("redirects",[])
                if kind=="sitemapindex":
                    document["children"]=[entry["url"] for entry in entries[:config.max_sitemaps]]
                    frontier.extend((entry["url"],url,depth+1) for entry in entries[:config.max_sitemaps])
                else:
                    discovered=[]
                    for entry in entries:
                        try: key=normalize(entry["url"],url,config.preserve_query)
                        except CrawlBlocked: continue
                        if not in_scope(key,config.allowed_hosts): continue
                        duplicate=key in entries_seen
                        entries_seen.add(key)
                        document["duplicates"]+=int(duplicate)
                        discovered.append((entry["url"],url,"sitemap",0,{"sitemap_lastmod":entry["lastmod"]}))
                    document["urls"]=len(discovered)
                    document["entries"]=[{"url":url,"lastmod":meta["sitemap_lastmod"]} for url,_,_,_,meta in discovered]
                    await add_discoveries(session,run.id,config,discovered,limit=seed_limit)
                    await session.commit()
            except (ValueError,OSError,EOFError) as error:
                document["error"]=str(error)
            documents.append(document)
        current=await session.scalar(select(CrawlRun.status).where(CrawlRun.id==run.id))
        await session.commit()
        if current!="running" or should_stop.is_set(): return False
    run.summary={**run.summary,"initialized":True,"sitemaps":documents,"robots":fetcher.robots,
                 "sitemap_document_limit":bool(config.sitemaps and frontier and len(documents)>=config.max_sitemaps)}
    await session.commit()
    return True


async def fetch_url(fetcher, item):
    result,body=await fetcher.fetch(item["url"])
    content_type=result.get("content_type","").lower()
    status=result.get("status",0)
    if result.get("outcome")=="fetched" and 200<=status<300 and (
            "text/html" in content_type or "application/xhtml+xml" in content_type):
        started=perf_counter()
        try:
            result["html"]=await asyncio.to_thread(extract,body,result["final"],result["headers"])
        except (ValueError,RecursionError,LookupError) as error:
            result["parse_error"]=type(error).__name__
        result["parse_ms"]=round((perf_counter()-started)*1000,1)
    return {**item["evidence"],**result}


async def finish(session,run,config,reason):
    records=(await session.execute(select(CrawlURL.url,CrawlURL.source,CrawlURL.state,CrawlURL.evidence,CrawlURL.depth)
                                   .where(CrawlURL.run_id==run.id))).mappings().all()
    await session.commit()
    issues,index,graph,measure=await asyncio.to_thread(audit,records,config,config.start_urls)
    for document in run.summary.get("sitemaps",[]):
        for key,rule in (("error","sitemap_error"),("duplicates","sitemap_duplicate")):
            if document.get(key) and rule not in config.disabled_rules and rule not in config.rule_exceptions.get(document["url"],[]):
                from hashlib import sha256
                category,severity,action=RULES[rule]
                issues.append({"issue_id":sha256(f'{rule}\0{document["url"]}'.encode()).hexdigest(),"url":document["url"],
                               "rule":rule,"category":category,"severity":severity,
                               "evidence":{"recommendation":action,"observations":[document]}})
    expected="running"
    confirmed=await session.execute(update(CrawlRun).where(CrawlRun.id==run.id,CrawlRun.status==expected)
                                    .values(status="completed",ended_at=now()))
    if confirmed.rowcount!=1:
        await session.rollback()
        return
    await session.execute(delete(AuditFinding).where(AuditFinding.run_id==run.id))
    if issues:
        await session.execute(insert(AuditFinding.__table__),[{"run_id":run.id,**item} for item in issues])
    run.summary={**run.summary,"reason":reason,"counts":dict(Counter(item["state"] for item in records)),
                 "statuses":dict(Counter(str(item["evidence"]["status"]) for item in records if item["evidence"].get("status"))),
                 "indexability":index,"graph":graph,"severity":dict(Counter(item["severity"] for item in issues)),
                 "categories":dict(Counter(item["category"] for item in issues)),
                 "depth":dict(Counter(str(item["depth"]) for item in records)),
                 "parse_ms":round(sum(item["evidence"].get("parse_ms",0) for item in records),1),**measure}
    await session.commit()


async def crawl(session,run,should_stop,request=None):
    config=CrawlConfig.model_validate(run.config)
    fetcher=Fetcher(config,request)
    existing=run.summary
    if existing.get("robots"):
        fetcher.robots=dict(existing["robots"])
    accumulated=existing.get("active_seconds",0)
    request_count=existing.get("requests",0)
    started=monotonic()
    if not existing.get("initialized"):
        if not await initialize(session,run,fetcher,should_stop,started+max(0,config.max_seconds-accumulated)): return
    if config.sitemap_only:
        run.summary={**run.summary,"active_seconds":round(accumulated+monotonic()-started,2),
                     "requests":request_count+fetcher.request_count}
        await session.commit()
        await finish(session,run,config,"Sitemap snapshot")
        return
    while not should_stop.is_set():
        heartbeat("crawler")
        status=await session.scalar(select(CrawlRun.status).where(CrawlRun.id==run.id))
        if status!="running": return
        if accumulated+monotonic()-started>=config.max_seconds:
            await session.commit()
            await finish(session,run,config,"Duration limit")
            return
        rows=list(await session.scalars(select(CrawlURL).where(CrawlURL.run_id==run.id,CrawlURL.state=="queued")
                  .order_by(CrawlURL.depth,CrawlURL.discovered_at,CrawlURL.url).limit(config.concurrency)))
        await session.commit()
        if not rows:
            await finish(session,run,config,"URL limit" if
                (await session.scalar(select(func.count()).select_from(CrawlURL).where(CrawlURL.run_id==run.id)))>=config.max_urls else "Frontier exhausted")
            return
        # The OS lock gives this worker exclusive ownership. The fetched batch is committed as one unit.
        snapshots=[{"url":row.url,"evidence":row.evidence} for row in rows]
        results=await asyncio.gather(*(fetch_url(fetcher,item) for item in snapshots))
        queued=[]
        for row,result in zip(rows,results):
            row.state=result["outcome"]
            row.fetched_at=now()
            row.evidence=result
            if result.get("outcome")=="fetched" and result["final"]!=row.url:
                queued.append((result["final"],None,"redirect",row.depth,{}))
            html=result.get("html")
            if html and config.links:
                queued.extend((link["url"],result["final"],"link",row.depth+1,{}) for link in html["links"]
                              if link["url"] and "nofollow" not in link["rel"])
            if html and config.verify_images:
                queued.extend((item["url"],result["final"],"image",row.depth+1,{}) for item in html["images"][:30] if item["url"])
        await add_discoveries(session,run.id,config,queued)
        run.summary={**run.summary,"active_seconds":round(accumulated+monotonic()-started,2),
                     "requests":request_count+fetcher.request_count,"robots":fetcher.robots}
        await session.commit()


async def schedule_refresh(session):
    from app.models.operations import LocalTask
    task=await session.get(LocalTask,"sitemaps")
    if task and task.config:
        return
    from app.api.v1.audit import project_config

    latest = select(func.max(CrawlRun.created_at)).where(CrawlRun.project_id == Project.id).scalar_subquery()
    eligible = (await session.execute(select(Project, latest.label("previous")).where(
        Project.status == "active", Project.settings["sitemap_monitoring"].as_boolean().is_(True)
    ))).all()
    for project, previous in eligible:
        cutoff = now().replace(tzinfo=None) - timedelta(days=7)
        if previous is not None and previous.replace(tzinfo=None) > cutoff:
            continue
        config = project_config(project)
        if config.sitemaps:
            session.add(CrawlRun(project_id=project.id, config=config.model_copy(update={"sitemap_only":True,"max_urls":1,"max_sitemaps":40,"start_urls":config.start_urls}).model_dump()))
    await session.commit()

async def worker(stop_event):
    from sqlalchemy.exc import OperationalError

    lock=Path(make_url(settings.database_url).database).with_suffix(".crawler.lock")
    with process_lock(lock) as owned:
        if not owned:
            raise RuntimeError("Another crawler worker owns this application database.")
        recover=True
        next_refresh=0.0
        delay=1
        while not stop_event.is_set():
            heartbeat("crawler")
            try:
                async with async_session_factory() as session:
                    if recover:
                        await session.execute(update(CrawlRun).where(CrawlRun.status=="running").values(status="queued"))
                        await session.commit()
                        recover=False
                    if monotonic()>=next_refresh:
                        await schedule_refresh(session)
                        next_refresh=monotonic()+120
                    next_run=select(CrawlRun.id).where(CrawlRun.status=="queued").order_by(CrawlRun.created_at).limit(1).scalar_subquery()
                    identifier=await session.scalar(update(CrawlRun).where(CrawlRun.id==next_run,CrawlRun.status=="queued")
                        .values(status="running",started_at=func.coalesce(CrawlRun.started_at,now()),ended_at=None).returning(CrawlRun.id))
                    await session.commit()
                    if identifier:
                        run=await session.get(CrawlRun,identifier)
                        await session.commit()
                        try:
                            await crawl(session,run,stop_event)
                        except OperationalError:
                            raise
                        except Exception as exc:
                            await session.rollback()
                            logger.error("Site crawl failed",run_id=str(identifier),error=type(exc).__name__)
                            await session.execute(update(CrawlRun).where(CrawlRun.id==identifier,CrawlRun.status=="running")
                                                  .values(status="failed",ended_at=now()))
                            await session.commit()
                delay=1
            except OperationalError as error:
                if "database is locked" not in str(error.orig).lower():
                    raise
                logger.warning("Crawler database busy; retrying")
                recover=True
                delay=min(delay*2,30)
            try:
                await asyncio.wait_for(stop_event.wait(),timeout=delay)
            except TimeoutError:
                pass
