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


def test_at_most_one_policy_in_force_per_type_bu_and_country(dataset):
    """Pas de politiques contradictoires simultanément en vigueur."""
    from collections import Counter

    distinct = {DocType.AVENANT_CONTRAT_DISTRIBUTION, DocType.ACCORD_CONCESSION}
    in_force = Counter(
        (d.country_code, d.document_type, d.business_unit)
        for d in dataset.documents
        if d.country_code and d.status is not DocStatus.SUPERSEDED
        and d.document_type not in distinct
    )
    assert all(n == 1 for n in in_force.values())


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
                assert index.access_decision(user, doc).allowed, (user.user_id, question)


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


# --- RBAC / ABAC --------------------------------------------------------------


def test_contract_documents_carry_rbac_and_abac_requirements(dataset):
    from rag_enterprise_lab.domain.organization import Clearance

    contractual = {DocType.AVENANT_CONTRAT_DISTRIBUTION, DocType.ACCORD_CONCESSION}
    for doc in dataset.documents:
        if doc.document_type in contractual:
            assert "KEY_ACCOUNT_MANAGER" in doc.required_roles
            assert "INTERN" not in doc.required_roles
            assert doc.minimum_clearance is Clearance.ELEVATED
        else:
            assert doc.required_roles == [] and doc.minimum_clearance is None


def test_rbac_denies_intern_with_same_groups(dataset, index):
    kam, intern = dataset.user("NV-FR-WHOLESALE"), dataset.user("NV-FR-WHOLESALE-INTERN")
    assert intern.groups == kam.groups
    answer = index.ask(intern, MARGIN)
    assert answer.outcome is Outcome.RESTRICTED
    assert answer.message == RESTRICTED_MESSAGE
    assert answer.context_document_ids == []
    assert answer.denied_after_acl.get("RBAC_ROLE_MISSING", 0) > 0


def test_abac_denies_external_kam_without_clearance(dataset, index):
    kam, ext = dataset.user("NV-FR-WHOLESALE"), dataset.user("NV-FR-WHOLESALE-EXTERNAL")
    assert ext.groups == kam.groups and ext.roles == kam.roles
    answer = index.ask(ext, MARGIN)
    assert answer.outcome is Outcome.RESTRICTED
    assert answer.context_document_ids == []
    assert answer.denied_after_acl.get("ABAC_CLEARANCE_INSUFFICIENT", 0) > 0


def test_rbac_abac_only_restrict_contract_documents(dataset, index):
    """Le stagiaire garde l'accès aux documents régis par l'ACL seule."""
    answer = index.ask(dataset.user("NV-FR-WHOLESALE-INTERN"), VIP)
    assert answer.outcome is Outcome.ANSWERED
    assert answer.sources[0].document_type is DocType.POLITIQUE_COMMERCIALE


def test_country_manager_reads_contracts(dataset, index):
    answer = index.ask(dataset.user("NV-FR-MANAGER"), MARGIN)
    assert answer.outcome is Outcome.ANSWERED
    assert answer.sources[0].document_type is DocType.AVENANT_CONTRAT_DISTRIBUTION


def test_decision_order_is_acl_then_rbac_then_abac(dataset, index):
    intern = dataset.user("NV-FR-WHOLESALE-INTERN")
    avenant = next(d for d in dataset.documents_for_country("FR")
                   if d.document_type is DocType.AVENANT_CONTRAT_DISTRIBUTION)
    swiss = next(d for d in dataset.documents_for_country("CH")
                 if d.document_type is DocType.AVENANT_CONTRAT_DISTRIBUTION)
    assert index.access_decision(intern, swiss).reason == "ACL_NO_MATCH"
    assert index.access_decision(intern, avenant).reason == "RBAC_ROLE_MISSING"
    ext = dataset.user("NV-FR-WHOLESALE-EXTERNAL")
    assert index.access_decision(ext, avenant).reason == "ABAC_CLEARANCE_INSUFFICIENT"
    kam = dataset.user("NV-FR-WHOLESALE")
    assert index.access_decision(kam, avenant).reason == "ACL_RBAC_ABAC_MATCH"


_MATRIX_USERS = ("NV-FR-RETAIL", "NV-FR-WHOLESALE", "NV-FR-WHOLESALE-INTERN",
                 "NV-FR-WHOLESALE-EXTERNAL", "NV-FR-MANAGER", "NV-ZONE-EMEA", "NV-ZONE-APAC")
