"""Persistent observations, decisions and optionally delivered alert digests."""

import asyncio
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from urllib.parse import urlsplit, urlunsplit
import json
import os
import smtplib
import ssl
from email.message import EmailMessage

from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text

from app.core.config import settings
from app.crawler.network import PinnedHTTP, normalize, public_addresses
from app.models.analysis import AnalysisJob
from app.models.audit import AuditFinding, CrawlRun
from app.models.content import ActionLifecycle, WebsiteChange
from app.models.gsc import GSCPropertyDaily, SyncPartition
from app.models.indexing import InspectionJob
from app.models.jobs import SyncJob
from app.models.opportunities import OptimizationAction
from app.models.project import Project
from app.models.operations import LocalTask, Notification, NotificationEvent, OperationsSetting, utcnow

class AlertPolicy(BaseModel):
    disabled:list[str]=Field(default_factory=list,max_length=60)
    severity:dict[str,str]=Field(default_factory=dict,max_length=60)
    decline:float=Field(.25,ge=.05,le=.95)
    minimum_impressions:int=Field(100,ge=10)
    persistence_days:int=Field(4,ge=2,le=7)
    cooldown_hours:int=Field(24,ge=1,le=720)
    minimum_position_change:float=Field(2,ge=.5,le=20)
    freshness_days:int=Field(7,ge=4,le=30)
    quiet_start:int=Field(22,ge=0,le=23)
    quiet_end:int=Field(8,ge=0,le=23)
    digest:str=Field("daily",pattern="^(daily|weekly)$")


def stable(value):
    return sha256(json.dumps(jsonable_encoder(value),sort_keys=True,ensure_ascii=False).encode()).hexdigest()


async def observe(db, project, category, target, title, evidence, clock, policy, severity="Warning"):
    if category in policy.disabled:
        return
    key=stable([str(project),category,target])
    fingerprint=stable(evidence)
    data=jsonable_encoder({"category":category,"target":target,"title":title,"evidence":evidence,
                           "severity":policy.severity.get(category,severity)})
    row=await db.get(Notification,key)
    if row:
        if row.fingerprint==fingerprint:
            if row.status=="Snoozed" and row.until and row.until<=clock:
                row.status,row.updated_at,row.until="Open",clock,None
                db.add(NotificationEvent(notification_key=key,status="Open",data={"reason":"Snooze elapsed"}))
            return
        if row.status=="Open" and clock-row.updated_at<timedelta(hours=policy.cooldown_hours):
            return
        row.fingerprint,row.data,row.status,row.updated_at,row.until=fingerprint,data,"Open",clock,None
    else:
        row=Notification(key=key,project_id=project,fingerprint=fingerprint,data=data,status="Open",updated_at=clock)
        db.add(row)
        await db.flush()
    db.add(NotificationEvent(notification_key=key,status="Open",data=data))


def performance_alerts(current, previous, policy):
    if len(current)!=7 or len(previous)!=7:
        return {}
    def metric(rows,name):
        impressions=sum(item.impressions for item in rows)
        if name=="ctr":
            return sum(item.clicks for item in rows)/impressions if impressions else None
        if name=="position":
            good=[item for item in rows if item.position is not None]
            base=sum(item.impressions for item in good)
            return sum(item.position*item.impressions for item in good)/base if base else None
        return sum(getattr(item,name) for item in rows)
    if min(sum(row.impressions for row in current),sum(row.impressions for row in previous))<policy.minimum_impressions:
        return {}
    output={}
    for name in ("clicks","impressions","ctr","position"):
        old,new=metric(previous,name),metric(current,name)
        if old is None or new is None:
            continue
        if name=="position":
            worsening=new-old>=policy.minimum_position_change
        else:
            worsening=old>0 and (old-new)/old>=policy.decline
        if not worsening:
            continue
        paired=zip(current,previous)
        def deteriorated(a,b):
            x,y=metric([a],name),metric([b],name)
            return x is not None and y is not None and (x>y if name=="position" else x<y)
        if sum(deteriorated(a,b) for a,b in paired)>=policy.persistence_days:
            output[name]={"before":round(old,5),"after":round(new,5)}
    return output


TECHNICAL_RULES={"http_4xx","redirect_loop","link_error","canonical_target","canonical_loop","canonical_conflict",
                 "sitemap_error","hreflang_reciprocal","hreflang_canonical"}


