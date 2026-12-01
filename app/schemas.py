from datetime import datetime

from pydantic import BaseModel, ConfigDict, HttpUrl


class SiteCreate(BaseModel):
    url: HttpUrl
    name: str | None = None


class SiteRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    url: str
    name: str | None
    is_active: bool
    created_at: datetime


class CheckRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    checked_at: datetime
    is_up: bool
    status_code: int | None
    response_time_ms: float | None
    error: str | None


class StatsRead( BaseModel ):
    """Aggregated availability of one site over a time window."""

    # AM 28/Nov/26 - from_attributes lets FastAPI build this straight from the
    # SiteStats dataclass that crud returns, with no field-by-field copying
    model_config = ConfigDict( from_attributes = True )

    # AM 28/Nov/26 - both averages are None, NOT 0, when there is nothing to
    # average: with an empty window "0% uptime" would be a lie about a site we
    # simply have not checked yet. checks_total = 0 tells the caller why.
    uptime_percent:       float | None
    avg_response_time_ms: float | None
    checks_total:         int
    checks_failed:        int
    period_hours:         int
