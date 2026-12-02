"""Journal d'audit des requêtes : qui a demandé quoi, quelle décision, quelles sources.

Deux implémentations, même contrat :

- ``MemoryAuditLog`` : en mémoire, bornée (démo sans base) ;
- ``PostgresAuditLog`` : table ``audit_events`` (migration 0001), action ``RAG_QUERY``.

Règles :

- l'événement est écrit AVANT que la réponse soit délivrée ; si l'écriture
  échoue, la réponse n'est pas délivrée (pas de réponse sans trace) ;
- le journal enregistre des identifiants de documents, jamais leur contenu ;
- la lecture du journal est réservée aux rôles d'audit (``AUDIT_READER_ROLES``).
"""

from __future__ import annotations

import json
import statistics
import uuid
from collections import Counter, deque
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

from rag_enterprise_lab.multinational.generator import LabUser
from rag_enterprise_lab.multinational.policy import AUDIT_READER_ROLES
from rag_enterprise_lab.multinational.retrieval import GovernedAnswer

ACTION = "RAG_QUERY"


class AuditUnavailableError(RuntimeError):
    """Le journal n'a pas pu être écrit : la réponse ne doit pas être délivrée."""


@dataclass
class AuditEvent:
    request_id: str
    occurred_at: str
    actor_id: str
    actor_name: str
    actor_roles: list[str]
    actor_clearance: str
    question: str
    outcome: str
    engine: str
    elapsed_ms: float
    target_countries: list[str]
    source_ids: list[str]
    context_document_ids: list[str]
    discarded_versions: list[str]
    denied_after_acl: dict[str, int]
    batch_id: str | None = None
    channel: str = "ui"
    # Démo publique : identifiant de session du visiteur (cloisonne le journal).
    session_id: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


def build_event(
    user: LabUser,
    question: str,
    answer: GovernedAnswer,
    elapsed_ms: float,
    *,
    batch_id: str | None = None,
    channel: str = "ui",
    session_id: str | None = None,
) -> AuditEvent:
    return AuditEvent(
        request_id=str(uuid.uuid4()),
        occurred_at=datetime.now(UTC).isoformat(timespec="milliseconds"),
        actor_id=user.user_id,
        actor_name=user.display_name,
        actor_roles=[f"{a.role}@{a.scope}" for a in user.role_assignments],
        actor_clearance=user.clearance.value,
        question=question,
        outcome=answer.outcome.value,
        engine=answer.engine,
        elapsed_ms=round(elapsed_ms, 1),
        target_countries=list(answer.target_countries),
        source_ids=[d.document_id for d in answer.sources],
        context_document_ids=answer.context_document_ids,
        discarded_versions=list(answer.discarded_versions),
        denied_after_acl=dict(answer.denied_after_acl),
        batch_id=batch_id,
        channel=channel,
        session_id=session_id,
    )


def can_read_audit(user: LabUser) -> bool:
    return bool(AUDIT_READER_ROLES & set(user.roles))


def summarize(events: list[AuditEvent]) -> dict[str, Any]:
    outcomes = Counter(e.outcome for e in events)
    denied = Counter[str]()
    for e in events:
        denied.update(e.denied_after_acl)
    times = sorted(e.elapsed_ms for e in events)
    p95 = times[min(len(times) - 1, int(round(0.95 * (len(times) - 1))))] if times else None
    return {
        "total": len(events),
        "outcomes": dict(outcomes),
        "refusal_rate": round(outcomes.get("RESTRICTED", 0) / len(events), 3) if events else 0,
        "denied_after_acl": dict(denied),
        "distinct_users": len({e.actor_id for e in events}),
        "mean_ms": round(statistics.fmean(times), 1) if times else None,
        "p95_ms": p95,
    }


class AuditLog(Protocol):
    backend: str

    def record(self, event: AuditEvent) -> None: ...

    def recent(self, limit: int = 200, *, actor_id: str | None = None,
               outcome: str | None = None,
               session_id: str | None = None) -> list[AuditEvent]: ...


def _matches(event: AuditEvent, actor_id: str | None, outcome: str | None,
             session_id: str | None = None) -> bool:
    return (
        (actor_id is None or event.actor_id == actor_id)
        and (outcome is None or event.outcome == outcome)
        and (session_id is None or event.session_id == session_id)
    )


class MemoryAuditLog:
    backend = "memory"

    def __init__(self, capacity: int = 1000) -> None:
        self._events: deque[AuditEvent] = deque(maxlen=capacity)

    def record(self, event: AuditEvent) -> None:
        self._events.append(event)

    def recent(self, limit: int = 200, *, actor_id: str | None = None,
               outcome: str | None = None,
               session_id: str | None = None) -> list[AuditEvent]:
        selected = [e for e in reversed(self._events)
                    if _matches(e, actor_id, outcome, session_id)]
        return selected[:limit]


_INSERT = (
    "INSERT INTO audit_events (occurred_at, actor_id, action, resource_type, resource_id, "
    "decision, reason, request_id, metadata) "
    "VALUES (%s, %s, %s, 'rag_query', %s, %s, %s, %s, %s::jsonb)"
)
_SELECT = (
    "SELECT metadata FROM audit_events WHERE action = %s "
    "AND (%s::text IS NULL OR actor_id = %s) AND (%s::text IS NULL OR decision = %s) "
    "AND (%s::text IS NULL OR metadata ->> 'session_id' = %s) "
    "ORDER BY occurred_at DESC, id DESC LIMIT %s"
)


class PostgresAuditLog:
    backend = "postgresql"

    def __init__(self, dsn: str) -> None:
        self.dsn = dsn

    def _connect(self) -> Any:
        import psycopg

        return psycopg.connect(self.dsn, autocommit=True)

    def record(self, event: AuditEvent) -> None:
        reason = ",".join(sorted(event.denied_after_acl)) or None
        try:
            with self._connect() as conn:
                conn.execute(_INSERT, (
                    event.occurred_at, event.actor_id, ACTION,
                    event.source_ids[0] if event.source_ids else None,
                    event.outcome, reason, event.request_id,
                    json.dumps(asdict(event), ensure_ascii=False),
                ))
        except Exception as exc:  # noqa: BLE001 - toute erreur bloque la réponse
            raise AuditUnavailableError(str(exc)) from exc

    def recent(self, limit: int = 200, *, actor_id: str | None = None,
               outcome: str | None = None,
               session_id: str | None = None) -> list[AuditEvent]:
        with self._connect() as conn:
            rows = conn.execute(
                _SELECT,
                (ACTION, actor_id, actor_id, outcome, outcome, session_id, session_id, limit),
            ).fetchall()
        return [AuditEvent(**row[0]) for row in rows]