# Reflet exact de la matrice de docs/multinational/besoins-metier.md (§ 5).
_MATRIX = {
    "MN-FR-0002": ("OK", "OK", "OK", "OK", "OK", "OK", "ACL"),
    "MN-FR-0006": ("OK", "ACL", "ACL", "ACL", "OK", "OK", "ACL"),
    "MN-FR-0003": ("ACL", "OK", "RBAC", "ABAC", "OK", "OK", "ACL"),
    "MN-CH-0001": ("ACL", "ACL", "ACL", "ACL", "ACL", "OK", "ACL"),
    "MN-GRP-0002": ("OK", "OK", "OK", "OK", "OK", "OK", "OK"),
}


def test_documented_access_matrix_matches_engine(dataset, index):
    docs = {d.document_id: d for d in dataset.documents}
    for doc_id, expected in _MATRIX.items():
        for user_id, want in zip(_MATRIX_USERS, expected, strict=True):
            decision = index.access_decision(dataset.user(user_id), docs[doc_id])
            got = "OK" if decision.allowed else decision.reason.split("_")[0]
            assert got == want, (doc_id, user_id, decision.reason)


# --- RBAC à périmètre (double rattachement) -------------------------------------

MARGIN_FR = "Quelle est la marge distributeur prévue par l'avenant en France ?"
MARGIN_CH = "Quelle est la marge distributeur prévue par l'avenant en Suisse ?"


def test_role_scope_coverage_rules():
    from rag_enterprise_lab.multinational.policy import scope_covers

    assert scope_covers("FR", "FR", "EMEA")
    assert not scope_covers("FR", "CH", "EMEA")
    assert scope_covers("EMEA", "CH", "EMEA")
    assert not scope_covers("APAC", "CH", "EMEA")
    assert scope_covers("GROUP", "JP", "APAC")
    assert scope_covers("GROUP", None, None)
    assert not scope_covers("FR", None, None)


def test_every_profile_has_scoped_roles(dataset):
    for user in dataset.users:
        assert user.role_assignments, user.user_id
        assert all("@" in token for token in user.scoped_roles)


def test_dual_country_profile_reads_contracts_only_where_role_applies(dataset, index):
    dual = dataset.user("NV-FR-CH-DUAL")
    assert dual.scoped_roles == ["KEY_ACCOUNT_MANAGER@FR", "SALES_ADVISOR@CH"]
    france = index.ask(dual, MARGIN_FR)
    assert france.outcome is Outcome.ANSWERED
    assert france.sources[0].country_code == "FR"
    suisse = index.ask(dual, MARGIN_CH)
    assert suisse.outcome is Outcome.RESTRICTED
    assert suisse.context_document_ids == []
    swiss_contract = next(d for d in dataset.documents_for_country("CH")
                          if d.document_type is DocType.AVENANT_CONTRAT_DISTRIBUTION)
    assert index.access_decision(dual, swiss_contract).reason == "RBAC_ROLE_MISSING"
    # Sans rattachement des rôles, ses groupes l'auraient laissé lire le contrat suisse.
    assert set(swiss_contract.allowed_groups) & set(dual.groups)


def test_dual_country_profile_keeps_non_contract_access_in_both_countries(dataset, index):
    dual = dataset.user("NV-FR-CH-DUAL")
    assert index.ask(dual, VIP).sources[0].country_code == "FR"
    assert index.ask(dual, VIP_CH).sources[0].country_code == "CH"


def test_scoped_rbac_migration_rejects_unscoped_roles():
    sql = (ROOT / "database" / "migrations" / "0005_scoped_rbac.sql").read_text(
        encoding="utf-8").lower()
    assert "create or replace function role_scope_covers" in sql
    assert "position('@' in token) > 1" in sql
    assert "split_part(token, '@', 1) = any(dv.required_roles)" in sql


@pytest.mark.postgres
@pytest.mark.skipif(not os.environ.get("RAG_LAB_PG_DSN"),
                    reason="RAG_LAB_PG_DSN absent : pas de PostgreSQL de test")
def test_postgres_scoped_rbac_dual_profile(dataset):
    psycopg = pytest.importorskip("psycopg")
    dual = dataset.user("NV-FR-CH-DUAL")
    query = "marge or distributeur or avenant"
    with psycopg.connect(os.environ["RAG_LAB_PG_DSN"], autocommit=True) as conn:
        conn.execute(export_sql(dataset))

        def rows(roles, countries):
            return conn.execute(
                "SELECT document_id FROM search_governed_chunks(%s, %s, %s, %s, %s, NULL, 5)",
                (query, dual.groups, roles, dual.clearance.value, countries),
            ).fetchall()

        assert rows(dual.scoped_roles, ["FR"])
        assert rows(dual.scoped_roles, ["CH"]) == []
        # Ancien format sans périmètre : non reconnu, fail closed.
        assert rows(["KEY_ACCOUNT_MANAGER"], ["FR"]) == []


