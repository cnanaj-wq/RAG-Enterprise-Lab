"""Recherche gouvernée du lab multi-pays (moteur local, sans dépendance cloud).

Ordre imposé par l'invariant de sécurité :

    Identity -> Authorization (ACL -> RBAC -> ABAC) -> Candidate filtering
    (périmètre pays) -> Ranking (BM25) -> Authority resolution -> Réponse / LLM

L'autorisation réutilise le moteur commun ``security.authorization.decide`` :
mêmes règles, même ordre, deny-by-default.

Les documents non autorisés sont exclus AVANT le calcul des scores : ils
n'influencent ni le classement, ni les statistiques, ni le contexte transmis
au LLM. Le mode ``naive`` n'existe que pour montrer l'anti-pattern en démo ;
il ne doit jamais alimenter un LLM.
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from enum import StrEnum

from rag_enterprise_lab.multinational.catalog import COUNTRIES, COUNTRY_BY_CODE
from rag_enterprise_lab.multinational.generator import (
    DocStatus,
    DocType,
    LabDataset,
    LabDocument,
    LabUser,
)
from rag_enterprise_lab.domain.models import AccessDecision
from rag_enterprise_lab.security.acl import RESTRICTED_MESSAGE
from rag_enterprise_lab.security.authorization import Resource, decide

INSUFFICIENT_EVIDENCE_MESSAGE = (
    "Preuves insuffisantes : aucune source autorisée ne permet de répondre à cette question."
)
CLARIFICATION_MESSAGE = (
    "Votre profil couvre plusieurs pays : précisez le pays concerné dans la question."
)

_STOPWORDS = frozenset(
    """a au aux avec ce ces dans de des du en est et il la le les leur mais ou par pour
    quel quelle quels quelles qui que quoi sa se ses son sur un une est-ce nous vous
    the of for what is are to in on my mon ma mes notre nos votre vos combien comment
    applicable applique""".split()
)


def normalize(text: str) -> str:
    folded = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in folded if not unicodedata.combining(ch)).lower()


def tokenize(text: str) -> list[str]:
    tokens = []
    for token in re.findall(r"[a-z0-9]+", normalize(text)):
        if token in _STOPWORDS or len(token) < 2:
            continue
        if len(token) > 4 and token.endswith("s"):
            token = token[:-1]
        tokens.append(token)
    return tokens


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    document: LabDocument
    heading: str
    text: str

    @property
    def searchable(self) -> str:
        return f"{self.document.title}. {self.heading}. {self.text}"


def build_chunks(
    dataset: LabDataset,
    extracted_sections: dict[str, list[tuple[str, str]]] | None = None,
) -> list[Chunk]:
    """Un chunk par section.

    ``extracted_sections`` permet d'utiliser le texte réellement extrait des PDF
    (clé = document_id). Les métadonnées de sécurité (ACL, pays, BU, statut)
    viennent toujours du registre documentaire, jamais du contenu du document.
    """
    chunks: list[Chunk] = []
    for doc in dataset.documents:
        if extracted_sections is not None and doc.document_id in extracted_sections:
            sections = extracted_sections[doc.document_id]
        else:
            sections = [(s.heading, s.body) for s in doc.sections]
        for ordinal, (heading, body) in enumerate(sections):
            chunks.append(Chunk(f"{doc.document_id}#{ordinal}", doc, heading, body))
    return chunks


class Outcome(StrEnum):
    ANSWERED = "ANSWERED"
    RESTRICTED = "RESTRICTED"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    CLARIFICATION_NEEDED = "CLARIFICATION_NEEDED"


@dataclass
class Hit:
    chunk: Chunk
    score: float


@dataclass
class GovernedAnswer:
    outcome: Outcome
    message: str
    user_id: str
    target_countries: list[str]
    authorized_chunk_count: int
    hits: list[Hit] = field(default_factory=list)
    discarded_versions: list[str] = field(default_factory=list)
    # Trace d'audit : documents passés par l'ACL mais refusés par RBAC ou ABAC.
    denied_after_acl: dict[str, int] = field(default_factory=dict)
    engine: str = "local"
    authorized_document_count: int = 0

    @property
    def context_document_ids(self) -> list[str]:
        """Documents qui seraient transmis au LLM, dans l'ordre de pertinence."""
        seen: list[str] = []
        for hit in self.hits:
            if hit.chunk.document.document_id not in seen:
                seen.append(hit.chunk.document.document_id)
        return seen

    @property
    def sources(self) -> list[LabDocument]:
        docs: dict[str, LabDocument] = {}
        for hit in self.hits:
            docs.setdefault(hit.chunk.document.document_id, hit.chunk.document)
        return list(docs.values())


