"""Lab multi-pays : volumétrie, ACL, filtrage avant ranking, PDF et SQL."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from rag_enterprise_lab.multinational.catalog import (
    COUNTRIES,
    FIXED_DOCUMENT_COUNTS,
    GROUP_ALL_EMPLOYEES,
    document_acl,
)
from rag_enterprise_lab.multinational.generation import build_prompt, generate_with_claude
from rag_enterprise_lab.multinational.generator import (
    DEFAULT_SEED,
    DocStatus,
    DocType,
    document_counts,
    generate_lab_dataset,
)
from rag_enterprise_lab.multinational.retrieval import (
    GovernedIndex,
    Outcome,
    detect_countries,
)
from rag_enterprise_lab.multinational.sql_export import export_sql
from rag_enterprise_lab.security.acl import RESTRICTED_MESSAGE

ROOT = Path(__file__).resolve().parents[1]
SEED_DIR = ROOT / "data" / "seed" / "multinational"
VIP = "Quelle est la remise maximale autorisée pour un client VIP ?"
VIP_CH = "Quelle est la remise maximale pour un client VIP en Suisse ?"
MARGIN = "Quelle est la marge distributeur prévue par l'avenant ?"


@pytest.fixture(scope="module")
def dataset():
    return generate_lab_dataset(DEFAULT_SEED)


@pytest.fixture(scope="module")
def index(dataset):
    return GovernedIndex(dataset)


# --- Volumétrie et référentiel ---------------------------------------------


def test_fourteen_countries_including_france():
    codes = [c.code for c in COUNTRIES]
    assert len(codes) == 14 == len(set(codes))
    assert "FR" in codes


def test_requested_document_counts_and_random_counts_are_reproducible(dataset):
    counts = document_counts(DEFAULT_SEED)
    for code, expected in FIXED_DOCUMENT_COUNTS.items():
        assert counts[code] == expected
        assert len(dataset.documents_for_country(code)) == expected
    assert counts == document_counts(DEFAULT_SEED)
    assert all(4 <= n <= 20 for c, n in counts.items() if c not in FIXED_DOCUMENT_COUNTS)


def test_dataset_is_deterministic():
    a = generate_lab_dataset(DEFAULT_SEED).model_dump(mode="json")
    b = generate_lab_dataset(DEFAULT_SEED).model_dump(mode="json")
    assert a == b


def test_committed_seed_matches_generator(dataset):
    documents = json.loads((SEED_DIR / "documents.json").read_text(encoding="utf-8"))
    users = json.loads((SEED_DIR / "users.json").read_text(encoding="utf-8"))
    assert documents == [d.model_dump(mode="json") for d in dataset.documents]
    assert users == [u.model_dump(mode="json") for u in dataset.users]


def test_every_country_has_one_current_commercial_policy_and_users(dataset):
    for country in COUNTRIES:
        current = [
            d for d in dataset.documents_for_country(country.code)
            if d.document_type is DocType.POLITIQUE_COMMERCIALE
            and d.status is not DocStatus.SUPERSEDED
        ]
        assert len(current) == 1
        assert any(u.country_code == country.code for u in dataset.users)


def test_every_document_has_a_non_empty_acl(dataset):
    assert all(d.allowed_groups for d in dataset.documents)


def test_bu_document_acl_excludes_other_bu_of_same_country():
    from rag_enterprise_lab.multinational.catalog import BusinessUnit

    acl = document_acl("FR", BusinessUnit.WHOLESALE)
    assert "RAG_COUNTRY_FR_WHOLESALE" in acl
    assert "RAG_COUNTRY_FR" not in acl
    assert "RAG_COUNTRY_FR_RETAIL" not in acl
    assert GROUP_ALL_EMPLOYEES not in acl


# --- Recherche gouvernée ---------------------------------------------------


def test_same_question_returns_each_users_own_country_policy(dataset, index):
    for country in COUNTRIES:
        user = dataset.user(f"NV-{country.code}-{country.business_units[0].value}")
        answer = index.ask(user, VIP)
        assert answer.outcome is Outcome.ANSWERED
        top = answer.sources[0]
        assert top.country_code == country.code
        assert top.document_type is DocType.POLITIQUE_COMMERCIALE
        assert top.status is not DocStatus.SUPERSEDED
        assert f"{top.facts['remise_vip_max_pct']} %" in answer.message


def test_context_never_contains_unauthorized_documents(dataset, index):
    questions = [VIP, VIP_CH, MARGIN, "remise VIP Japon", "commission concession",
                 "plafond paiement especes", "hausse tarifaire"]
    for user in dataset.users:
        for question in questions:
            answer = index.ask(user, question)
            for doc in answer.sources:
                assert set(doc.allowed_groups) & set(user.groups), (user.user_id, question)


def test_foreign_country_question_is_refused_with_standard_message(dataset, index):
    answer = index.ask(dataset.user("NV-FR-RETAIL"), VIP_CH)
    assert answer.outcome is Outcome.RESTRICTED
    assert answer.message == RESTRICTED_MESSAGE
    assert answer.context_document_ids == []


def test_zone_management_sees_its_zone_only(dataset, index):
    emea = index.ask(dataset.user("NV-ZONE-EMEA"), VIP_CH)
    assert emea.outcome is Outcome.ANSWERED
    assert emea.sources[0].country_code == "CH"
    apac = index.ask(dataset.user("NV-ZONE-APAC"), VIP_CH)
    assert apac.outcome is Outcome.RESTRICTED


def test_multi_country_profile_must_name_a_country(dataset, index):
    answer = index.ask(dataset.user("NV-GROUP-DIRECTION"), VIP)
    assert answer.outcome is Outcome.CLARIFICATION_NEEDED


def test_confidential_amendment_restricted_to_wholesale(dataset, index):
    retail = index.ask(dataset.user("NV-FR-RETAIL"), MARGIN)
    assert retail.outcome is Outcome.RESTRICTED
    wholesale = index.ask(dataset.user("NV-FR-WHOLESALE"), MARGIN)
    assert wholesale.outcome is Outcome.ANSWERED
    assert wholesale.sources[0].document_type is DocType.AVENANT_CONTRAT_DISTRIBUTION


def test_superseded_policy_is_discarded(dataset, index):
    answer = index.ask(dataset.user("NV-FR-RETAIL"), VIP)
    superseded = [d.document_id for d in dataset.documents_for_country("FR")
                  if d.status is DocStatus.SUPERSEDED]
    assert superseded
    assert not set(superseded) & set(answer.context_document_ids)
    assert set(superseded) <= set(answer.discarded_versions)


def test_unauthorized_documents_do_not_influence_ranking(dataset):
    """Retirer du corpus tout ce que l'utilisateur ne voit pas ne change rien."""
    user = dataset.user("NV-CH-RETAIL")
    full = GovernedIndex(dataset).ask(user, VIP)
    visible = dataset.model_copy(update={"documents": [
        d for d in dataset.documents if set(d.allowed_groups) & set(user.groups)
    ]})
    reduced = GovernedIndex(visible).ask(user, VIP)
    assert [(h.chunk.chunk_id, round(h.score, 9)) for h in full.hits] == [
        (h.chunk.chunk_id, round(h.score, 9)) for h in reduced.hits
    ]


