"""Lossless compaction of extracted crawl text. Snapshot references remain valid."""

from collections import Counter
from datetime import timedelta
from hashlib import sha256
import zlib

from sqlalchemy import func,select
from sqlalchemy.dialects.sqlite import insert

from app.models.audit import CrawlURL
from app.models.operations import CrawlText


async def hydrate(db,evidence):
    html=evidence.get("html") or {}
    reference=html.get("text_ref")
    if reference and "text" not in html:
        row=await db.get(CrawlText,reference)
        if row:
            return {**evidence,"html":{**html,"text":zlib.decompress(row.payload).decode("utf-8")}}
    return evidence


async def plan(db,policy,clock):
    if not policy.unchanged_days and not policy.extracted_days:
        return []
    days=min(value for value in (policy.unchanged_days,policy.extracted_days) if value)
    rows=list(await db.scalars(select(CrawlURL).where(CrawlURL.fetched_at<clock-timedelta(days=days),
         func.json_extract(CrawlURL.evidence,"$.html.text").is_not(None)).order_by(CrawlURL.fetched_at).limit(350)))
    fingerprints=Counter()
    prepared=[]
    for row in rows:
        text=row.evidence["html"]["text"]
        if not text or len(text)<150:
            continue
        decoded=text.encode()
        key=sha256(decoded).hexdigest()
        fingerprints[key]+=1
        prepared.append((row,key,decoded))
    output=[]
    used=set()
    for row,key,raw in prepared:
        age=(clock-row.fetched_at.replace(tzinfo=clock.tzinfo)).days
        if not (policy.extracted_days and age>=policy.extracted_days or
                policy.unchanged_days and age>=policy.unchanged_days and fingerprints[key]>1):
            continue
        payload=zlib.compress(raw,6)
        saved=len(raw)-(len(payload) if key not in used else 0)-85
        if saved>0:
            used.add(key)
            output.append((row,key,payload,saved))
    return output


async def compact(db,planned):
    for offset in range(0,len(planned),40):
        for row,key,payload,_ in planned[offset:offset+40]:
            await db.execute(insert(CrawlText).values(key=key,payload=payload).on_conflict_do_nothing())
            html=dict(row.evidence["html"])
            html.pop("text")
            html["text_ref"]=key
            row.evidence={**row.evidence,"html":html}
        await db.commit()
