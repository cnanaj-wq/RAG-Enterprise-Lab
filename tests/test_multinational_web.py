"""Interface web du lab multi-pays : l'API ne fait que relayer le moteur gouverné."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from rag_enterprise_lab.multinational.web import create_app

MARGIN = "Quelle est la marge distributeur prévue par l'avenant ?"
VIP = "Quelle est la remise maximale autorisée pour un client VIP ?"


@pytest.fixture(scope="module")
def client():
    return TestClient(create_app())


def test_portal_and_lab_pages(client):
    portal = client.get("/").text
    assert "Mes labs" in portal and 'demo: "/maison-nova/"' in portal
    for theme in ("IA & IA générative", "Data Engineering", "Pilotage & performance"):
        assert theme in portal
    for lab in ("spotfire-qlik", "sales-data", "qlik-airflow", "churn", "hermes-brief-bi",
                "hermes-squad", "ai-ops-investigator", "bi-agent-investigator", "immo-agent",
                "qlik-reload-monitor", "bi-migration-framework", "veloriax"):
        assert f'id: "{lab}"' in portal
    lab = client.get("/maison-nova/")
    assert lab.status_code == 200 and "Journal d'audit" in lab.text
    redirect = client.get("/maison-nova", follow_redirects=False)
    assert redirect.status_code in (301, 302, 307, 308)
    assert redirect.headers["location"] == "/maison-nova/"


def test_home_page_and_meta(client):
    meta = client.get("/api/meta").json()
    assert meta["engines"] == ["local"]
    assert meta["countries"] == 14 and meta["documents"] == 165


def test_profiles_feature_switzerland_plus_seven_countries(client):
    data = client.get("/api/profiles").json()
    assert data["featured"]["country_code"] == "CH"
    countries = {p["country_code"] for p in data["countries"]}
    assert len(data["countries"]) == 7 and "CH" not in countries and len(countries) == 7
    assert {p["user_id"] for p in data["controls"]} >= {
        "NV-FR-WHOLESALE-INTERN", "NV-FR-WHOLESALE-EXTERNAL"}
    assert data["auditor"]["roles"] == ["AUDITOR"]


def test_ask_swiss_user_gets_swiss_policy_with_timing(client):
    r = client.post("/api/ask", json={"user_id": "NV-CH-RETAIL", "question": VIP}).json()
    assert r["allowed"] and r["label"] == "Accès autorisé"
    assert r["sources"][0]["document_id"].startswith("MN-CH-")
    assert r["elapsed_ms"] >= 0


@pytest.mark.parametrize("user_id, allowed, reason", [
    ("NV-FR-WHOLESALE", True, None),
    ("NV-FR-WHOLESALE-INTERN", False, "RBAC_ROLE_MISSING"),
    ("NV-FR-WHOLESALE-EXTERNAL", False, "ABAC_CLEARANCE_INSUFFICIENT"),
])
def test_ask_shows_access_and_clearance_outcome(client, user_id, allowed, reason):
    r = client.post("/api/ask", json={"user_id": user_id, "question": MARGIN}).json()
    assert r["allowed"] is allowed
    if not allowed:
        assert r["label"] == "Accès refusé"
        assert r["context_document_ids"] == [] and r["sources"] == []
        assert reason in r["denied_after_acl"]


def test_compare_covers_all_displayed_profiles(client):
    data = client.post("/api/compare", json={"question": MARGIN}).json()
    assert len(data["rows"]) == 14
    allowed = {row["profile"]["user_id"] for row in data["rows"] if row["allowed"]}
    # Marc Lapaul (KAM @ FR) lit l'avenant de son pays principal, la France.
    assert allowed == {"NV-FR-WHOLESALE", "NV-FR-CH-DUAL"}


def test_unknown_profile_and_engine_are_rejected(client):
    assert client.post("/api/ask", json={"user_id": "X", "question": VIP}).status_code == 404
    bad = client.post("/api/ask", json={"user_id": "NV-CH-RETAIL", "question": VIP,
                                        "engine": "postgresql"})
    assert bad.status_code == 400


# --- Journal d'audit ----------------------------------------------------------

import os  # noqa: E402

from rag_enterprise_lab.multinational.audit import (  # noqa: E402
    AuditUnavailableError,
    MemoryAuditLog,
)


def _fresh_client(audit=None):
    return TestClient(create_app(audit_log=audit or MemoryAuditLog()))


def test_every_answer_is_journaled_before_delivery():
    audit = MemoryAuditLog()
    client = _fresh_client(audit)
    r = client.post("/api/ask", json={"user_id": "NV-FR-WHOLESALE-INTERN",
                                      "question": MARGIN}).json()
    events = audit.recent()
    assert len(events) == 1
    event = events[0]
    assert event.request_id == r["request_id"]
    assert event.actor_id == "NV-FR-WHOLESALE-INTERN"
    assert event.outcome == "RESTRICTED"
    assert event.denied_after_acl == {"RBAC_ROLE_MISSING": 4}
    assert event.source_ids == [] and event.context_document_ids == []


def test_journal_never_stores_document_content():
    audit = MemoryAuditLog()
    client = _fresh_client(audit)
    r = client.post("/api/ask", json={"user_id": "NV-FR-WHOLESALE", "question": MARGIN}).json()
    assert r["allowed"]
    serialized = str(audit.recent()[0])
    assert "25 %" not in serialized and "Atelier Saphir" not in serialized
    assert "MN-FR-0003" in serialized


def test_journal_reading_is_restricted_to_auditors():
    client = _fresh_client()
    client.post("/api/ask", json={"user_id": "NV-CH-RETAIL", "question": VIP})
    for viewer in ("NV-CH-RETAIL", "NV-GROUP-DIRECTION", "NV-ZONE-EMEA"):
        denied = client.get("/api/audit", params={"viewer": viewer})
        assert denied.status_code == 403
        assert "restreinte" in denied.json()["detail"]
    ok = client.get("/api/audit", params={"viewer": "NV-GROUP-AUDIT"}).json()
    assert ok["summary"]["total"] == 1 and ok["events"][0]["actor_id"] == "NV-CH-RETAIL"


def test_journal_filters_and_compare_batch():
    client = _fresh_client()
    data = client.post("/api/compare", json={"question": MARGIN}).json()
    journal = client.get("/api/audit", params={"viewer": "NV-GROUP-AUDIT"}).json()
    assert journal["summary"]["total"] == 14
    assert {e["batch_id"] for e in journal["events"]} == {data["batch_id"]}
    refused = client.get("/api/audit", params={"viewer": "NV-GROUP-AUDIT",
                                               "outcome": "RESTRICTED"}).json()
    assert refused["summary"]["outcomes"] == {"RESTRICTED": 10}
    one = client.get("/api/audit", params={"viewer": "NV-GROUP-AUDIT",
                                           "actor_id": "NV-FR-WHOLESALE"}).json()
    assert [e["outcome"] for e in one["events"]] == ["ANSWERED"]


class _BrokenAudit(MemoryAuditLog):
    def record(self, event):
        raise AuditUnavailableError("disque plein")


def test_no_answer_without_audit_trace():
    client = _fresh_client(_BrokenAudit())
    r = client.post("/api/ask", json={"user_id": "NV-CH-RETAIL", "question": VIP})
    assert r.status_code == 503
    assert "réponse non délivrée" in r.json()["detail"]
    assert "10 %" not in r.text


def test_auditor_has_no_contract_access():
    client = _fresh_client()
    r = client.post("/api/ask", json={"user_id": "NV-GROUP-AUDIT",
                                      "question": "Quelle est la marge distributeur en France ?"})
    assert r.json()["allowed"] is False


@pytest.mark.postgres
@pytest.mark.skipif(not os.environ.get("RAG_LAB_PG_DSN"),
                    reason="RAG_LAB_PG_DSN absent : pas de PostgreSQL de test")
def test_postgres_audit_log_roundtrip():
    from rag_enterprise_lab.multinational.audit import PostgresAuditLog

    audit = PostgresAuditLog(os.environ["RAG_LAB_PG_DSN"])
    client = TestClient(create_app(dsn=os.environ["RAG_LAB_PG_DSN"], audit_log=audit))
    r = client.post("/api/ask", json={"user_id": "NV-FR-WHOLESALE-EXTERNAL",
                                      "question": MARGIN, "engine": "postgresql"}).json()
    events = audit.recent(5, actor_id="NV-FR-WHOLESALE-EXTERNAL")
    assert events[0].request_id == r["request_id"]
    assert events[0].denied_after_acl == {"ABAC_CLEARANCE_INSUFFICIENT": 4}


# --- Démo publique (Cloud Run) -------------------------------------------------

SESSION_A = "aaaaaaaaaaaaaaaaaaaa"
SESSION_B = "bbbbbbbbbbbbbbbbbbbb"


def _public_client(rate=100):
    return TestClient(create_app(public_demo=True, rate_per_minute=rate))


def test_public_demo_requires_a_session_and_uses_local_engine_only():
    client = _public_client()
    assert client.get("/api/meta").json()["engines"] == ["local"]
    r = client.post("/api/ask", json={"user_id": "NV-CH-RETAIL", "question": VIP})
    assert r.status_code == 400


def test_public_demo_journal_is_isolated_per_visitor():
    client = _public_client()
    client.post("/api/ask", json={"user_id": "NV-CH-RETAIL", "question": VIP},
                headers={"X-Demo-Session": SESSION_A})
    client.post("/api/ask", json={"user_id": "NV-FR-RETAIL", "question": VIP},
                headers={"X-Demo-Session": SESSION_B})
    journal = client.get("/api/audit", params={"viewer": "NV-GROUP-AUDIT"},
                         headers={"X-Demo-Session": SESSION_A}).json()
    assert journal["public_demo"] is True
    assert [e["actor_id"] for e in journal["events"]] == ["NV-CH-RETAIL"]


def test_public_demo_keeps_access_control_on_the_journal():
    client = _public_client()
    r = client.get("/api/audit", params={"viewer": "NV-CH-RETAIL"},
                   headers={"X-Demo-Session": SESSION_A})
    assert r.status_code == 403


def test_public_demo_rate_limit():
    client = _public_client(rate=3)
    codes = [client.post("/api/ask", json={"user_id": "NV-CH-RETAIL", "question": VIP},
                         headers={"X-Demo-Session": SESSION_A}).status_code
             for _ in range(4)]
    assert codes == [200, 200, 200, 429]


def test_public_demo_ignores_database_dsn():
    app = create_app(dsn="postgresql://ignore.invalid/db", public_demo=True)
    assert TestClient(app).get("/api/meta").json()["audit_backend"] == "memory"
