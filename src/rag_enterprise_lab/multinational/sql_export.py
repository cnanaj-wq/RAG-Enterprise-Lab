"""Export SQL du lab multi-pays vers le schéma Phase 4 (+ migration 0003).

Attention : le chemin SQL applique l'ACL (pays/BU) avant le ranking, mais PAS
encore RBAC/ABAC. Les exigences de rôle et d'habilitation sont exportées dans
``metadata`` pour traçabilité ; seul le moteur local les applique aujourd'hui.

Le script produit est idempotent (``ON CONFLICT DO NOTHING``) et ne supprime
aucune donnée. Les embeddings ne sont pas calculés ici : le chemin SQL reste
utilisable en lexical seul, et ``scripts/embed_phase4_chunks.py`` peut les
compléter si une clé OpenAI est configurée.
"""

from __future__ import annotations

import hashlib
import json

from rag_enterprise_lab.multinational.generator import DocStatus, LabDataset, LabDocument

SOURCE_SYSTEM = "SYNTHETIC_MULTINATIONAL_LAB"
OWNER = "NV-GROUP-DIRECTION"


def _q(value: str | None) -> str:
    if value is None:
        return "NULL"
    return "'" + value.replace("'", "''") + "'"


def _authority(doc: LabDocument) -> str:
    if doc.status is DocStatus.SUPERSEDED:
        return "SUPERSEDED"
    if doc.status is DocStatus.SIGNED:
        return "SIGNED_AMENDMENT"
    return "APPROVED_POLICY"


def _checksum(doc: LabDocument) -> str:
    payload = json.dumps([s.model_dump() for s in doc.sections], ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def export_sql(dataset: LabDataset) -> str:
    lines = ["BEGIN;"]
    for doc in dataset.documents:
        metadata = json.dumps(
            {"lab": "multinational", "zone": doc.zone.value if doc.zone else None,
             "facts": doc.facts, "logical_id": doc.logical_id,
             # Trace uniquement : le chemin SQL n'applique pas encore RBAC/ABAC.
             "required_roles": doc.required_roles,
             "minimum_clearance": doc.minimum_clearance.value if doc.minimum_clearance
             else None},
            ensure_ascii=False,
        )
        lines.append(
            "INSERT INTO documents (logical_document_id) VALUES "
            f"({_q(doc.logical_id)}) ON CONFLICT (logical_document_id) DO NOTHING;"
        )
        lines.append(
            "INSERT INTO document_versions (document_id, logical_document_id, title, "
            "document_type, domain, source_system, owner_employee_id, classification, "
            "version_label, status, authority_level, valid_from, created_at, "
            "supersedes_document_id, retention_policy, checksum, raw_object_key, "
            "country_code, business_unit, metadata) "
            f"SELECT {_q(doc.document_id)}, d.id, {_q(doc.title)}, "
            f"{_q(doc.document_type.value)}, 'COMMERCIAL', {_q(SOURCE_SYSTEM)}, {_q(OWNER)}, "
            f"{_q(doc.classification)}, {_q(doc.version_label)}, {_q(doc.status.value)}, "
            f"{_q(_authority(doc))}, DATE {_q(doc.valid_from.isoformat())}, "
            f"TIMESTAMPTZ {_q(doc.valid_from.isoformat() + 'T00:00:00Z')}, "
            f"{_q(doc.supersedes)}, 'COMMERCIAL_10Y', {_q(_checksum(doc))}, "
            f"{_q('multinational/raw/' + (doc.country_code or 'GROUP') + '/' + doc.pdf_filename)}, "
            f"{_q(doc.country_code)}, "
            f"{_q(doc.business_unit.value if doc.business_unit else None)}, "
            f"{_q(metadata)}::jsonb "
            f"FROM documents d WHERE d.logical_document_id = {_q(doc.logical_id)} "
            "ON CONFLICT (document_id) DO NOTHING;"
        )
        for group in doc.allowed_groups:
            lines.append(
                "INSERT INTO document_acl (document_version_id, group_name) "
                f"SELECT id, {_q(group)} FROM document_versions "
                f"WHERE document_id = {_q(doc.document_id)} ON CONFLICT DO NOTHING;"
            )
        for ordinal, section in enumerate(doc.sections):
            content = f"{doc.title}. {section.heading}. {section.body}"
            lines.append(
                "INSERT INTO chunks (document_version_id, ordinal, page_number, section_path, "
                "content) "
                f"SELECT id, {ordinal}, 1, ARRAY[{_q(section.heading)}], {_q(content)} "
                f"FROM document_versions WHERE document_id = {_q(doc.document_id)} "
                "ON CONFLICT (document_version_id, ordinal) DO NOTHING;"
            )
    lines.append("COMMIT;")
    return "\n".join(lines) + "\n"