async def project_alerts(db,project,clock):
    from app.api.v1.indexing import overview
    from app.api.v1.investigations import investigations
    from app.services.gsc_sync_service import finalized_cutoff
    policy=AlertPolicy.model_validate(project.settings.get("alerts",{}))
    end=finalized_cutoff()
    start=end-timedelta(days=13)
    parts=(await db.execute(select(SyncPartition.date,SyncPartition.completeness).where(
        SyncPartition.project_id==project.id,SyncPartition.dataset_type=="property",SyncPartition.search_type=="web",
        SyncPartition.aggregation_type=="byProperty",SyncPartition.date.between(start,end),SyncPartition.fetched_at.is_not(None)))).all()
    if len(parts)==14 and all(row.completeness!="exposure_limit" for row in parts):
        facts=list(await db.scalars(select(GSCPropertyDaily).where(GSCPropertyDaily.project_id==project.id,
            GSCPropertyDaily.search_type=="web",GSCPropertyDaily.aggregation_type=="byProperty",
            GSCPropertyDaily.date.between(start,end)).order_by(GSCPropertyDaily.date)))
        for name,evidence in performance_alerts(facts[7:],facts[:7],policy).items():
            await observe(db,project.id,"performance",name,"Sustained change in "+name,evidence,clock,policy)
    for level in ("page","keyword"):
        trend=await db.scalar(select(AnalysisJob).where(AnalysisJob.project_id==project.id,AnalysisJob.kind=="trends",
            AnalysisJob.status=="completed",AnalysisJob.created_at>=clock-timedelta(days=14),
            AnalysisJob.parameters["level"].as_string()==level).order_by(AnalysisJob.created_at.desc()).limit(1))
        if not trend or not trend.result or not trend.result["coverage"]["complete"] or not trend.result["comparison_coverage"]["complete"]:
            continue
        for finding in trend.result["findings"][:60]:
            clicks=finding["metrics"]["clicks"]
            impressions=finding["metrics"]["impressions"]
            if clicks["classification"] not in {"Declining","Strongly declining"} or not clicks["reliable"]:
                continue
            if (impressions["previous"] or 0)<policy.minimum_impressions or clicks["relative"] is None or clicks["relative"] > -policy.decline:
                continue
            await observe(db,project.id,level+"_performance",finding["target"],
                "Important "+level+" is declining",{"target":finding["target"],"delta":clicks["change"]},clock,policy)
    newest=await db.scalar(select(func.max(SyncPartition.date)).where(SyncPartition.project_id==project.id,
        SyncPartition.dataset_type=="property",SyncPartition.fetched_at.is_not(None)))
    if newest and (end-newest).days>=policy.freshness_days:
        await observe(db,project.id,"data_freshness","search_console","Finalized Search Console data is stale",
                      {"latest":str(newest)},clock,policy)
    current=await db.scalar(select(CrawlRun).where(CrawlRun.project_id==project.id,CrawlRun.status=="completed",
        func.coalesce(CrawlRun.config["sitemap_only"].as_boolean(),False).is_(False)).order_by(CrawlRun.created_at.desc()).limit(1))
    if current:
        found=list(await db.scalars(select(AuditFinding).where(AuditFinding.run_id==current.id,
                              AuditFinding.rule.in_(TECHNICAL_RULES)).limit(25)))
        for finding in found:
            if finding.rule in {"http_4xx","link_error"} and not any(item.get("status") in {404,410} for item in finding.evidence.get("observations",[])):
                continue
            await observe(db,project.id,"technical",finding.url+" "+finding.rule,finding.rule.replace("_"," ").title(),
                  {"url":finding.url,"rule":finding.rule},clock,policy,finding.severity)
    latest_map=await db.scalar(select(CrawlRun).where(CrawlRun.project_id==project.id,CrawlRun.status=="completed",
        CrawlRun.config["sitemap_only"].as_boolean().is_(True)).order_by(CrawlRun.created_at.desc()).limit(1))
    if latest_map:
        for item in latest_map.summary.get("sitemaps",[]):
            if item.get("error") and item.get("url"):
                await observe(db,project.id,"sitemap",item["url"],"Sitemap monitoring found an error",
                    {"url":item["url"],"status":item.get("status"),"error":item["error"]},clock,policy)
    changes=list(await db.scalars(select(WebsiteChange).where(WebsiteChange.project_id==project.id,
        WebsiteChange.category.in_(("Indexing","Sitemap","Technical","Content","Links")),
        WebsiteChange.observed_at>=clock-timedelta(days=14),WebsiteChange.status.not_in(("Resolved","Accepted exception")))
        .order_by(WebsiteChange.observed_at.desc()).limit(80)))
    for row in changes:
        label=row.evidence["label"]
        notable=(row.severity in {"Warning","Critical"} or label in {"Sitemap URL removed","Hreflang relationships changed"})
        if not notable:
            continue
        await observe(db,project.id,row.category.casefold(),row.url+" "+label,label,
            {"url":row.url,"before":row.evidence.get("before"),"after":row.evidence.get("after")},clock,policy,row.severity)
    if "investigations" not in policy.disabled:
        items=(await investigations(project.id,db))["items"]
        for item in items[:70]:
            if item["status"] in {"Accepted exception","Resolved","Planned"}:
                continue
            for finding in item["findings"]:
                value=finding.get("priority")
                if finding["source"] in {"Content Intelligence","Opportunities"} and isinstance(value,(int,float)) and value>=70:
                    await observe(db,project.id,"investigations",item["target"]+" "+item["family"],item["family"],
                        {"target":item["target"],"source":finding["source"],"reason":finding["reason"],"priority":round(value)},
                        clock,policy,"Notice")
    action_rows=(await db.execute(select(OptimizationAction,ActionLifecycle.details).outerjoin(ActionLifecycle)
                      .where(OptimizationAction.project_id==project.id).limit(150))).all()
    for action,state in action_rows:
        state=state or {}
        if state.get("status") in {"Evaluated","Abandoned"}:
            continue
        planned=state.get("planned")
        implemented=state.get("implemented")
        from datetime import date
        today=clock.astimezone(settings.local_timezone).date()
        due=[("Follow-up due",action.follow_up_date),
             ("Planned action due",date.fromisoformat(planned) if planned and not implemented else None),
             ("Eligible for evaluation",date.fromisoformat(implemented)+timedelta(days=7+state.get("delay",2)) if implemented else None)]
        for title,day in due:
            if day and day<=today:
                await observe(db,project.id,"reminder",str(action.id)+" "+title,title,
                    {"target":action.target,"due":str(day)},clock,policy,"Notice")


