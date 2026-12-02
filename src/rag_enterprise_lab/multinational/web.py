"""Interface web du lab multi-pays (FastAPI, usage local de démonstration).

    python scripts/run_multinational_ui.py              # moteur local
    python scripts/run_multinational_ui.py --dsn "..."  # + moteur PostgreSQL

L'interface ne prend aucune décision d'accès : elle appelle le moteur local ou
le moteur SQL, qui appliquent ACL -> RBAC -> ABAC avant toute recherche.
Identités simulées (sélection de profil) : ce n'est pas une authentification.
"""

from __future__ import annotations

import os
import re
import threading
import time
import uuid
from collections import deque
from dataclasses import asdict
from pathlib import Path
from typing import Any, Protocol

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field

from rag_enterprise_lab.multinational.audit import (
    AuditLog,
    AuditUnavailableError,
    MemoryAuditLog,
    PostgresAuditLog,
    build_event,
    can_read_audit,
    summarize,
)
from rag_enterprise_lab.multinational.catalog import BU_LABELS, COUNTRY_BY_CODE, MAISON_NAME
from rag_enterprise_lab.multinational.generator import (
    DEFAULT_SEED,
    LabDataset,
    LabUser,
    generate_lab_dataset,
)
from rag_enterprise_lab.multinational.retrieval import GovernedAnswer, GovernedIndex, Outcome
from rag_enterprise_lab.security.acl import RESTRICTED_MESSAGE

STATIC_DIR = Path(__file__).parent / "static"

# Profil suisse mis en avant + 7 autres pays + profils de contrôle RBAC/ABAC.
FEATURED_PROFILE = "NV-CH-RETAIL"
COUNTRY_PROFILES = (
    "NV-FR-RETAIL", "NV-DE-RETAIL", "NV-IT-RETAIL", "NV-GB-RETAIL",
    "NV-US-RETAIL", "NV-JP-RETAIL", "NV-AE-RETAIL",
)
CONTROL_PROFILES = (
    "NV-FR-WHOLESALE", "NV-FR-WHOLESALE-INTERN", "NV-FR-WHOLESALE-EXTERNAL", "NV-FR-CH-DUAL",
    "NV-ZONE-EMEA", "NV-GROUP-DIRECTION",
)
AUDITOR_PROFILE = "NV-GROUP-AUDIT"

SUGGESTED_QUESTIONS = (
    "Quelle est la remise maximale autorisée pour un client VIP ?",
    "Quelle est la remise maximale pour un client VIP en Suisse ?",
    "Quelle est la marge distributeur prévue par l'avenant ?",
    "Quel est le plafond de paiement en espèces ?",
    "Quel est l'outil d'IA générative autorisé pour les données clients ?",
    "Quelle est la marge distributeur prévue par l'avenant en Suisse ?",
)

OUTCOME_LABELS: dict[Outcome, tuple[str, str]] = {
    Outcome.ANSWERED: ("✅", "Accès autorisé"),
    Outcome.RESTRICTED: ("🔒", "Accès refusé"),
    Outcome.CLARIFICATION_NEEDED: ("🧭", "Précision requise"),
    Outcome.INSUFFICIENT_EVIDENCE: ("🔎", "Preuves insuffisantes"),
}


class Engine(Protocol):
    def ask(self, user: LabUser, question: str, *, top_k: int = 4) -> GovernedAnswer: ...


_SESSION_RE = re.compile(r"^[A-Za-z0-9-]{16,64}$")


class RateLimiter:
    """Fenêtre glissante en mémoire : N requêtes par minute et par client."""

    def __init__(self, per_minute: int) -> None:
        self.per_minute = per_minute
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            hits = self._hits.setdefault(key, deque())
            while hits and now - hits[0] > 60:
                hits.popleft()
            if len(hits) >= self.per_minute:
                return False
            hits.append(now)
            if len(self._hits) > 10_000:  # borne mémoire
                self._hits.clear()
            return True


class AskRequest(BaseModel):
    user_id: str
    question: str = Field(min_length=3, max_length=500)
    engine: str = "local"


