import uuid
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional, Set, Tuple
from sqlalchemy import case, delete, distinct, func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.gsc import (
    GSCCountryDaily,
    GSCDeviceDaily,
    GSCKeywordDaily,
    GSCKeywordPageDaily,
    GSCPageDaily,
    GSCPropertyDaily,
    SyncPartition,
)

DATASET_MODEL_MAP = {
    "property": GSCPropertyDaily,
    "keyword": GSCKeywordDaily,
    "page": GSCPageDaily,
    "keyword_page": GSCKeywordPageDaily,
    "country": GSCCountryDaily,
    "device": GSCDeviceDaily,
}


class GSCRepository:
    # -------------------------------------------------------------------------
    # Atomic Partition Replacement operations (§GSC SYNC SAFETY)
    # -------------------------------------------------------------------------
    @staticmethod
    async def mark_partition_in_progress(
        session: AsyncSession,
        project_id: uuid.UUID,
        dataset_type: str,
        search_type: str,
        target_date: date,
        sync_job_id: Optional[uuid.UUID] = None,
    ) -> SyncPartition:
        query = select(SyncPartition).where(
            SyncPartition.project_id == project_id,
            SyncPartition.dataset_type == dataset_type,
            SyncPartition.search_type == search_type,
            SyncPartition.date == target_date,
        )
        partition = (await session.execute(query)).scalar_one_or_none()
        if partition:
            partition.status = "in_progress"
            partition.sync_job_id = sync_job_id
            partition.error_message = None
        else:
            partition = SyncPartition(
                project_id=project_id,
                dataset_type=dataset_type,
                search_type=search_type,
                date=target_date,
                status="in_progress",
                sync_job_id=sync_job_id,
            )
            session.add(partition)
        await session.flush()
        return partition

    @staticmethod
    async def mark_partition_failed(
        session: AsyncSession,
        project_id: uuid.UUID,
        dataset_type: str,
        search_type: str,
        target_date: date,
        error_message: str,
    ) -> SyncPartition:
        query = select(SyncPartition).where(
            SyncPartition.project_id == project_id,
            SyncPartition.dataset_type == dataset_type,
            SyncPartition.search_type == search_type,
            SyncPartition.date == target_date,
        )
        partition = (await session.execute(query)).scalar_one_or_none()
        if partition:
            partition.status = "failed"
            partition.error_message = error_message
        else:
            partition = SyncPartition(
                project_id=project_id,
                dataset_type=dataset_type,
                search_type=search_type,
                date=target_date,
                status="failed",
                error_message=error_message,
            )
            session.add(partition)
        await session.flush()
        return partition

    @staticmethod
    async def delete_partition_rows(
        session: AsyncSession,
        project_id: uuid.UUID,
        dataset_type: str,
        search_type: str,
        target_date: date,
    ) -> int:
        model = DATASET_MODEL_MAP.get(dataset_type)
        if not model:
            raise ValueError(f"Unknown dataset type: {dataset_type}")

        stmt = delete(model).where(
            model.project_id == project_id,
            model.date == target_date,
            model.search_type == search_type,
        )
        result = await session.execute(stmt)
        return result.rowcount or 0

    @staticmethod
    async def insert_partition_rows(
        session: AsyncSession,
        project_id: uuid.UUID,
        dataset_type: str,
        search_type: str,
        target_date: date,
        rows: List[Dict[str, Any]],
    ) -> None:
        if not rows:
            return

        model = DATASET_MODEL_MAP.get(dataset_type)
        if not model:
            raise ValueError(f"Unknown dataset type: {dataset_type}")

        keys = {
            "property": (), "keyword": ("query",), "page": ("page",),
            "keyword_page": ("query", "page"), "country": ("country",), "device": ("device",),
        }[dataset_type]
        records = []
        for row in rows:
            record = {
                "project_id": project_id, "date": target_date, "search_type": search_type,
                "clicks": row.get("clicks", 0), "impressions": row.get("impressions", 0),
                "ctr": row.get("ctr"), "position": row.get("position"),
                **{key: row.get(key, "") for key in keys},
            }
            if dataset_type == "property":
                record["aggregation_type"] = row.get("aggregation_type", "byProperty")
            records.append(record)
        await session.execute(insert(model.__table__), records)


    @staticmethod
    async def mark_partition_complete(
        session: AsyncSession,
        project_id: uuid.UUID,
        dataset_type: str,
        search_type: str,
        target_date: date,
        row_count: int,
    ) -> SyncPartition:
        query = select(SyncPartition).where(
            SyncPartition.project_id == project_id,
            SyncPartition.dataset_type == dataset_type,
            SyncPartition.search_type == search_type,
            SyncPartition.date == target_date,
        )
        partition = (await session.execute(query)).scalar_one_or_none()
        now = datetime.now(timezone.utc)
        if partition:
            partition.status = "complete"
            partition.row_count = row_count
            partition.fetched_at = now
            partition.error_message = None
        else:
            partition = SyncPartition(
                project_id=project_id,
                dataset_type=dataset_type,
                search_type=search_type,
                date=target_date,
                status="complete",
                row_count=row_count,
                fetched_at=now,
                error_message=None,
            )
            session.add(partition)
        partition.aggregation_type = "byPage" if dataset_type in {"page", "keyword_page"} else "byProperty"
        if row_count >= 50_000:
            partition.completeness = "exposure_limit"
        elif dataset_type in {"keyword", "keyword_page", "page"}:
            partition.completeness = "disclosed_rows"
        else:
            partition.completeness = "complete"
        await session.flush()
        return partition

    @staticmethod
    async def get_completed_partition_dates(
        session: AsyncSession,
        project_id: uuid.UUID,
        dataset_type: str,
        search_type: str,
        start_date: date,
        end_date: date,
        sync_job_id: Optional[uuid.UUID] = None,
    ) -> Set[date]:
        query = select(SyncPartition.date).where(
            SyncPartition.project_id == project_id,
            SyncPartition.dataset_type == dataset_type,
            SyncPartition.search_type == search_type,
            SyncPartition.status == "complete",
            SyncPartition.aggregation_type.is_not(None),
            SyncPartition.date >= start_date,
            SyncPartition.date <= end_date,
        )
        if sync_job_id is not None:
            query = query.where(SyncPartition.sync_job_id == sync_job_id)
        result = await session.execute(query)
        return set(result.scalars().all())

    # -------------------------------------------------------------------------
    # Keyword queries
    # -------------------------------------------------------------------------
    @staticmethod
    async def query_keywords(
        session: AsyncSession,
        project_id: uuid.UUID,
        start_date: date,
        end_date: date,
        q: Optional[str] = None,
        min_position: Optional[float] = None,
        max_position: Optional[float] = None,
        min_clicks: Optional[int] = None,
        min_impressions: Optional[int] = None,
        sort_by: str = "impressions",
        sort_dir: str = "desc",
        page: int = 1,
        page_size: int = 50,
    ) -> Tuple[List[Dict[str, Any]], int]:
        """Aggregate keyword metrics over period with filters, sorting and pagination."""
        # Subquery for distinct pages per keyword from gsc_keyword_page_daily
        kp_subquery = (
            select(
                GSCKeywordPageDaily.query,
                func.count(distinct(GSCKeywordPageDaily.page)).label("distinct_pages"),
            )
            .where(
                GSCKeywordPageDaily.project_id == project_id,
                GSCKeywordPageDaily.search_type == 'web',
                GSCKeywordPageDaily.date >= start_date,
                GSCKeywordPageDaily.date <= end_date,
            )
            .group_by(GSCKeywordPageDaily.query)
            .subquery()
        )

        # Base aggregation from gsc_keyword_daily
        kw_agg = (
            select(
                GSCKeywordDaily.query,
                func.sum(GSCKeywordDaily.clicks).label("clicks"),
                func.sum(GSCKeywordDaily.impressions).label("impressions"),
                case(
                    (
                        func.sum(GSCKeywordDaily.impressions) > 0,
                        func.sum(GSCKeywordDaily.clicks)
                        / func.sum(GSCKeywordDaily.impressions),
                    ),
                    else_=None,
                ).label("ctr"),
                case(
                    (
                        func.sum(
                            case(
                                (
                                    GSCKeywordDaily.position.is_not(None),
                                    GSCKeywordDaily.impressions,
                                ),
                                else_=0,
                            )
                        ) > 0,
                        func.sum(
                            case(
                                (
                                    GSCKeywordDaily.position.is_not(None),
                                    GSCKeywordDaily.position * GSCKeywordDaily.impressions,
                                ),
                                else_=0.0,
                            )
                        )
                        / func.sum(
                            case(
                                (
                                    GSCKeywordDaily.position.is_not(None),
                                    GSCKeywordDaily.impressions,
                                ),
                                else_=0,
                            )
                        ),
                    ),
                    else_=None,
                ).label("position"),
                func.min(GSCKeywordDaily.date).label("first_seen_date"),
                func.max(GSCKeywordDaily.date).label("last_seen_date"),
            )
            .where(
                GSCKeywordDaily.project_id == project_id,
                GSCKeywordDaily.search_type == 'web',
                GSCKeywordDaily.date >= start_date,
                GSCKeywordDaily.date <= end_date,
            )
        )

        if q:
            kw_agg = kw_agg.where(GSCKeywordDaily.query.ilike(f"%{q}%"))

        kw_agg = kw_agg.group_by(GSCKeywordDaily.query).subquery()

        # Join with kp_subquery for page count
        main_query = (
            select(
                kw_agg.c.query,
                kw_agg.c.clicks,
                kw_agg.c.impressions,
                kw_agg.c.ctr,
                kw_agg.c.position,
                kp_subquery.c.distinct_pages.label("pages"),
                kw_agg.c.first_seen_date,
                kw_agg.c.last_seen_date,
            )
            .outerjoin(kp_subquery, kw_agg.c.query == kp_subquery.c.query)
        )

        # Filters on aggregated values
        if min_clicks is not None:
            main_query = main_query.where(kw_agg.c.clicks >= min_clicks)
        if min_impressions is not None:
            main_query = main_query.where(kw_agg.c.impressions >= min_impressions)
        if min_position is not None:
            main_query = main_query.where(kw_agg.c.position >= min_position)
        if max_position is not None:
            main_query = main_query.where(kw_agg.c.position <= max_position)

        # Count total
        count_query = select(func.count()).select_from(main_query.subquery())
        total = (await session.execute(count_query)).scalar() or 0

        # Sorting
        sort_col_map = {
            "query": kw_agg.c.query,
            "clicks": kw_agg.c.clicks,
            "impressions": kw_agg.c.impressions,
            "ctr": kw_agg.c.ctr,
            "position": kw_agg.c.position,
        }
        order_target = sort_col_map.get(sort_by, kw_agg.c.impressions)
        if sort_dir.lower() == "asc":
            main_query = main_query.order_by(order_target.asc().nulls_last())
        else:
            main_query = main_query.order_by(order_target.desc().nulls_last())

        main_query = main_query.order_by(kw_agg.c.query.asc())

        if page_size > 0:
            offset = (page - 1) * page_size
            main_query = main_query.offset(offset).limit(page_size)

        result = await session.execute(main_query)
        rows = []
        for r in result.all():
            rows.append({
                "query": r.query,
                "clicks": int(r.clicks) if r.clicks is not None else 0,
                "impressions": int(r.impressions) if r.impressions is not None else 0,
                "ctr": float(r.ctr) if r.ctr is not None else None,
                "position": float(r.position) if r.position is not None else None,
                "pages": int(r.pages) if r.pages is not None else None,
                "first_seen_date": str(r.first_seen_date) if r.first_seen_date else None,
                "last_seen_date": str(r.last_seen_date) if r.last_seen_date else None,
            })

        return rows, total

    # -------------------------------------------------------------------------
    # Page queries
    # -------------------------------------------------------------------------
    @staticmethod
    async def query_pages(
        session: AsyncSession,
        project_id: uuid.UUID,
        start_date: date,
        end_date: date,
        q: Optional[str] = None,
        sort_by: str = "clicks",
        sort_dir: str = "desc",
        page: int = 1,
        page_size: int = 50,
    ) -> Tuple[List[Dict[str, Any]], int]:
        """Aggregate page metrics over period with filters, sorting and pagination."""
        # Keyword count per page from gsc_keyword_page_daily
        kp_subquery = (
            select(
                GSCKeywordPageDaily.page,
                func.count(distinct(GSCKeywordPageDaily.query)).label("keyword_count"),
            )
            .where(
                GSCKeywordPageDaily.project_id == project_id,
                GSCKeywordPageDaily.search_type == 'web',
                GSCKeywordPageDaily.date >= start_date,
                GSCKeywordPageDaily.date <= end_date,
            )
            .group_by(GSCKeywordPageDaily.page)
            .subquery()
        )

        page_agg = (
            select(
                GSCPageDaily.page,
                func.sum(GSCPageDaily.clicks).label("clicks"),
                func.sum(GSCPageDaily.impressions).label("impressions"),
                case(
                    (
                        func.sum(GSCPageDaily.impressions) > 0,
                        func.sum(GSCPageDaily.clicks)
                        / func.sum(GSCPageDaily.impressions),
                    ),
                    else_=None,
                ).label("ctr"),
                case(
                    (
                        func.sum(
                            case(
                                (
                                    GSCPageDaily.position.is_not(None),
                                    GSCPageDaily.impressions,
                                ),
                                else_=0,
                            )
                        ) > 0,
                        func.sum(
                            case(
                                (
                                    GSCPageDaily.position.is_not(None),
                                    GSCPageDaily.position * GSCPageDaily.impressions,
                                ),
                                else_=0.0,
                            )
                        )
                        / func.sum(
                            case(
                                (
                                    GSCPageDaily.position.is_not(None),
                                    GSCPageDaily.impressions,
                                ),
                                else_=0,
                            )
                        ),
                    ),
                    else_=None,
                ).label("position"),
            )
            .where(
                GSCPageDaily.project_id == project_id,
                GSCPageDaily.search_type == 'web',
                GSCPageDaily.date >= start_date,
                GSCPageDaily.date <= end_date,
            )
        )

        if q:
            page_agg = page_agg.where(GSCPageDaily.page.ilike(f"%{q}%"))

        page_agg = page_agg.group_by(GSCPageDaily.page).subquery()

        main_query = (
            select(
                page_agg.c.page,
                page_agg.c.clicks,
                page_agg.c.impressions,
                page_agg.c.ctr,
                page_agg.c.position,
                func.coalesce(kp_subquery.c.keyword_count, 0).label("keyword_count"),
            )
            .outerjoin(kp_subquery, page_agg.c.page == kp_subquery.c.page)
        )

        count_query = select(func.count()).select_from(main_query.subquery())
        total = (await session.execute(count_query)).scalar() or 0

        sort_col_map = {
            "page": page_agg.c.page,
            "clicks": page_agg.c.clicks,
            "impressions": page_agg.c.impressions,
            "ctr": page_agg.c.ctr,
            "position": page_agg.c.position,
        }
        order_target = sort_col_map.get(sort_by, page_agg.c.clicks)
        if sort_dir.lower() == "asc":
            main_query = main_query.order_by(order_target.asc().nulls_last())
        else:
            main_query = main_query.order_by(order_target.desc().nulls_last())

        main_query = main_query.order_by(page_agg.c.page.asc())

        if page_size > 0:
            offset = (page - 1) * page_size
            main_query = main_query.offset(offset).limit(page_size)

        result = await session.execute(main_query)
        rows = []
        for r in result.all():
            rows.append({
                "page": r.page,
                "clicks": int(r.clicks) if r.clicks is not None else 0,
                "impressions": int(r.impressions) if r.impressions is not None else 0,
                "ctr": float(r.ctr) if r.ctr is not None else None,
                "position": float(r.position) if r.position is not None else None,
                "keyword_count": int(r.keyword_count),
            })

        return rows, total
