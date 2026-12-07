"""Public facade for the Knowledge Wiki bounded context (§3.6)."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from typing import Any

from wecanfindintern.db.sqlite import SqliteStore
from wecanfindintern.knowledge.domain.profile_skills import merge_profile_skills
from wecanfindintern.knowledge.domain.reconcile import (
    materialize_skills,
    normalize_subject_key,
    reconcile_claims,
)
from wecanfindintern.knowledge.models import (
    ClaimDraft,
    ClaimSourceType,
    ExtractedClaimsBatch,
    KnowledgeClaim,
    KnowledgePage,
    KnowledgePageVersion,
    KnowledgeSkill,
    WikiSearchHit,
)
from wecanfindintern.knowledge.prompts import (
    extract_claims_system_prompt,
    extract_claims_user_prompt,
    known_claims_for_prompt,
)
from wecanfindintern.knowledge.repository import KnowledgeRepository
from wecanfindintern.llm.config import LlmConfig
from wecanfindintern.llm.embeddings import EmbeddingConfig, EmbeddingGateway
from wecanfindintern.llm.gateway import complete_json, json_response_format

logger = logging.getLogger(__name__)


def _chunk_markdown(body_md: str, max_chars: int = 800) -> list[str]:
    paragraphs = [p.strip() for p in body_md.split("\n\n") if p.strip()]
    chunks: list[str] = []
    current = ""
    for para in paragraphs:
        if current and len(current) + len(para) + 2 > max_chars:
            chunks.append(current)
            current = para
        else:
            current = f"{current}\n\n{para}" if current else para
    if current:
        chunks.append(current)
    return chunks or ([body_md[:max_chars]] if body_md.strip() else [])


class KnowledgeFacade:
    def __init__(self, store: SqliteStore) -> None:
        self.repo = KnowledgeRepository(store)

    async def get_skill_graph(self) -> list[KnowledgeSkill]:
        return await self.repo.list_skills()

    async def effective_skills(self, profile: Any) -> list[KnowledgeSkill]:
        """Wiki skill graph plus Profile skills the Wiki does not cover yet."""

        return merge_profile_skills(await self.repo.list_skills(), profile)

    async def candidate_summary(self, max_tokens: int = 600) -> str:
        """Compact overview + top 20 skills + goals for routing and recommendations."""

        pages = {p.slug: p for p in await self.repo.list_pages()}
        skills = await self.repo.list_skills()
        claims = await self.repo.list_claims(status="active")

        parts: list[str] = []
        if "overview" in pages and pages["overview"].body_md.strip():
            parts.append(pages["overview"].body_md.strip()[:1200])
        else:
            identity = [c.statement for c in claims if c.kind in {"identity", "education"}][:3]
            if identity:
                parts.append("Background: " + " ".join(identity))

        if skills:
            top = ", ".join(f"{s.display} (L{s.level})" for s in skills[:20])
            parts.append(f"Skills: {top}")

        if "goals" in pages and pages["goals"].body_md.strip():
            parts.append(pages["goals"].body_md.strip()[:600])
        else:
            goals = [c.statement for c in claims if c.kind == "goal"][:3]
            if goals:
                parts.append("Goals: " + " ".join(goals))

        text = "\n\n".join(parts).strip()
        char_budget = max(200, max_tokens * 4)
        return text[:char_budget]

    async def candidate_query_vector(self, config: EmbeddingConfig | None) -> list[float] | None:
        if config is None:
            return None
        summary = await self.candidate_summary(max_tokens=600)
        if not summary:
            return None
        version = await self.repo.wiki_version()
        emb_ver = f"{config.provider}:{config.model}:{config.dimensions}"
        cached = await self.repo.get_meta("candidate_query_vector")
        if (
            isinstance(cached, dict)
            and cached.get("wiki_version") == version
            and cached.get("embedding_version") == emb_ver
            and isinstance(cached.get("vector"), list)
        ):
            return [float(x) for x in cached["vector"]]
        try:
            gateway = EmbeddingGateway(config)
            vectors = await asyncio.to_thread(gateway.embed_texts, [summary])
            if not vectors or not vectors[0]:
                return None
            vec = [float(x) for x in vectors[0]]
            await self.repo.set_meta(
                "candidate_query_vector",
                {"wiki_version": version, "embedding_version": emb_ver, "vector": vec},
            )
            return vec
        except Exception:
            logger.debug("Could not embed candidate summary", exc_info=True)
            return None

    async def search_wiki(
        self,
        query: str,
        *,
        k: int = 5,
        embedding_config: EmbeddingConfig | None = None,
    ) -> list[WikiSearchHit]:
        query_vec: list[float] | None = None
        if embedding_config is not None:
            try:
                gateway = EmbeddingGateway(embedding_config)
                vecs = await asyncio.to_thread(gateway.embed_texts, [query])
                if vecs and vecs[0]:
                    query_vec = [float(x) for x in vecs[0]]
            except Exception:
                query_vec = None
        return await self.repo.search_chunks(query, query_vector=query_vec, k=k)

    async def add_claims(
        self,
        drafts: list[ClaimDraft],
        *,
        source_type: ClaimSourceType,
        source_ref: str | None = None,
        force_pending: bool = False,
    ) -> list[KnowledgeClaim]:
        existing = await self.repo.list_claims(status="active")
        reconciled = reconcile_claims(
            existing,
            drafts,
            source_type=source_type,
            source_ref=source_ref,
            force_pending=force_pending,
        )
        await self.repo.save_claims(reconciled.new_claims, reconciled.superseded)
        if not force_pending and source_type != "inference":
            await self.rematerialize_skills()
            await self.repo.bump_wiki_version()
        return reconciled.new_claims

    async def rematerialize_skills(self) -> list[KnowledgeSkill]:
        active = await self.repo.list_claims(status="active")
        skills = materialize_skills(active)
        await self.repo.replace_skills(skills)
        return skills

    async def index_page_chunks(
        self, page: KnowledgePage, embedding_config: EmbeddingConfig | None = None
    ) -> None:
        texts = _chunk_markdown(page.body_md)
        vectors: list[list[float] | None] = [None] * len(texts)
        emb_ver = ""
        if embedding_config is not None and texts:
            try:
                gateway = EmbeddingGateway(embedding_config)
                embedded = await asyncio.to_thread(gateway.embed_texts, texts)
                if len(embedded) == len(texts):
                    vectors = [[float(x) for x in v] for v in embedded]
                    emb_ver = (
                        f"{embedding_config.provider}:{embedding_config.model}:"
                        f"{embedding_config.dimensions}"
                    )
            except Exception:
                logger.debug("Chunk embedding skipped for page %s", page.slug, exc_info=True)
        await self.repo.replace_chunks(
            page.id,
            [(i, t, vectors[i]) for i, t in enumerate(texts)],
            embedding_version=emb_ver,
        )

    async def commit_pages(
        self,
        pages: list[dict[str, Any]],
        *,
        change_note: str = "Wiki build",
        embedding_config: EmbeddingConfig | None = None,
    ) -> list[KnowledgePage]:
        saved: list[KnowledgePage] = []
        for item in pages:
            page = await self.repo.save_page(
                slug=item["slug"],
                kind=item.get("kind") or item["slug"].split("/")[0],
                title=item["title"],
                body_md=item["body_md"],
                claim_ids=list(item.get("claim_ids") or []),
                change_note=change_note,
            )
            await self.index_page_chunks(page, embedding_config=embedding_config)
            saved.append(page)
        await self.rematerialize_skills()
        await self.repo.bump_wiki_version()
        return saved

    async def list_pages(self) -> list[KnowledgePage]:
        return await self.repo.list_pages()

    async def get_page(self, slug: str) -> KnowledgePage | None:
        return await self.repo.get_page(slug)

    async def edit_page(
        self,
        slug: str,
        *,
        body_md: str,
        title: str | None = None,
        change_note: str = "Manual edit",
    ) -> KnowledgePage:
        existing = await self.repo.get_page(slug)
        resolved_title = title or (existing.title if existing else slug.replace("-", " ").title())
        kind = existing.kind if existing else slug.split("/")[0]
        # Record a user_edit claim capturing the manual edit
        await self.add_claims(
            [
                ClaimDraft(
                    kind="identity" if slug == "overview" else "work_style",
                    subject_key=f"page:{slug}",
                    statement=f"User edited wiki page '{resolved_title}': {change_note}",
                    evidence=body_md[:500],
                    confidence=1.0,
                )
            ],
            source_type="user_edit",
            source_ref=slug,
        )
        page = await self.repo.save_page(
            slug=slug,
            kind=kind,
            title=resolved_title,
            body_md=body_md,
            claim_ids=existing.claim_ids if existing else [],
            change_note=change_note,
        )
        await self.index_page_chunks(page)
        await self.repo.bump_wiki_version()
        return page

    async def list_page_versions(self, slug: str) -> list[KnowledgePageVersion]:
        return await self.repo.list_page_versions(slug)

    async def list_claims(
        self, *, status: str | None = None, kind: str | None = None
    ) -> list[KnowledgeClaim]:
        return await self.repo.list_claims(status=status, kind=kind)

    async def decide_claim(
        self,
        claim_id: str,
        *,
        decision: str,
        statement: str | None = None,
        attributes: dict[str, Any] | None = None,
    ) -> KnowledgeClaim | None:
        status = "rejected" if decision == "reject" else "active"
        updated = await self.repo.decide_claim(
            claim_id, status=status, statement=statement, attributes=attributes
        )
        if updated is not None:
            await self.rematerialize_skills()
            await self.repo.bump_wiki_version()
        return updated

    async def record_skipped_gaps(self, gap_ids: list[str]) -> None:
        if not gap_ids:
            return
        skipped = await self.repo.get_meta("skipped_gaps", {})
        if not isinstance(skipped, dict):
            skipped = {}
        now = datetime.now(UTC).isoformat()
        for gid in gap_ids:
            skipped[gid] = now
        await self.repo.set_meta("skipped_gaps", skipped)

    async def get_skipped_gaps(self) -> dict[str, str]:
        skipped = await self.repo.get_meta("skipped_gaps", {})
        return skipped if isinstance(skipped, dict) else {}

    async def extract_pending_from_messages(
        self, session_id: Any, messages: list[Any], deps: Any
    ) -> None:
        """Hook called by AgentMemoryManager to turn chat messages into pending inbox claims."""

        llm: LlmConfig | None = getattr(deps, "llm_config", None)
        if llm is None or not messages:
            return
        text = "\n".join(
            f"- {getattr(m, 'content', '')}" for m in messages if getattr(m, "content", "").strip()
        )
        if len(text) < 20:
            return
        try:
            schema = ExtractedClaimsBatch.model_json_schema()
            system = extract_claims_system_prompt() + f"\n\nReturn JSON matching schema:\n{schema}"
            known = await self.repo.list_claims(status="active") + await self.repo.list_claims(
                status="pending"
            )
            res = await asyncio.to_thread(
                complete_json,
                provider=llm.provider,
                model_name=llm.model_name,
                api_key=llm.api_key,
                api_base=llm.api_base,
                system_prompt=system,
                user_prompt=extract_claims_user_prompt(
                    f"chat:{session_id}", text, known_claims_for_prompt(known)
                ),
                response_format=json_response_format(llm.provider),
                timeout_seconds=60.0,
                use_cache=False,
            )
            parsed = ExtractedClaimsBatch.model_validate(res.data)
            waiting = {(c.kind, c.subject_key) for c in known if c.status == "pending"}
            parsed.claims = [
                d
                for d in parsed.claims
                if (d.kind, normalize_subject_key(d.kind, d.subject_key)) not in waiting
            ]
            if parsed.claims:
                await self.add_claims(
                    parsed.claims,
                    source_type="inference",
                    source_ref=str(session_id),
                    force_pending=True,
                )
        except Exception:
            logger.debug("Background wiki claim extraction skipped", exc_info=True)
