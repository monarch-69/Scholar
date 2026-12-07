"""The public list of papers, for the home page. No sign-in needed: anyone
can browse what's in the library, but asking needs an account."""
from fastapi import APIRouter, Request

from security import client_key, limiter

router = APIRouter(tags=["library"])


@router.get("/library")
async def public_library(request: Request) -> list[dict]:
    limiter.check("library_ip", client_key(request))
    catalog = await request.app.state.catalog.get(request.app.state.meta_db)
    return [
        {"paper_id": p.paper_id, "paper_title": p.title, "paper_authors": p.authors, "paper_summary": p.summary}
        for p in catalog
    ]
