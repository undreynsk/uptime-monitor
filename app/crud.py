from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import and_, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.models import CheckResult, Site, utcnow


# AM 28/Nov/26 - plain result type for the stats query, same idea as the checker's
# CheckOutcome: crud hands back ordinary values and knows nothing about Pydantic.
# StatsRead (schemas.py) is built from this object by FastAPI, not the other way round.
@dataclass
class SiteStats:
    uptime_percent:       float | None   # AM 28/Nov/26 - None when the window is empty
    avg_response_time_ms: float | None   # AM 28/Nov/26 - None when nothing answered
    checks_total:         int
    checks_failed:        int
    period_hours:         int


async def create_site(session: AsyncSession, url: str, name: str | None) -> Site:
    site = Site(url=url, name=name)
    session.add(site)
    await session.commit()
    await session.refresh(site)
    return site


async def get_site(session: AsyncSession, site_id: int) -> Site | None:
    return await session.get(Site, site_id)


async def get_site_by_url(session: AsyncSession, url: str) -> Site | None:
    return await session.scalar(select(Site).where(Site.url == url))


# AM 01/Dec/26 - every site paired with its newest check (None if it has none yet),
# in ONE query instead of one extra query per site.
async def list_sites_with_last_check(
    session: AsyncSession,
) -> list[ tuple[ Site, CheckResult | None ] ]:
    # AM 01/Dec/26 - ROW_NUMBER numbers each site's checks from the newest one, with
    # the same ordering and tie-breaker as get_checks_for_site, so "last check" here
    # is always the first row of /checks. SQLite supports window functions since 3.25.
    ranked = select(
        CheckResult,
        func.row_number().over(
            partition_by = CheckResult.site_id,
            order_by     = ( CheckResult.checked_at.desc(), CheckResult.id.desc() ),
        ).label( "rn" ),
    ).subquery()
    last_check = aliased( CheckResult, ranked )

    # AM 01/Dec/26 - LEFT OUTER JOIN keeps sites that have no checks at all;
    # rn = 1 sits in the ON clause, not in WHERE, or those sites would drop out
    result = await session.execute(
        select( Site, last_check )
        .outerjoin( last_check, and_( last_check.site_id == Site.id, ranked.c.rn == 1 ) )
        .order_by( Site.id )
    )
    return [ ( site, check ) for site, check in result ]


async def delete_site(session: AsyncSession, site: Site) -> None:
    await session.delete(site)
    await session.commit()


async def list_active_sites(session: AsyncSession) -> list[Site]:
    # AM 22/Jul/26 - the scheduler polls only active sites. A disabled site
    # (is_active = False) keeps its history but is skipped on each round.
    # .is_(True) is the SQLAlchemy idiom for "== True" (plain == triggers linters).
    result = await session.scalars(select(Site).where(Site.is_active.is_(True)))
    return list(result)


async def save_check_result(
    session: AsyncSession,
    *,  # AM 22/Jul/26 - everything after * is keyword-only: callers must name the
    #                    args, so several same-typed values can't be mixed up by order
    site_id: int,
    is_up: bool,
    status_code: int | None,
    response_time_ms: float | None,
    error: str | None,
) -> None:
    # AM 22/Jul/26 - crud owns building the DB object. It takes plain values, NOT the
    # checker's CheckOutcome, so the DB layer stays independent of the network layer
    # (same boundary idea as converting HttpUrl -> str before it reaches crud).
    result = CheckResult(
        site_id=site_id,
        is_up=is_up,
        status_code=status_code,
        response_time_ms=response_time_ms,
        error=error,
    )
    session.add(result)
    await session.commit()


async def get_checks_for_site(
    session: AsyncSession, site_id: int, limit: int
) -> list[ CheckResult ]:
    # AM 28/Nov/26 - newest first: the usual question is "what happened lately".
    # id descending is the tie-breaker, because one round writes several results
    # within the same millisecond and checked_at alone leaves their order undefined.
    result = await session.scalars(
        select( CheckResult )
        .where( CheckResult.site_id == site_id )
        .order_by( CheckResult.checked_at.desc(), CheckResult.id.desc() )
        .limit( limit )
    )
    return list( result )


async def get_stats_for_site(
    session: AsyncSession, site_id: int, hours: int
) -> SiteStats:
    # AM 28/Nov/26 - utcnow() comes from models.py, the same clock the rows are
    # written with, so the window boundary can never drift from stored timestamps
    since = utcnow() - timedelta( hours = hours )

    # AM 28/Nov/26 - one query, three aggregates, computed by the database rather
    # than by loading every row into Python. AVG skips NULL response_time_ms on its
    # own, so failed checks do not drag the average down to zero.
    row = await session.execute(
        select(
            func.count( CheckResult.id ),
            func.sum( case( ( CheckResult.is_up.is_( False ), 1 ), else_ = 0 ) ),
            func.avg( CheckResult.response_time_ms ),
        ).where(
            CheckResult.site_id == site_id,
            CheckResult.checked_at >= since,
        )
    )
    total, failed, avg_ms = row.one()

    # AM 28/Nov/26 - COUNT always returns a number, but SUM over zero rows returns
    # NULL, so failed needs a floor of 0 while total does not.
    total  = total or 0
    failed = failed or 0

    # AM 28/Nov/26 - the division-by-zero guard: an empty window reports None,
    # not 0%, because "no data" and "down the whole time" are different answers.
    uptime = round( ( total - failed ) / total * 100, 1 ) if total else None

    return SiteStats(
        uptime_percent       = uptime,
        avg_response_time_ms = round( avg_ms, 1 ) if avg_ms is not None else None,
        checks_total         = total,
        checks_failed        = failed,
        period_hours         = hours,
    )
