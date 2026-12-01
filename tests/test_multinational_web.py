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


def test_home_page_and_meta(client):
    assert "Maison Nova" in client.get("/").text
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
    assert len(data["rows"]) == 13
    allowed = {row["profile"]["user_id"] for row in data["rows"] if row["allowed"]}
    assert allowed == {"NV-FR-WHOLESALE"}


def test_unknown_profile_and_engine_are_rejected(client):
    assert client.post("/api/ask", json={"user_id": "X", "question": VIP}).status_code == 404
    bad = client.post("/api/ask", json={"user_id": "NV-CH-RETAIL", "question": VIP,
                                        "engine": "postgresql"})
    assert bad.status_code == 400
