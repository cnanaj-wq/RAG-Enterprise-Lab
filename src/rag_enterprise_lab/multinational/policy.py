"""Politique RBAC / ABAC du lab multi-pays.

Trois étages déterministes, évalués dans cet ordre par
``security.authorization.decide`` (deny-by-default, fail closed) :

1. ACL   : le groupe de l'utilisateur (pays, BU, zone) est-il autorisé ?
2. RBAC  : son rôle est-il autorisé pour ce type de document ?
3. ABAC  : son niveau d'habilitation atteint-il le minimum du document ?

Seuls les documents contractuels confidentiels portent des exigences RBAC/ABAC ;
les autres restent régis par l'ACL seule. Aucune décision n'est déléguée à un LLM.
"""

from __future__ import annotations

from enum import StrEnum

from rag_enterprise_lab.domain.organization import Clearance


class LabRole(StrEnum):
    SALES_ADVISOR = "SALES_ADVISOR"
    KEY_ACCOUNT_MANAGER = "KEY_ACCOUNT_MANAGER"
    ECOMMERCE_MANAGER = "ECOMMERCE_MANAGER"
    TRAVEL_RETAIL_MANAGER = "TRAVEL_RETAIL_MANAGER"
    COUNTRY_MANAGER = "COUNTRY_MANAGER"
    ZONE_DIRECTOR = "ZONE_DIRECTOR"
    GROUP_DIRECTOR = "GROUP_DIRECTOR"
    INTERN = "INTERN"
    # Lecture du journal d'audit. Ne donne accès à aucun document.
    AUDITOR = "AUDITOR"


# Rôles autorisés à lire le journal des requêtes (qui a demandé quoi).
AUDIT_READER_ROLES: frozenset[str] = frozenset({LabRole.AUDITOR.value})


# Rôles habilités à lire les engagements contractuels avec les distributeurs.
CONTRACT_ROLES: tuple[LabRole, ...] = (
    LabRole.KEY_ACCOUNT_MANAGER,
    LabRole.COUNTRY_MANAGER,
    LabRole.ZONE_DIRECTOR,
    LabRole.GROUP_DIRECTOR,
)

# Exigences par type documentaire (clé = valeur de DocType).
# Type absent du dictionnaire = ACL seule.
DOCUMENT_POLICIES: dict[str, tuple[tuple[LabRole, ...], Clearance]] = {
    "AVENANT_CONTRAT_DISTRIBUTION": (CONTRACT_ROLES, Clearance.ELEVATED),
    "ACCORD_CONCESSION": (CONTRACT_ROLES, Clearance.ELEVATED),
}


# --- Rôles rattachés à un périmètre -----------------------------------------
#
# Un rôle n'est valable que sur son périmètre : un pays (« FR »), une zone
# (« EMEA ») ou le groupe entier (« GROUP »). Sans cela, une personne Key Account
# Manager en France et simple conseiller en Suisse lirait les contrats suisses
# (combinaison de droits que personne n'a voulu accorder).

GROUP_SCOPE = "GROUP"
SCOPE_SEPARATOR = "@"


def scope_covers(scope: str, country_code: str | None, zone: str | None) -> bool:
    """Le périmètre d'un rôle couvre-t-il un document de ce pays / cette zone ?

    Un document groupe (sans pays) n'est couvert que par un rôle de périmètre GROUP.
    """
    if scope == GROUP_SCOPE:
        return True
    if country_code is None:
        return False
    return scope == country_code or (zone is not None and scope == zone)


def scoped_token(role: str, scope: str) -> str:
    return f"{role}{SCOPE_SEPARATOR}{scope}"


def document_requirements(doc_type: str) -> tuple[list[str], Clearance | None]:
    """Rôles requis (un parmi la liste) et habilitation minimale d'un type de document."""
    policy = DOCUMENT_POLICIES.get(doc_type)
    if policy is None:
        return [], None
    roles, clearance = policy
    return sorted(r.value for r in roles), clearance
