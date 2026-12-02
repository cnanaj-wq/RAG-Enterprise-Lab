"""Moteur gouverné sur PostgreSQL (migrations 0001 à 0004).

Même contrat que ``GovernedIndex.ask`` : l'autorisation ACL -> RBAC -> ABAC et
le filtrage pays sont exécutés DANS la base par ``search_governed_chunks``,
avant le ranking. Python ne fait ensuite que la résolution d'autorité et la
mise en forme de la réponse, sur des lignes déjà autorisées.

Les métadonnées descriptives (type, statut, faits) sont relues depuis le
registre du lab (même graine que le chargement SQL), jamais depuis le LLM.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from rag_enterprise_lab.multinational.catalog import COUNTRY_BY_CODE
from rag_enterprise_lab.multinational.generator import DocType, LabDataset, LabUser
from rag_enterprise_lab.multinational.retrieval import (
    _RESTRICTED_CATEGORY_KEYWORDS,
    CLARIFICATION_MESSAGE,
    INSUFFICIENT_EVIDENCE_MESSAGE,
    Chunk,
    GovernedAnswer,
    GovernedIndex,
    Hit,
    Outcome,
    detect_countries,
    extractive_answer,
    normalize,
    tokenize,
)
from rag_enterprise_lab.security.acl import RESTRICTED_MESSAGE

_SUMMARY_SQL = (
    "SELECT decision, document_type, country_code, documents "
    "FROM governed_access_summary(%s, %s, %s, %s)"
)
_SEARCH_SQL = (
    "SELECT document_id, section_heading, content, hybrid_score "
    "FROM search_governed_chunks(%s, %s, %s, %s, %s, NULL, %s)"
)


def sql_query_text(question: str, excluded: set[str]) -> str:
    """Termes de la question pour ``websearch_to_tsquery('simple', ...)``, en OU.

    Les accents sont conservés (le tsvector 'simple' les conserve aussi) ; les
    mots vides et les noms de pays (qui servent au périmètre) sont retirés.
    """
    terms: list[str] = []
    for word in re.findall(r"[\w]+", question.lower()):
        if not tokenize(word) or normalize(word) in excluded:
            continue
        variants = {word}
        if len(word) > 4 and word.endswith("s"):
            variants.add(word[:-1])
        for variant in sorted(variants):
            if variant not in terms:
                terms.append(variant)
    return " or ".join(terms)


class SqlGovernedIndex:
    engine_name = "postgresql"

    def __init__(self, dataset: LabDataset, dsn: str) -> None:
        self.dataset = dataset
        self.dsn = dsn
        self._docs = {d.document_id: d for d in dataset.documents}

    def _connect(self) -> Any:
        import psycopg

        return psycopg.connect(self.dsn, autocommit=True)

    def ask(self, user: LabUser, question: str, *, top_k: int = 4) -> GovernedAnswer:
        targets = detect_countries(question)
        excluded = {
            normalize(word)
            for code in targets
            for alias in (COUNTRY_BY_CODE[code].name, *COUNTRY_BY_CODE[code].aliases)
            for word in re.findall(r"[\w]+", alias.lower())
        }
        query_terms = [t for t in tokenize(question) if t not in excluded]
        scope = targets or ([user.country_code] if user.country_code else None)
        # Rôles transmis sous la forme ROLE@PERIMETRE (migration 0005).
        params = (user.groups, user.scoped_roles, user.clearance.value)

        with self._connect() as conn:
            summary = conn.execute(_SUMMARY_SQL, (*params, scope)).fetchall()
            allowed = [(dtype, country, n) for decision, dtype, country, n in summary
                       if decision == "ALLOW"]
            denied = Counter[str]()
            for decision, _dtype, _country, n in summary:
                if decision.startswith(("RBAC", "ABAC")):
                    denied[decision] += n

            def answer(outcome: Outcome, message: str, hits: list[Hit] | None = None,
                       discarded: list[str] | None = None) -> GovernedAnswer:
                result = GovernedAnswer(outcome, message, user.user_id, targets or (scope or []),
                                        0, hits or [], discarded or [])
                result.engine = self.engine_name
                result.denied_after_acl = dict(sorted(denied.items()))
                result.authorized_document_count = sum(n for _t, _c, n in allowed)
                return result

            if targets and not any(country in targets for _t, country, _n in allowed):
                return answer(Outcome.RESTRICTED, RESTRICTED_MESSAGE)
            if scope is None and len({c for _t, c, _n in allowed if c}) > 1:
                return answer(Outcome.CLARIFICATION_NEEDED, CLARIFICATION_MESSAGE)

            rows = conn.execute(
                _SEARCH_SQL,
                (sql_query_text(question, excluded), *params, scope, top_k),
            ).fetchall()

        hits: list[Hit] = []
        for i, (doc_id, heading, content, score) in enumerate(rows):
            doc = self._docs.get(doc_id)
            if doc is None:
                continue
            # Le contenu SQL est préfixé « titre. section. » : on garde le corps seul.
            prefix = f"{doc.title}. {heading}. "
            body = content[len(prefix):] if content.startswith(prefix) else content
            hits.append(Hit(Chunk(f"{doc_id}#sql{i}", doc, heading or "", body), score))
        hits, discarded = GovernedIndex._resolve_authority(hits)

        allowed_types = {dtype for dtype, _c, _n in allowed}
        for doc_type, keywords in _RESTRICTED_CATEGORY_KEYWORDS.items():
            if set(query_terms) & keywords and doc_type.value not in allowed_types:
                return answer(Outcome.RESTRICTED, RESTRICTED_MESSAGE)
        if not hits:
            return answer(Outcome.INSUFFICIENT_EVIDENCE, INSUFFICIENT_EVIDENCE_MESSAGE)
        return answer(Outcome.ANSWERED, extractive_answer(question, hits), hits, discarded)


__all__ = ["SqlGovernedIndex", "sql_query_text", "DocType"]
