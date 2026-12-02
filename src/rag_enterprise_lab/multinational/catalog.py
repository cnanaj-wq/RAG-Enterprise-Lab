"""Référentiel du lab multi-pays : pays, zones, business units et groupes d'accès.

Toutes les données sont fictives. Les groupes suivent la même convention que
le reste du lab (préfixe ``RAG_``) afin de pouvoir être portés tels quels dans
la table ``document_acl`` du chemin SQL.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel

MAISON_NAME = "Maison Nova"
CORPORATE_EMAIL_DOMAIN = "maison-nova.example"


class Zone(StrEnum):
    EMEA = "EMEA"
    AMERICAS = "AMERICAS"
    APAC = "APAC"


class BusinessUnit(StrEnum):
    RETAIL = "RETAIL"
    WHOLESALE = "WHOLESALE"
    ECOMMERCE = "ECOMMERCE"
    TRAVEL_RETAIL = "TRAVEL_RETAIL"


BU_LABELS: dict[BusinessUnit, str] = {
    BusinessUnit.RETAIL: "Boutiques (Retail)",
    BusinessUnit.WHOLESALE: "Distribution (Wholesale)",
    BusinessUnit.ECOMMERCE: "E-commerce",
    BusinessUnit.TRAVEL_RETAIL: "Travel Retail",
}


class Country(BaseModel):
    code: str
    name: str
    zone: Zone
    # Préposition + nom (« en France », « au Japon ») pour un texte correct.
    in_name: str
    currency: str
    # Facteur d'échelle approximatif vs EUR pour générer des montants réalistes.
    fx: float
    language: str
    business_units: tuple[BusinessUnit, ...]
    # Alias utilisés pour détecter qu'une question vise explicitement ce pays.
    aliases: tuple[str, ...]


_ALL_BU = (
    BusinessUnit.RETAIL,
    BusinessUnit.WHOLESALE,
    BusinessUnit.ECOMMERCE,
    BusinessUnit.TRAVEL_RETAIL,
)

COUNTRIES: tuple[Country, ...] = (
    Country(code="FR", name="France", in_name="en France", fx=1, zone=Zone.EMEA, currency="EUR", language="fr",
            business_units=_ALL_BU, aliases=("france", "francais", "francaise")),
    Country(code="CH", name="Suisse", in_name="en Suisse", fx=1, zone=Zone.EMEA, currency="CHF", language="fr",
            business_units=(BusinessUnit.RETAIL, BusinessUnit.WHOLESALE),
            aliases=("suisse", "switzerland", "helvetique")),
    Country(code="DE", name="Allemagne", in_name="en Allemagne", fx=1, zone=Zone.EMEA, currency="EUR", language="de",
            business_units=(BusinessUnit.RETAIL, BusinessUnit.WHOLESALE,
                            BusinessUnit.ECOMMERCE),
            aliases=("allemagne", "germany", "allemand", "allemande")),
    Country(code="IT", name="Italie", in_name="en Italie", fx=1, zone=Zone.EMEA, currency="EUR", language="it",
            business_units=(BusinessUnit.RETAIL, BusinessUnit.WHOLESALE,
                            BusinessUnit.ECOMMERCE),
            aliases=("italie", "italy", "italien", "italienne")),
    Country(code="BE", name="Belgique", in_name="en Belgique", fx=1, zone=Zone.EMEA, currency="EUR", language="fr",
            business_units=(BusinessUnit.RETAIL, BusinessUnit.WHOLESALE),
            aliases=("belgique", "belgium", "belge")),
    Country(code="ES", name="Espagne", in_name="en Espagne", fx=1, zone=Zone.EMEA, currency="EUR", language="es",
            business_units=(BusinessUnit.RETAIL, BusinessUnit.WHOLESALE),
            aliases=("espagne", "spain", "espagnol", "espagnole")),
    Country(code="GB", name="Royaume-Uni", in_name="au Royaume-Uni", fx=1, zone=Zone.EMEA, currency="GBP", language="en",
            business_units=(BusinessUnit.RETAIL, BusinessUnit.WHOLESALE,
                            BusinessUnit.ECOMMERCE),
            aliases=("royaume-uni", "royaume uni", "uk", "angleterre", "britannique")),
    Country(code="AE", name="Émirats arabes unis", in_name="aux Émirats arabes unis", fx=4, zone=Zone.EMEA, currency="AED",
            language="en",
            business_units=(BusinessUnit.RETAIL, BusinessUnit.TRAVEL_RETAIL),
            aliases=("emirats arabes unis", "emirats", "dubai", "uae")),
    Country(code="US", name="États-Unis", in_name="aux États-Unis", fx=1, zone=Zone.AMERICAS, currency="USD", language="en",
            business_units=_ALL_BU, aliases=("etats-unis", "etats unis", "usa", "americain")),
    Country(code="BR", name="Brésil", in_name="au Brésil", fx=5, zone=Zone.AMERICAS, currency="BRL", language="pt",
            business_units=(BusinessUnit.RETAIL, BusinessUnit.WHOLESALE),
            aliases=("bresil", "brazil", "bresilien")),
    Country(code="JP", name="Japon", in_name="au Japon", fx=150, zone=Zone.APAC, currency="JPY", language="ja",
            business_units=(BusinessUnit.RETAIL, BusinessUnit.WHOLESALE,
                            BusinessUnit.TRAVEL_RETAIL),
            aliases=("japon", "japan", "japonais", "japonaise")),
    Country(code="CN", name="Chine", in_name="en Chine", fx=7, zone=Zone.APAC, currency="CNY", language="zh",
            business_units=_ALL_BU, aliases=("chine", "china", "chinois", "chinoise")),
    Country(code="SG", name="Singapour", in_name="à Singapour", fx=1.5, zone=Zone.APAC, currency="SGD", language="en",
            business_units=(BusinessUnit.RETAIL, BusinessUnit.TRAVEL_RETAIL),
            aliases=("singapour", "singapore")),
    Country(code="KR", name="Corée du Sud", in_name="en Corée du Sud", fx=1400, zone=Zone.APAC, currency="KRW", language="ko",
            business_units=(BusinessUnit.RETAIL, BusinessUnit.ECOMMERCE,
                            BusinessUnit.TRAVEL_RETAIL),
            aliases=("coree", "korea", "coreen", "coreenne")),
)

COUNTRY_BY_CODE: dict[str, Country] = {c.code: c for c in COUNTRIES}

# Volumétrie demandée : FR 22, CH 7, DE 17, IT 11, BE 5.
# Les 9 autres pays reçoivent un volume aléatoire reproductible (graine fixe).
FIXED_DOCUMENT_COUNTS: dict[str, int] = {"FR": 22, "CH": 7, "DE": 17, "IT": 11, "BE": 5}
RANDOM_COUNT_RANGE: tuple[int, int] = (4, 20)

# --- Groupes d'accès -------------------------------------------------------

GROUP_ALL_EMPLOYEES = "RAG_ALL_EMPLOYEES"
GROUP_COMMERCIAL_DIRECTION = "RAG_GROUP_COMMERCIAL_DIRECTION"


def country_group(country_code: str) -> str:
    return f"RAG_COUNTRY_{country_code}"


def country_bu_group(country_code: str, bu: BusinessUnit) -> str:
    return f"RAG_COUNTRY_{country_code}_{bu.value}"


def zone_management_group(zone: Zone) -> str:
    return f"RAG_ZONE_{zone.value}_MANAGEMENT"


def document_acl(country_code: str | None, bu: BusinessUnit | None) -> list[str]:
    """ACL d'un document selon son périmètre.

    - document groupe (``country_code is None``) : tous les collaborateurs ;
    - document pays : collaborateurs du pays + management de zone + direction ;
    - document pays + BU : collaborateurs de la BU dans ce pays + management de
      zone + direction commerciale groupe.

    Les ACL sont une liste de groupes autorisés (sémantique OU), identique à la
    table ``document_acl`` du chemin SQL.
    """
    if country_code is None:
        return [GROUP_ALL_EMPLOYEES]
    country = COUNTRY_BY_CODE[country_code]
    scope = country_group(country_code) if bu is None else country_bu_group(country_code, bu)
    return sorted({scope, zone_management_group(country.zone), GROUP_COMMERCIAL_DIRECTION})


def all_groups() -> list[str]:
    groups = {GROUP_ALL_EMPLOYEES, GROUP_COMMERCIAL_DIRECTION}
    groups.update(zone_management_group(z) for z in Zone)
    for country in COUNTRIES:
        groups.add(country_group(country.code))
        groups.update(country_bu_group(country.code, bu) for bu in country.business_units)
    return sorted(groups)
