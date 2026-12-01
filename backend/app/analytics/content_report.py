"""Page intelligence calculated by the existing analysis worker."""

import asyncio
import uuid
from collections import Counter, defaultdict
from datetime import date, timedelta

from sqlalchemy import func, select

from app.analytics.content import ContentConfig, page_type, relevance, similarities
from app.analytics.keywords import classify, group_matches
from app.api.v1.intelligence import groups, profiles, project_or_404
from app.api.v1.topics import resolved
from app.models.analysis import AnalysisJob
from app.models.content import WebsiteChange
from app.models.audit import CrawlRun, CrawlURL
from app.models.cannibalization import PreferredLandingPage
from app.models.gsc import GSCKeywordPageDaily, GSCPageDaily
from app.models.indexing import Inspection
from app.models.topics import TopicCluster, TopicOverride


def calculation(pages, performance, previous, queries, topic_records, group_map, preferred, config, reusable_pairs=None, previous_queries=None):
    pair_rows = [dict(row) for row in reusable_pairs] if reusable_pairs is not None else similarities(pages, config.similarity)
    previous_queries=previous_queries or {}
    overlap = Counter()
    for pair in pair_rows:
        a,b=pair["a"],pair["b"]
        x,y=set(queries[a]),set(queries[b])
        pair["query_overlap"]=round(len(x&y)/len(x|y),3) if x|y else None
        pair["queries"]=sorted(x&y)[:10]
        overlap.update([a,b])
    aggregated = defaultdict(lambda: defaultdict(int))
    for url, evidence in queries.items():
        for query, amount in evidence.items():
            aggregated[query][url]+=amount
    rows, opportunities = [], []
    for url,page in pages.items():
        if not page.get("text"):
            continue
        values=performance.get(url,{})
        previous_values=previous.get(url,{})
        compared=bool(values and previous_values)
        query_rows=[]
        for query, views in sorted(queries[url].items(),key=lambda item:(-item[1],item[0]))[:12]:
            match=relevance(query,page,page.get("anchors",[]))
            assigned=preferred.get(query)
            preferred_score=relevance(query,pages[assigned],pages[assigned].get("anchors",[]))["score"] if assigned in pages else None
            query_rows.append({"query":query,"impressions":views,"relevance":match,"preferred":assigned,
                "dominant":max(aggregated[query],key=aggregated[query].get),
                "preferred_score":preferred_score,"other_pages":sorted(aggregated[query],key=aggregated[query].get,reverse=True)[:6]})
        row={key:value for key,value in page.items() if key not in {"text","heading","links","anchors","images"}}
        row|={"queries":query_rows,"groups":sorted({name for query in queries[url] for name in group_map.get(query,[])}),
              "topics":[],"overlap":overlap[url],"metrics":values,"previous":previous_values,
              "main_heading":next((h["text"] for h in page["heading"] if h["level"]==1),None),
              "excerpt":page["text"][:440]}
        rows.append(row)
        thresholds=config.thresholds_by_type.get(page["page_type"])
        min_impressions=thresholds.minimum_impressions if thresholds else config.min_impressions
        limit=thresholds.relevance if thresholds else config.alignment_threshold
        for observed in query_rows:
            views=observed["impressions"]
            if views<min_impressions or (not thresholds and page["page_type"] in {"Legal or policy page","Contact page","Archive"}):
                continue
            match=observed["relevance"]
            score=match["score"]
            category=None
            if match["components"]["body"]["score"] < .5 and score < limit:
                category="Content expansion"
            elif match["components"]["body"]["score"] >= .5 and max(match["components"][field]["score"] for field in ("title","h1","headings")) < .5:
                category="Title and heading alignment"
            elif compared and values["clicks"]<previous_values["clicks"] and values["impressions"]>=config.min_impressions:
                category="Underperforming content"
            if category:
                priority=round(min(100, 60*(1-score)+max(0,min(40,views/min_impressions*8))),1)
                opportunities.append({"url":url,"query":observed["query"],"kind":category,"score":priority,"impressions":views,
                    "evidence":observed,"reason":"Review query intent and the displayed content evidence before editing."})
    by_url={row["url"]:row for row in rows}
    for pair in pair_rows:
        if pair["query_overlap"] and pair.get("content_similarity",0)>=config.similarity and "Product-template overlap" not in pair["kinds"]:
            opportunities.append({"url":pair["a"],"related":pair["b"],"query":", ".join(pair["queries"]),
                "kind":"Content differentiation","score":round(pair.get("content_similarity",0)*70+pair["query_overlap"]*30,1),
                "evidence":pair,"reason":"Compare page purpose and observed shared queries."})
    topic_queries=defaultdict(int)
    for observed in queries.values():
        for query,impressions in observed.items():
            topic_queries[query]+=impressions
    topics=[]
    for record in topic_records:
        found=defaultdict(int)
        for query in record["members"]:
            for url,views in aggregated.get(query,{}).items():
                if url in pages:
                    found[url]+=views
        ranked=sorted(found,key=lambda url:(-found[url],url))[:12]
        candidates=[]
        for url in ranked:
            if url in by_url:
                by_url[url]["topics"].append({"id":record["id"],"name":record["name"]})
            reps=sorted((query for query in record["members"] if url in aggregated.get(query,{})),
                        key=lambda query:-aggregated[query][url])[:8]
            coverage=[relevance(query,pages[url],pages[url].get("anchors",[]))["score"] for query in reps]
            candidates.append({"url":url,"impressions":found[url],"coverage":round(sum(coverage)/len(coverage),3) if coverage else 0,
                "queries":reps,"headings":[h["text"] for h in pages[url]["heading"][:8]]})
        missing=[query for query in record["members"] if query not in aggregated]
        measured=[{"query":query,"impressions":topic_queries[query],"prior":previous_queries.get(query),
                   "change":topic_queries[query]-previous_queries[query] if query in previous_queries else None}
                  for query in record["members"] if topic_queries[query]]
        topic={**record,"pages":candidates,"missing_observations":len(missing),"primary":ranked[0] if ranked else None,
               "representative":sorted(measured,key=lambda item:-item["impressions"])[:12],
               "possible_subtopics":[query for candidate in candidates for query in candidate["queries"]
                  if relevance(query,pages[candidate["url"]])["components"]["body"]["score"]<.5][:20]}
        topics.append(topic)
        if record["importance"]>=4 and candidates and candidates[0]["coverage"]<config.alignment_threshold and found[candidates[0]["url"]]>=config.min_impressions:
            opportunities.append({"url":candidates[0]["url"],"query":record["name"],"topic":record["id"],"kind":"Strategic topic coverage",
                "score":round(80+record["importance"]*3,1),"evidence":candidates[:4],"reason":"Review business priorities and expand relevant existing coverage."})
        if len(candidates)>=2 and sum(found.values())>=config.min_impressions*3 and max(item["coverage"] for item in candidates)<config.alignment_threshold:
            opportunities.append({"url":candidates[0]["url"],"query":record["name"],"topic":record["id"],"kind":"Evaluate dedicated coverage",
                "score":float(55+min(5,record["importance"])*6),"impressions":sum(found.values()),"evidence":candidates[:5],
                "reason":"Check whether an existing page can cover the topic before creating another landing page."})
    opportunities.sort(key=lambda row:(-row["score"],row["url"],row["query"]))
    return {"pages":sorted(rows,key=lambda row:(-row["metrics"].get("impressions",0),row["url"])),
            "pairs":pair_rows,"topics":topics,"opportunities":opportunities[:300],
            "summary":{"pages":len(rows),"overlap":len(overlap),"exact_pairs":sum("Exact main content" in row["kinds"] for row in pair_rows),
                       "investigations":Counter(item["kind"] for item in opportunities),
                       "declining":sum(bool(row["previous"] and row["metrics"] and
                                            row["metrics"]["clicks"]<row["previous"]["clicks"]) for row in rows)}}


