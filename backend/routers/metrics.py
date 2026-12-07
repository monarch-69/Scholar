"""Page-view counting (public) and the metrics summary (admins only)."""
import logging
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, StringConstraints

from metrics import Metrics, is_bot, opted_out, referrer_host
from security import User, active_users, admin_user, client_ip, limiter

router = APIRouter(tags=["metrics"])
logger = logging.getLogger("scholar.metrics")


class VisitBody(BaseModel):
    view: Literal["home", "ask", "signin", "papers", "metrics"]
    referrer: Annotated[str, StringConstraints(max_length=500)] | None = None


@router.post("/metrics/visit", status_code=204)
async def record_visit(body: VisitBody, request: Request) -> Response:
    limiter.check("visit_ip", client_ip(request))
    if not opted_out(request) and not is_bot(request):
        metrics: Metrics = request.app.state.metrics
        metrics.record(
            "page_view",
            visitor=await metrics.visitor_id(request),
            path=body.view,
            detail=referrer_host(body.referrer, request.headers.get("host")),
        )
    return Response(status_code=204)


@router.get("/admin/metrics")
async def metrics_summary(
    request: Request,
    _admin: Annotated[User, Depends(admin_user)],
    days: Annotated[int, Query(ge=1, le=365)] = 30,
) -> dict:
    metrics: Metrics = request.app.state.metrics
    logger.info("Metrics viewed by %s (%d days)", _admin.username, days)
    summary = await metrics.summary(days)
    summary["active_now"] = active_users.count()
    summary["capacity"] = active_users.limit
    return summary