async def evaluate_alerts(db):
    clock=utcnow()
    await db.commit()
    projects=list(await db.scalars(select(Project).where(Project.status=="active")))
    for project in projects:
        await project_alerts(db,project,clock)
        await db.commit()
    policy=AlertPolicy()
    for model,kind,date_field in ((AnalysisJob,"analysis",AnalysisJob.created_at),(CrawlRun,"crawl",CrawlRun.created_at),
                          (SyncJob,"synchronization",SyncJob.created_at),(InspectionJob,"inspection",InspectionJob.available)):
        values=list(await db.scalars(select(model).where(model.status=="failed",date_field>=clock-timedelta(days=14))
                                    .order_by(date_field.desc()).limit(30)))
        for row in values:
            identifier=getattr(row,"id",getattr(row,"url",""))
            await observe(db,row.project_id,"job_failure",str(identifier),f"{kind.title()} job failed",
                          {"job":str(identifier),"kind":getattr(row,"kind",kind)},clock,policy)
    from app.workers.operations import storage_policy
    from app.workers.storage import database_path
    storage=await storage_policy(db)
    database=database_path()
    if database.is_file() and database.stat().st_size>=storage.storage_warn_mb*1048576:
        await observe(db,None,"storage","database","Database exceeds the configured storage threshold",
                      {"threshold_mib":storage.storage_warn_mb},clock,policy)
    if await db.scalar(text("SELECT 1 FROM sqlite_master WHERE type='table' AND name='apscheduler_jobs'")):
        scheduled=await db.scalar(text("SELECT next_run_time FROM apscheduler_jobs WHERE id='sync_queue'"))
        if scheduled and clock.timestamp()-scheduled>180:
            await observe(db,None,"heartbeat","search_console_scheduler","Search Console scheduler clock is stale",
                          {"worker":"Search Console"},clock,policy)
    for job in await db.scalars(select(CrawlRun).where(CrawlRun.status=="running",
                                  CrawlRun.started_at<clock-timedelta(hours=6)).limit(10)):
        await observe(db,job.project_id,"stalled_job",str(job.id),"Crawl has been running longer than six hours",
                     {"started":str(job.started_at)},clock,policy)
    for row in await db.scalars(select(LocalTask)):
        if row.state.get("status")=="Failed":
            await observe(db,None,"operations",row.key,row.key.replace("_"," ").title()+" failed",
                          {"task":row.key,"error":row.state.get("error")},clock,policy)
    from app.api.v1.reports import Definition,windows
    from app.models.reporting import ReportDefinition
    from app.services.gsc_sync_service import finalized_cutoff
    for record in await db.scalars(select(ReportDefinition).where(ReportDefinition.config["automatic"].as_boolean().is_(True))):
        definition=Definition.model_validate(record.config)
        period=windows(definition,finalized_cutoff())
        if finalized_cutoff()-period[1]<timedelta(days=2):
            continue
        created=await db.scalar(select(AnalysisJob.id).where(AnalysisJob.kind=="executive_report",
            AnalysisJob.parameters["definition"].as_string()==str(record.id),
            AnalysisJob.parameters["end"].as_string()==period[1].isoformat(),
            AnalysisJob.status.in_(("queued","running","completed"))).limit(1))
        if not created:
            await observe(db,None,"scheduled_report",str(record.id),"Expected scheduled report is unavailable",
                {"report":record.name,"period_end":str(period[1])},clock,policy)
    from app.workers.heartbeat import heartbeat_path,heartbeat_state
    for name in ("analysis","crawler","inspection","operations"):
        health=heartbeat_state(heartbeat_path(name))
        if health["status"]=="Stalled":
            await observe(db,None,"heartbeat",name,f"{name.title()} heartbeat is stale",{"worker":name},clock,policy)
        else:
            existing=await db.get(Notification,stable(["None","heartbeat",name]))
            if existing and existing.status=="Open" and health["status"]=="Running":
                existing.status,existing.updated_at="Resolved",clock
                db.add(NotificationEvent(notification_key=existing.key,status="Resolved",data={"reason":"Heartbeat recovered"}))
    for entry in await db.scalars(select(Notification).where(Notification.status=="Snoozed",Notification.until<=clock)):
        entry.status,entry.updated_at,entry.until="Open",clock,None
        db.add(NotificationEvent(notification_key=entry.key,status="Open",data={"reason":"Snooze elapsed"}))
    await db.commit()
    await maybe_deliver(db,clock)