async def run_content(db, project_id, params):
    project=await project_or_404(db,project_id)
    config=ContentConfig.model_validate(params["config"])
    run=await db.get(CrawlRun,uuid.UUID(params["run_id"]))
    if not run or run.project_id!=project_id:
        raise ValueError("Crawl evidence became unavailable.")
    start,end=map(date.fromisoformat,(params["start"],params["end"]))
    days=(end-start).days+1
    graph=run.summary.get("graph",{})
    technical=run.summary.get("indexability",{})
    pages={}
    anchors=defaultdict(set)
    stream=await db.stream_scalars(select(CrawlURL).where(CrawlURL.run_id==run.id,CrawlURL.state=="fetched")
                                  .execution_options(yield_per=32))
    async for row in stream:
        from app.workers.text_retention import hydrate
        evidence=await hydrate(db,row.evidence)
        html=evidence.get("html")
        if not html or evidence.get("redirects"):
            continue
        for link in html.get("links",[]):
            if link.get("url") and link.get("anchor") and len(anchors[link["url"]])<35:
                anchors[link["url"]].add(link["anchor"])
        classification=page_type(row.url,html,config)
        pages[row.url]={key:html.get(key) for key in ("title","description","heading","language","text","fingerprint","words",
            "schema_types","extraction","extractor","intro","canonical","truncated")}
        pages[row.url]|={"url":row.url,"crawl":row.fetched_at,"page_type":classification,"technical":technical.get(row.url),
                        "inbound":graph.get(row.url,{}).get("linking_pages"),"pagerank":graph.get(row.url,{}).get("pagerank"),
                        "inspection":None}
    changes=dict((await db.execute(select(WebsiteChange.url,func.max(WebsiteChange.observed_at))
                  .where(WebsiteChange.project_id==project_id,WebsiteChange.category=="Content").group_by(WebsiteChange.url))).all())
    for url,page in pages.items():
        page["last_change"]=changes.get(url)
        page["anchors"]=sorted(anchors.get(url,[]))
    ranked=select(Inspection.id,func.row_number().over(partition_by=Inspection.url,order_by=Inspection.id.desc()).label("n")
                  ).where(Inspection.project_id==project_id).subquery()
    checked=(await db.execute(select(Inspection.url, Inspection.category, Inspection.checked_at)
             .join(ranked,ranked.c.id==Inspection.id).where(ranked.c.n==1))).all()
    for url,category,at in checked:
        if url in pages:
            pages[url]["inspection"]={"status":category,"at":at}
    async def metrics(first,last):
        model=GSCPageDaily
        observed=(await db.execute(select(model.page,func.sum(model.clicks),func.sum(model.impressions),
            func.sum(model.position*model.impressions)/func.nullif(func.sum(model.impressions),0))
            .where(model.project_id==project_id,model.search_type=="web",model.date.between(first,last))
            .group_by(model.page))).all()
        return {url:{"clicks":clicks,"impressions":views,"position":position,"ctr":clicks/views if views else None}
                for url,clicks,views,position in observed}
    current=await metrics(start,end)
    previous=await metrics(start-timedelta(days=days),start-timedelta(days=1))
    model=GSCKeywordPageDaily
    observations=(await db.execute(select(model.page,model.query,func.sum(model.impressions)).where(
        model.project_id==project_id,model.search_type=="web",model.date.between(start,end))
        .group_by(model.page,model.query).order_by(func.sum(model.impressions).desc()).limit(15000))).all()
    queries=defaultdict(dict)
    for url,query,views in observations:
        if url in pages:
            queries[url][query]=views
    cluster_list=list(await db.scalars(select(TopicCluster).where(TopicCluster.project_id==project_id,TopicCluster.archived.is_(False))))
    overrides=dict((await db.execute(select(TopicOverride.query,TopicOverride.cluster_id).where(
        TopicOverride.project_id==project_id))).all())
    membership=resolved(cluster_list,overrides)
    topic_records=[{"id":str(item.id),"name":item.name,"importance":item.importance,"preferred":item.preferred_page,
                    "members":sorted(membership[item.id])} for item in cluster_list]
    preferred=dict((await db.execute(select(PreferredLandingPage.target,PreferredLandingPage.page).where(
        PreferredLandingPage.project_id==project_id,PreferredLandingPage.scope=="keyword",
        PreferredLandingPage.effective_date<=end).order_by(PreferredLandingPage.effective_date))).all())
    group_rules=await groups(db,project_id)
    profiles_by_query=await profiles(db,project_id)
    brand_terms=project.settings.get("brand_terms",[])
    group_map={query:[group.name for group in group_rules if group_matches(query,group,
            classify(query,brand_terms,profiles_by_query.get(query)))] for query in {q for _,q,_ in observations}}
    coverage=run.summary.get("reason")
    from app.analytics.keywords import coverage as partition_coverage
    page_coverage=await partition_coverage(db,project_id,"page",start,end)
    past_coverage=await partition_coverage(db,project_id,"page",start-timedelta(days=days),start-timedelta(days=1))
    query_coverage=await partition_coverage(db,project_id,"keyword_page",start,end)
    prior_query_coverage=await partition_coverage(db,project_id,"keyword_page",start-timedelta(days=days),start-timedelta(days=1))
    prior_queries={}
    if query_coverage["complete"] and prior_query_coverage["complete"]:
        prior_queries=dict((await db.execute(select(model.query,func.sum(model.impressions)).where(
            model.project_id==project_id,model.search_type=="web",
            model.date.between(start-timedelta(days=days),start-timedelta(days=1))).group_by(model.query))).all())
    previous_report=await db.scalar(select(AnalysisJob.result).where(AnalysisJob.project_id==project_id,
        AnalysisJob.kind=="content", AnalysisJob.status=="completed", AnalysisJob.parameters["run_id"].as_string()==params["run_id"])
        .order_by(AnalysisJob.created_at.desc()).limit(1))
    cached_pairs=None
    if previous_report and previous_report.get("method")==4 and previous_report["config"]==config.model_dump():
        cached_pairs=previous_report["pairs"]
    await db.commit()
    if not page_coverage["complete"] or not past_coverage["complete"]:
        previous={}
    return {**await asyncio.to_thread(calculation,pages,current,previous,queries,topic_records,group_map,preferred,config,cached_pairs,prior_queries),
            "method":4,"similarity_reused":cached_pairs is not None,"config":config.model_dump(),"run":params["run_id"],"start":start,"end":end,"crawl_coverage":coverage,
            "page_coverage":page_coverage,"query_coverage":query_coverage,"previous_coverage":past_coverage}
