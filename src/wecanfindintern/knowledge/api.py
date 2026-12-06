"""REST endpoints for the Knowledge Wiki bounded context."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from wecanfindintern.knowledge.models import (
    ClaimDecisionRequest,
    KnowledgeClaim,
    KnowledgePage,
    KnowledgePageVersion,
    KnowledgeSkill,
    PageUpdateRequest,
)
from wecanfindintern.knowledge.public import KnowledgeFacade

knowledge_router = APIRouter(prefix="/api/v1/knowledge", tags=["Knowledge Wiki"])


def _facade(request: Request) -> KnowledgeFacade:
    existing = getattr(request.app.state, "knowledge", None)
    if existing is not None:
        return existing
    return KnowledgeFacade(request.app.state.database.user)


@knowledge_router.get("/pages", response_model=list[KnowledgePage])
async def list_knowledge_pages(request: Request) -> list[KnowledgePage]:
    return await _facade(request).list_pages()


@knowledge_router.get("/pages/{slug:path}/versions", response_model=list[KnowledgePageVersion])
async def list_knowledge_page_versions(slug: str, request: Request) -> list[KnowledgePageVersion]:
    return await _facade(request).list_page_versions(slug)


@knowledge_router.get("/pages/{slug:path}", response_model=KnowledgePage)
async def get_knowledge_page(slug: str, request: Request) -> KnowledgePage:
    page = await _facade(request).get_page(slug)
    if page is None:
        raise HTTPException(status_code=404, detail="Wiki page not found")
    return page


@knowledge_router.put("/pages/{slug:path}", response_model=KnowledgePage)
async def update_knowledge_page(
    slug: str, payload: PageUpdateRequest, request: Request
) -> KnowledgePage:
    return await _facade(request).edit_page(
        slug,
        body_md=payload.body_md,
        title=payload.title,
        change_note=payload.change_note,
    )


@knowledge_router.get("/claims", response_model=list[KnowledgeClaim])
async def list_knowledge_claims(
    request: Request, status: str | None = None, kind: str | None = None
) -> list[KnowledgeClaim]:
    return await _facade(request).list_claims(status=status, kind=kind)


@knowledge_router.post("/claims/{claim_id}/decision", response_model=KnowledgeClaim)
async def decide_knowledge_claim(
    claim_id: str, payload: ClaimDecisionRequest, request: Request
) -> KnowledgeClaim:
    updated = await _facade(request).decide_claim(
        claim_id,
        decision=payload.decision,
        statement=payload.statement,
        attributes=payload.attributes,
    )
    if updated is None:
        raise HTTPException(status_code=404, detail="Claim not found")
    return updated


@knowledge_router.get("/skills", response_model=list[KnowledgeSkill])
async def list_knowledge_skills(request: Request) -> list[KnowledgeSkill]:
    return await _facade(request).get_skill_graph()
