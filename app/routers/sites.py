from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app import crud
from app.database import get_session
from app.schemas import CheckRead, SiteCreate, SiteRead, SiteStatusRead, StatsRead

router = APIRouter(prefix="/sites", tags=["sites"])


@router.post("", response_model=SiteRead, status_code=status.HTTP_201_CREATED)
async def create_site(
    data: SiteCreate, session: AsyncSession = Depends(get_session)
) -> SiteRead:
    url = str(data.url)
    if await crud.get_site_by_url(session, url) is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="Site with this URL already exists"
        )
    site = await crud.create_site(session, url=url, name=data.name)
    return site


@router.get( "", response_model = list[ SiteStatusRead ] )
async def list_sites( session: AsyncSession = Depends( get_session ) ) -> list[ SiteStatusRead ]:
    """All sites, each with its most recent check."""
    items = []
    for site, check in await crud.list_sites_with_last_check( session ):
        # AM 01/Dec/26 - the site fields come from the ORM object; last_check is not
        # an attribute of Site, so it stays at its default None and is filled in here
        item = SiteStatusRead.model_validate( site )
        if check is not None:
            item.last_check = CheckRead.model_validate( check )
        items.append( item )
    return items


@router.get("/{site_id}", response_model=SiteRead)
async def get_site(
    site_id: int, session: AsyncSession = Depends(get_session)
) -> SiteRead:
    site = await crud.get_site(session, site_id)
    if site is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Site not found")
    return site


@router.delete("/{site_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_site(
    site_id: int, session: AsyncSession = Depends(get_session)
) -> None:
    site = await crud.get_site(session, site_id)
    if site is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Site not found")
    await crud.delete_site(session, site)


@router.get( "/{site_id}/checks", response_model = list[ CheckRead ] )
async def list_site_checks(
    site_id: int,
    # AM 28/Nov/26 - ge/le make FastAPI reject nonsense before any SQL runs, and
    # the upper bound keeps one request from pulling the whole history into memory
    limit: int = Query( 50, ge = 1, le = 500, description = "How many recent checks to return" ),
    session: AsyncSession = Depends( get_session ),
) -> list[ CheckRead ]:
    """Recent check history of one site, newest first."""
    # AM 28/Nov/26 - an unknown site is 404, not an empty list: a site with no
    # checks yet and a site that does not exist are different answers
    site = await crud.get_site( session, site_id )
    if site is None:
        raise HTTPException( status.HTTP_404_NOT_FOUND, detail = "Site not found" )
    return await crud.get_checks_for_site( session, site_id = site_id, limit = limit )


@router.get( "/{site_id}/stats", response_model = StatsRead )
async def get_site_stats(
    site_id: int,
    # AM 28/Nov/26 - 720 hours is 30 days, well past the point where a SQLite
    # pet-project database holds anything useful
    hours: int = Query( 24, ge = 1, le = 720, description = "Length of the window, in hours" ),
    session: AsyncSession = Depends( get_session ),
) -> StatsRead:
    """Uptime and average response time of one site over the last N hours."""
    site = await crud.get_site( session, site_id )
    if site is None:
        raise HTTPException( status.HTTP_404_NOT_FOUND, detail = "Site not found" )
    # AM 28/Nov/26 - returns the SiteStats dataclass; StatsRead picks the fields up
    # through from_attributes, so there is nothing to copy by hand here
    return await crud.get_stats_for_site( session, site_id = site_id, hours = hours )