def test_superseded_policy_is_discarded(dataset, index):
    answer = index.ask(dataset.user("NV-FR-RETAIL"), VIP)
    superseded = [d.document_id for d in dataset.documents_for_country("FR")
                  if d.status is DocStatus.SUPERSEDED
                  and d.document_type is DocType.POLITIQUE_COMMERCIALE]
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
            assert index.access_decision(user, doc).allowed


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


def test_rbac_abac_migration_decides_before_ranking():
    sql = (ROOT / "database" / "migrations" / "0004_rbac_abac_sql.sql").read_text(
        encoding="utf-8").lower()
    decision = sql.index("create or replace function document_access_decision")
    assert sql.index("'acl_no_match'", decision) < sql.index("'rbac_role_missing'", decision) \
        < sql.index("'abac_clearance_insufficient'", decision)
    search = sql.index("create or replace function search_governed_chunks")
    assert sql.index("authorized_versions as materialized", search) \
        < sql.index("in_scope as materialized", search) < sql.index("lexical as (", search)
    # Les fonctions ACL-only deviennent fail closed.
    assert "cardinality(dv.required_roles) = 0" in sql
    assert "array[]::text[], null," in sql


def test_sql_export_writes_access_requirements_with_audit(dataset):
    sql = export_sql(dataset)
    assert "required_roles, minimum_clearance" in sql
    assert "ACCESS_REQUIREMENTS_ALIGNED" in sql
    assert "'ELEVATED'" in sql


def test_sql_query_text_keeps_accents_and_drops_country_names():
    from rag_enterprise_lab.multinational.sql_engine import sql_query_text

    text = sql_query_text("Quelle est la remise autorisée en Suisse ?", {"suisse"})
    assert "autorisée" in text and "remise" in text
    assert "suisse" not in text and "quelle" not in text


_PG = pytest.mark.skipif(not os.environ.get("RAG_LAB_PG_DSN"),
                         reason="RAG_LAB_PG_DSN absent : pas de PostgreSQL de test")


@pytest.mark.postgres
@_PG
def test_postgres_rbac_abac_and_parity_with_local_engine(dataset, index):
    psycopg = pytest.importorskip("psycopg")
    from rag_enterprise_lab.multinational.sql_engine import SqlGovernedIndex

    dsn = os.environ["RAG_LAB_PG_DSN"]
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute(export_sql(dataset))
        # Second chargement : idempotent, aucun nouvel événement d'alignement.
        before = conn.execute("SELECT count(*) FROM audit_events").fetchone()[0]
        conn.execute(export_sql(dataset))
        assert conn.execute("SELECT count(*) FROM audit_events").fetchone()[0] == before
        query = "marge or distributeur or avenant"
        for user_id, expected in (("NV-FR-WHOLESALE", True), ("NV-FR-WHOLESALE-INTERN", False),
                                  ("NV-FR-WHOLESALE-EXTERNAL", False)):
            user = dataset.user(user_id)
            rows = conn.execute(
                "SELECT document_id FROM search_governed_chunks(%s, %s, %s, %s, %s, NULL, 5)",
                (query, user.groups, user.scoped_roles, user.clearance.value, ["FR"]),
            ).fetchall()
            assert bool(rows) is expected, user_id
        # Fonction ACL-only : fail closed sur les avenants, même pour un KAM.
        kam = dataset.user("NV-FR-WHOLESALE")
        rows = conn.execute(
            "SELECT document_id FROM search_authorized_chunks_in_scope(%s, %s, %s, NULL, 5)",
            (query, kam.groups, ["FR"]),
        ).fetchall()
        assert rows == []

    sql = SqlGovernedIndex(dataset, dsn)
    questions = [VIP, VIP_CH, MARGIN, "Quel est le plafond de paiement en espèces ?"]
    for user in dataset.users:
        for question in questions:
            local, remote = index.ask(user, question), sql.ask(user, question)
            assert local.outcome is remote.outcome, (user.user_id, question)
            # Même document en tête pour les profils pays. Pour un profil sans pays
            # (audit), deux chartes peu pertinentes peuvent être à égalité : BM25 et
            # ts_rank les départagent différemment, sans enjeu de sécurité.
            if user.country_code:
                assert local.context_document_ids[:1] == remote.context_document_ids[:1]
            for doc in remote.sources:
                assert index.access_decision(user, doc).allowed


@pytest.mark.postgres
@_PG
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