def send_digest(payload):
    webhook=os.environ.get("SEO_ALERT_WEBHOOK_URL")
    if webhook:
        url=normalize(webhook,strip_tracking=False)
        parts=urlsplit(url)
        if parts.scheme!="https":
            raise ValueError("HTTPS webhook required.")
        addresses=public_addresses(parts.hostname,443)
        conn=PinnedHTTP(parts.hostname,443,addresses[0],10,True)
        try:
            conn.request("POST",urlunsplit(("","",parts.path,parts.query,"")),body=json.dumps(payload,ensure_ascii=False).encode(),
                         headers={"Content-Type":"application/json","User-Agent":"PromereSEO/1.0","Connection":"close"})
            response=conn.getresponse()
            if not 200<=response.status<300:
                raise RuntimeError("Webhook returned a non-success response.")
        finally:
            conn.close()
    host=os.environ.get("SEO_ALERT_SMTP_HOST")
    if host:
        sender=os.environ["SEO_ALERT_SMTP_FROM"]
        recipient=os.environ["SEO_ALERT_SMTP_TO"]
        message=EmailMessage()
        message["From"],message["To"],message["Subject"]=sender,recipient,"SEO notification digest"
        message.set_content("\n".join(item["title"] for item in payload["notifications"]))
        with smtplib.SMTP_SSL(host,int(os.environ.get("SEO_ALERT_SMTP_PORT","465")),timeout=10,context=ssl.create_default_context()) as smtp:
            if username:=os.environ.get("SEO_ALERT_SMTP_USER"):
                smtp.login(username,os.environ["SEO_ALERT_SMTP_PASSWORD"])
            smtp.send_message(message)


async def maybe_deliver(db,clock):
    setting=await db.get(OperationsSetting,"delivery")
    if not setting or not setting.value.get("enabled"):
        return
    if not any(os.environ.get(name) for name in ("SEO_ALERT_WEBHOOK_URL","SEO_ALERT_SMTP_HOST")):
        return
    policy=AlertPolicy.model_validate(setting.value)
    hour=clock.astimezone(settings.local_timezone).hour
    quiet=(policy.quiet_start<=hour<policy.quiet_end if policy.quiet_start<policy.quiet_end
           else hour>=policy.quiet_start or hour<policy.quiet_end)
    if quiet:
        return
    hours=24 if policy.digest=="daily" else 168
    last=setting.value.get("last_attempt")
    if last and clock-datetime.fromisoformat(last)<timedelta(hours=hours):
        return
    found=list(await db.scalars(select(Notification).where(Notification.status=="Open",
              Notification.updated_at>=clock-timedelta(hours=hours)).order_by(Notification.updated_at.desc()).limit(30)))
    if not found:
        return
    setting.value={**setting.value,"last_attempt":clock.isoformat()}
    await db.commit()
    await asyncio.to_thread(send_digest,{"type":"seo.digest","generated_at":clock.isoformat(),"notifications":[row.data for row in found]})