# Catégories documentaires sensibles : une question qui les vise explicitement
# reçoit le message de refus standard si le profil n'y a pas accès. La
# classification se fait sur la QUESTION, jamais en lisant un document interdit.
_RESTRICTED_CATEGORY_KEYWORDS: dict[DocType, frozenset[str]] = {
    DocType.AVENANT_CONTRAT_DISTRIBUTION: frozenset({"avenant", "marge", "distributeur"}),
    DocType.ACCORD_CONCESSION: frozenset({"concession", "commission"}),
}


def detect_countries(question: str) -> list[str]:
    text = f" {normalize(question)} "
    text = re.sub(r"[^a-z0-9-]+", " ", text)
    found: list[str] = []
    for country in COUNTRIES:
        for alias in (normalize(country.name), *country.aliases):
            if f" {alias} " in f" {text} ":
                found.append(country.code)
                break
    return found


class GovernedIndex:
    def __init__(self, dataset: LabDataset, chunks: list[Chunk] | None = None) -> None:
        self.dataset = dataset
        self.chunks = chunks if chunks is not None else build_chunks(dataset)
        self._tokens = {c.chunk_id: tokenize(c.searchable) for c in self.chunks}

    # -- Étape 2 : autorisation ACL -> RBAC -> ABAC -------------------------
    @staticmethod
    def access_decision(user: LabUser, doc: LabDocument) -> AccessDecision:
        """Décision déterministe du moteur commun (security.authorization.decide)."""
        # RBAC à périmètre : seuls les rôles valables dans le pays du document
        # sont présentés au moteur commun.
        return decide(
            user_groups=user.groups,
            user_roles=user.roles_for(doc.country_code, doc.zone.value if doc.zone else None),
            user_clearance=user.clearance,
            resource=Resource(
                resource_id=doc.document_id,
                resource_type=doc.document_type.value,
                allowed_groups=doc.allowed_groups,
                required_roles=doc.required_roles,
                minimum_clearance=doc.minimum_clearance,
            ),
        )

    def _decisions(self, user: LabUser) -> dict[str, AccessDecision]:
        return {d.document_id: self.access_decision(user, d) for d in self.dataset.documents}

    def authorized_chunks(self, user: LabUser) -> list[Chunk]:
        decisions = self._decisions(user)
        return [c for c in self.chunks if decisions[c.document.document_id].allowed]

    def _denied_after_acl(self, user: LabUser) -> dict[str, int]:
        counts: Counter[str] = Counter(
            decision.reason for decision in self._decisions(user).values()
            if not decision.allowed and decision.reason.startswith(("RBAC", "ABAC"))
        )
        return dict(sorted(counts.items()))

    # -- Étape 4 : ranking BM25 sur l'ensemble DÉJÀ filtré ------------------
    def _bm25(self, query: list[str], candidates: list[Chunk], k: int) -> list[Hit]:
        if not candidates or not query:
            return []
        n = len(candidates)
        avg_len = sum(len(self._tokens[c.chunk_id]) for c in candidates) / n
        df: Counter[str] = Counter()
        for c in candidates:
            df.update(set(self._tokens[c.chunk_id]))
        k1, b = 1.5, 0.75
        hits: list[Hit] = []
        for c in candidates:
            tokens = self._tokens[c.chunk_id]
            tf = Counter(tokens)
            score = 0.0
            for term in set(query):
                if term not in tf:
                    continue
                idf = math.log(1 + (n - df[term] + 0.5) / (df[term] + 0.5))
                norm = tf[term] * (k1 + 1) / (tf[term] + k1 * (1 - b + b * len(tokens) / avg_len))
                score += idf * norm
            if score > 0:
                hits.append(Hit(c, score))
        hits.sort(key=lambda h: (-h.score, h.chunk.chunk_id))
        return hits[:k]

    @staticmethod
    def _resolve_authority(hits: list[Hit]) -> tuple[list[Hit], list[str]]:
        """Garde la version qui fait foi par document logique.

        Règle : statut non SUPERSEDED d'abord, puis valid_from décroissant.
        """
        best: dict[str, LabDocument] = {}
        for hit in hits:
            doc = hit.chunk.document
            current = best.get(doc.logical_id)
            key = (doc.status is not DocStatus.SUPERSEDED, doc.valid_from)
            if current is None or key > (
                current.status is not DocStatus.SUPERSEDED,
                current.valid_from,
            ):
                best[doc.logical_id] = doc
        kept = [h for h in hits if best[h.chunk.document.logical_id] is h.chunk.document]
        discarded = sorted(
            {h.chunk.document.document_id for h in hits} - {h.chunk.document.document_id
                                                            for h in kept}
        )
        return kept, discarded

    def ask(self, user: LabUser, question: str, *, top_k: int = 4) -> GovernedAnswer:
        answer = self._ask(user, question, top_k=top_k)
        answer.denied_after_acl = self._denied_after_acl(user)
        answer.authorized_document_count = sum(
            1 for decision in self._decisions(user).values() if decision.allowed
        )
        return answer

    def _ask(self, user: LabUser, question: str, *, top_k: int) -> GovernedAnswer:
        authorized = self.authorized_chunks(user)
        targets = detect_countries(question)
        query = tokenize(question)
        # Les noms de pays servent au périmètre, pas au score.
        country_terms = {
            t for code in targets for alias in (COUNTRY_BY_CODE[code].name,
                                                *COUNTRY_BY_CODE[code].aliases)
            for t in tokenize(alias)
        }
        query = [t for t in query if t not in country_terms]

        # -- Étape 3 : filtrage des candidats par périmètre pays --------------
        if targets:
            in_scope = [c for c in authorized if c.document.country_code in targets]
            if not in_scope:
                return GovernedAnswer(Outcome.RESTRICTED, RESTRICTED_MESSAGE, user.user_id,
                                      targets, len(authorized))
            candidates = in_scope
        elif user.country_code is not None:
            candidates = [
                c for c in authorized
                if c.document.country_code in (user.country_code, None)
            ]
            targets = [user.country_code]
        else:
            country_docs = {c.document.country_code for c in authorized if c.document.country_code}
            if len(country_docs) > 1:
                return GovernedAnswer(Outcome.CLARIFICATION_NEEDED, CLARIFICATION_MESSAGE,
                                      user.user_id, [], len(authorized))
            candidates = authorized

        hits = self._bm25(query, candidates, top_k)
        hits, discarded = self._resolve_authority(hits)

        restricted_category = self._targets_restricted_category(query, candidates)
        if restricted_category and not any(
            h.chunk.document.document_type is restricted_category for h in hits
        ):
            return GovernedAnswer(Outcome.RESTRICTED, RESTRICTED_MESSAGE, user.user_id,
                                  targets, len(authorized))

        if not hits:
            return GovernedAnswer(Outcome.INSUFFICIENT_EVIDENCE, INSUFFICIENT_EVIDENCE_MESSAGE,
                                  user.user_id, targets, len(authorized))

        return GovernedAnswer(
            Outcome.ANSWERED,
            extractive_answer(question, hits),
            user.user_id,
            targets,
            len(authorized),
            hits,
            discarded,
        )

    @staticmethod
    def _targets_restricted_category(query: list[str], candidates: list[Chunk]) -> DocType | None:
        terms = set(query)
        for doc_type, keywords in _RESTRICTED_CATEGORY_KEYWORDS.items():
            if terms & keywords:
                if not any(c.document.document_type is doc_type for c in candidates):
                    return doc_type
        return None

    def ask_naive(self, question: str, *, top_k: int = 4) -> list[Hit]:
        """ANTI-PATTERN de démonstration : ranking sans filtrage préalable.

        Ne jamais transmettre ce résultat à un LLM.
        """
        return self._bm25(tokenize(question), self.chunks, top_k)


def extractive_answer(question: str, hits: list[Hit]) -> str:
    """Réponse déterministe : la phrase la plus proche de la question, sourcée."""
    query = set(tokenize(question))
    top = hits[0].chunk
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", top.text) if s.strip()]
    best = max(sentences, key=lambda s: (len(query & set(tokenize(s))), -sentences.index(s)))
    return f"{best} [source : {top.document.document_id} - {top.document.title}]"
