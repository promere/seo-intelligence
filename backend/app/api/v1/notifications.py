"""In-app notification lifecycle and protected delivery configuration."""

import uuid
from datetime import timedelta
from typing import Literal

from fastapi import APIRouter,HTTPException
from pydantic import BaseModel,Field
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert

from app.api.v1.intelligence import Db,project_or_404
from app.models.operations import Notification,NotificationEvent,OperationsSetting,utcnow
from app.workers.notifications import AlertPolicy

router=APIRouter(prefix="/notifications",tags=["notifications"])


class Decision(BaseModel):
    status:Literal["Open","Acknowledged","Dismissed","Resolved","Snoozed"]
    days:int=Field(7,ge=1,le=90)
    notes:str=Field("",max_length=2000)


class Delivery(AlertPolicy):
    enabled:bool=False


@router.get("")
async def inbox(db:Db,project_id:uuid.UUID|None=None,status:str=""):
    query=select(Notification).order_by(Notification.updated_at.desc()).limit(150)
    if project_id:
        query=query.where(Notification.project_id==project_id)
    if status:
        query=query.where(Notification.status==status)
    return list(await db.scalars(query))


@router.get("/{key}/history")
async def history(key:str,db:Db):
    return list(await db.scalars(select(NotificationEvent).where(NotificationEvent.notification_key==key)
                                 .order_by(NotificationEvent.created_at.desc()).limit(100)))


@router.put("/{key}/decision")
async def decision(key:str,body:Decision,db:Db):
    row=await db.get(Notification,key)
    if not row:
        raise HTTPException(404,"Notification unavailable.")
    clock=utcnow()
    row.status,row.until,row.updated_at=body.status,clock+timedelta(days=body.days) if body.status=="Snoozed" else None,clock
    db.add(NotificationEvent(notification_key=key,status=body.status,data={"notes":body.notes}))
    await db.commit()
    return row


@router.get("/projects/{project_id}/settings")
async def policy(project_id:uuid.UUID,db:Db):
    project=await project_or_404(db,project_id)
    return AlertPolicy.model_validate(project.settings.get("alerts",{}))


@router.put("/projects/{project_id}/settings")
async def set_policy(project_id:uuid.UUID,body:AlertPolicy,db:Db):
    project=await project_or_404(db,project_id)
    project.settings={**project.settings,"alerts":body.model_dump()}
    await db.commit()
    return body


@router.get("/delivery")
async def delivery(db:Db):
    row=await db.get(OperationsSetting,"delivery")
    return Delivery.model_validate(row.value if row else {})


@router.put("/delivery")
async def set_delivery(body:Delivery,db:Db):
    value=body.model_dump()
    row=await db.get(OperationsSetting,"delivery")
    if row and row.value.get("last_attempt"):
        value["last_attempt"]=row.value["last_attempt"]
    stmt=insert(OperationsSetting).values(key="delivery",value=value)
    await db.execute(stmt.on_conflict_do_update(index_elements=["key"],set_={"value":value}))
    await db.commit()
    return body