class CompareRequest(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    engine: str = "local"


def flag(country_code: str | None) -> str:
    if not country_code:
        return "🌐"
    return "".join(chr(0x1F1E6 + ord(ch) - ord("A")) for ch in country_code.upper())


def profile_payload(user: LabUser) -> dict[str, Any]:
    country = COUNTRY_BY_CODE.get(user.country_code or "")
    if country is not None:
        scope = country.name
    elif user.zone is not None:
        scope = f"Zone {user.zone.value}"
    else:
        scope = "Groupe"
    return {
        "user_id": user.user_id,
        "display_name": user.display_name,
        "job_title": user.job_title,
        "country_code": user.country_code,
        "scope": scope,
        "flag": flag(user.country_code),
        "business_unit": BU_LABELS[user.business_unit] if user.business_unit else None,
        "roles": user.roles,
        "role_assignments": [f"{a.role} @ {a.scope}" for a in user.role_assignments],
        "clearance": user.clearance.value,
        "employment_type": user.employment_type,
        "groups": user.groups,
    }


def answer_payload(answer: GovernedAnswer, elapsed_ms: float) -> dict[str, Any]:
    emoji, label = OUTCOME_LABELS[answer.outcome]
    sources = [
        {
            "document_id": doc.document_id,
            "title": doc.title,
            "version": doc.version_label,
            "status": doc.status.value,
            "valid_from": doc.valid_from.isoformat(),
            "classification": doc.classification,
            "scope": COUNTRY_BY_CODE[doc.country_code].name if doc.country_code else "Groupe",
            "business_unit": BU_LABELS[doc.business_unit] if doc.business_unit else None,
            "minimum_clearance": doc.minimum_clearance.value if doc.minimum_clearance else None,
            "required_roles": doc.required_roles,
        }
        for doc in answer.sources
    ]
    return {
        "outcome": answer.outcome.value,
        "emoji": emoji,
        "label": label,
        "allowed": answer.outcome is Outcome.ANSWERED,
        "message": answer.message,
        "engine": answer.engine,
        "elapsed_ms": round(elapsed_ms, 1),
        "authorized_documents": answer.authorized_document_count,
        "denied_after_acl": answer.denied_after_acl,
        "context_document_ids": answer.context_document_ids,
        "discarded_versions": answer.discarded_versions,
        "target_countries": [COUNTRY_BY_CODE[c].name for c in answer.target_countries
                             if c in COUNTRY_BY_CODE],
        "sources": sources,
    }


def create_app(
    dataset: LabDataset | None = None,
    dsn: str | None = None,
    audit_log: AuditLog | None = None,
    public_demo: bool = False,
    rate_per_minute: int = 30,
) -> FastAPI:
    """``public_demo`` : démo exposée sur Internet.

    - chaque visiteur a un identifiant de session (en-tête ``X-Demo-Session``) ;
    - le journal d'audit ne montre que les questions de cette session ;
    - limite de débit par adresse IP ;
    - moteur local uniquement (aucune base, aucune clé).
    """
    if public_demo:
        dsn = None
    limiter = RateLimiter(rate_per_minute) if public_demo else None
    dataset = dataset or generate_lab_dataset(DEFAULT_SEED)
    audit: AuditLog = audit_log or (PostgresAuditLog(dsn) if dsn else MemoryAuditLog())
    engines: dict[str, Engine] = {"local": GovernedIndex(dataset)}
    if dsn:
        from rag_enterprise_lab.multinational.sql_engine import SqlGovernedIndex

        engines["postgresql"] = SqlGovernedIndex(dataset, dsn)

    app = FastAPI(title=f"{MAISON_NAME} — RAG gouverné", version="0.1.0")

    def get_user(user_id: str) -> LabUser:
        try:
            return dataset.user(user_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Profil inconnu") from exc

    def get_engine(name: str) -> Engine:
        if name not in engines:
            raise HTTPException(status_code=400, detail=f"Moteur indisponible : {name}")
        return engines[name]

    def guard(request: Request, session: str | None) -> str | None:
        """Démo publique : session obligatoire et limite de débit."""
        if not public_demo:
            return session if session and _SESSION_RE.match(session) else None
        if not session or not _SESSION_RE.match(session):
            raise HTTPException(status_code=400, detail="Session de démo manquante.")
        forwarded = request.headers.get("x-forwarded-for", "")
        client = forwarded.split(",")[0].strip() or (
            request.client.host if request.client else "inconnu"
        )
        assert limiter is not None
        if not limiter.allow(client):
            raise HTTPException(status_code=429,
                                detail="Trop de requêtes : réessayez dans une minute.")
        return session

    def run(engine: Engine, user: LabUser, question: str,
            batch_id: str | None = None, session_id: str | None = None) -> dict[str, Any]:
        start = time.perf_counter()
        answer = engine.ask(user, question)
        elapsed_ms = (time.perf_counter() - start) * 1000
        event = build_event(user, question, answer, elapsed_ms, batch_id=batch_id,
                            session_id=session_id)
        try:
            audit.record(event)  # pas de réponse sans trace
        except AuditUnavailableError as exc:
            raise HTTPException(
                status_code=503,
                detail="Journal d'audit indisponible : réponse non délivrée.",
            ) from exc
        payload = answer_payload(answer, elapsed_ms)
        payload["request_id"] = event.request_id
        return payload

    @app.get("/", response_class=HTMLResponse)
    def portal() -> str:
        """Portail des labs : liste animée + volet de démonstration intégré."""
        return (STATIC_DIR / "portal.html").read_text(encoding="utf-8")

    @app.get("/maison-nova", include_in_schema=False)
    def maison_nova_redirect() -> RedirectResponse:
        return RedirectResponse("/maison-nova/")

    @app.get("/maison-nova/", response_class=HTMLResponse)
    def index() -> str:
        return (STATIC_DIR / "index.html").read_text(encoding="utf-8")

    @app.get("/api/meta")
    def meta() -> dict[str, Any]:
        return {
            "maison": MAISON_NAME,
            "engines": list(engines),
            "audit_backend": audit.backend,
            "public_demo": public_demo,
            "documents": len(dataset.documents),
            "users": len(dataset.users),
            "countries": len(COUNTRY_BY_CODE),
            "suggested_questions": list(SUGGESTED_QUESTIONS),
        }

    @app.get("/api/profiles")
    def profiles() -> dict[str, Any]:
        return {
            "featured": profile_payload(dataset.user(FEATURED_PROFILE)),
            "countries": [profile_payload(dataset.user(u)) for u in COUNTRY_PROFILES],
            "controls": [profile_payload(dataset.user(u)) for u in CONTROL_PROFILES],
            "auditor": profile_payload(dataset.user(AUDITOR_PROFILE)),
        }

    @app.post("/api/ask")
    def ask(request: AskRequest, http: Request,
            x_demo_session: str | None = Header(default=None)) -> dict[str, Any]:
        session = guard(http, x_demo_session)
        user = get_user(request.user_id)
        payload = run(get_engine(request.engine), user, request.question, session_id=session)
        payload["profile"] = profile_payload(user)
        return payload

    @app.post("/api/compare")
    def compare(request: CompareRequest, http: Request,
                x_demo_session: str | None = Header(default=None)) -> dict[str, Any]:
        session = guard(http, x_demo_session)
        engine = get_engine(request.engine)
        batch_id = str(uuid.uuid4())
        rows = []
        for user_id in (FEATURED_PROFILE, *COUNTRY_PROFILES, *CONTROL_PROFILES):
            user = dataset.user(user_id)
            rows.append({"profile": profile_payload(user),
                         **run(engine, user, request.question, batch_id, session)})
        return {"question": request.question, "engine": request.engine, "rows": rows,
                "batch_id": batch_id}

    @app.get("/api/audit")
    def audit_journal(http: Request, viewer: str, actor_id: str | None = None,
                      outcome: str | None = None, limit: int = 200,
                      x_demo_session: str | None = Header(default=None)) -> dict[str, Any]:
        session = guard(http, x_demo_session)
        reader = get_user(viewer)
        if not can_read_audit(reader):
            raise HTTPException(status_code=403, detail=RESTRICTED_MESSAGE)
        # Démo publique : un visiteur ne voit que ses propres questions.
        events = audit.recent(max(1, min(limit, 1000)), actor_id=actor_id or None,
                              outcome=outcome or None,
                              session_id=session if public_demo else None)
        return {
            "public_demo": public_demo,
            "backend": audit.backend,
            "summary": summarize(events),
            "events": [asdict(e) for e in events],
        }

    return app


def app_from_env() -> FastAPI:
    """Point d'entrée uvicorn.

    - ``RAG_LAB_PG_DSN`` : active le moteur PostgreSQL ;
    - ``RAG_LAB_PUBLIC_DEMO=1`` : mode démo publique (Cloud Run).
    """
    return create_app(
        dsn=os.environ.get("RAG_LAB_PG_DSN") or None,
        public_demo=os.environ.get("RAG_LAB_PUBLIC_DEMO") == "1",
        rate_per_minute=int(os.environ.get("RAG_LAB_RATE_PER_MINUTE", "30")),
    )