def test_naive_mode_demonstrates_leak(dataset, index):
    user = dataset.user("NV-FR-RETAIL")
    leaked = [h for h in index.ask_naive(VIP_CH)
              if not set(h.chunk.document.allowed_groups) & set(user.groups)]
    assert leaked


def test_country_detection():
    assert detect_countries("remise VIP en Suisse") == ["CH"]
    assert detect_countries("politique aux États-Unis et au Japon") == ["US", "JP"]
    assert detect_countries("remise VIP") == []


# --- Génération : Claude ne reçoit que des extraits autorisés ---------------


class _FakeClient:
    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.beta = self
        self.messages = self

    def create(self, **kwargs):
        self.calls.append(kwargs)

        class _Block:
            type = "text"
            text = "La remise maximale est de 10 % [MN-CH-0001]."

        class _Response:
            stop_reason = "end_turn"
            content = [_Block()]

        return _Response()


def test_claude_prompt_contains_only_authorized_sources(dataset, index):
    user = dataset.user("NV-CH-RETAIL")
    answer = index.ask(user, VIP)
    client = _FakeClient()
    text = generate_with_claude(VIP, answer, client=client)
    assert "MN-CH-0001" in text
    prompt = client.calls[0]["messages"][0]["content"]
    for doc in dataset.documents:
        if doc.document_id in prompt:
            assert set(doc.allowed_groups) & set(user.groups)


def test_claude_is_never_called_on_restricted_answer(dataset, index):
    answer = index.ask(dataset.user("NV-FR-RETAIL"), VIP_CH)
    with pytest.raises(ValueError):
        build_prompt(VIP_CH, answer)


# --- PDF et SQL ------------------------------------------------------------


def test_pdf_roundtrip_preserves_sections(dataset, tmp_path):
    pytest.importorskip("reportlab")
    pytest.importorskip("pypdf")
    from rag_enterprise_lab.multinational.pdf import extract_sections, render_pdf

    for doc in dataset.documents_for_country("CH"):
        path = tmp_path / doc.pdf_filename
        render_pdf(doc, path)
        assert path.read_bytes().startswith(b"%PDF")
        assert extract_sections(path) == [(s.heading, s.body) for s in doc.sections]


def test_sql_export_is_idempotent_and_never_deletes(dataset):
    sql = export_sql(dataset).lower()
    assert "delete " not in sql and "truncate" not in sql and "drop " not in sql
    assert sql.count("insert into document_versions") == len(dataset.documents)
    assert sql.count("insert into document_acl") == sum(len(d.allowed_groups)
                                                        for d in dataset.documents)


def test_scope_migration_filters_acl_before_scope_and_ranking():
    sql = (ROOT / "database" / "migrations" / "0003_multinational_scope.sql").read_text(
        encoding="utf-8").lower()
    authorized = sql.index("with authorized as materialized")
    in_scope = sql.index("in_scope as materialized")
    lexical = sql.index("lexical as (")
    assert authorized < in_scope < lexical
    assert "acl.group_name = any(p_caller_groups)" in sql


@pytest.mark.postgres
@pytest.mark.skipif(not os.environ.get("RAG_LAB_PG_DSN"),
                    reason="RAG_LAB_PG_DSN absent : pas de PostgreSQL de test")
def test_postgres_scoped_search(dataset):
    psycopg = pytest.importorskip("psycopg")
    with psycopg.connect(os.environ["RAG_LAB_PG_DSN"], autocommit=True) as conn:
        conn.execute(export_sql(dataset))
        fr = dataset.user("NV-FR-RETAIL").groups
        rows = conn.execute(
            "SELECT document_id FROM search_authorized_chunks_in_scope(%s, %s, %s, NULL, 10)",
            ("remise or vip", fr, ["CH"]),
        ).fetchall()
        assert rows == []
        emea = dataset.user("NV-ZONE-EMEA").groups
        rows = conn.execute(
            "SELECT document_id FROM search_authorized_chunks_in_scope(%s, %s, %s, NULL, 3)",
            ("remise or vip", emea, ["CH"]),
        ).fetchall()
        assert rows and all(r[0].startswith("MN-CH-") for r in rows)
