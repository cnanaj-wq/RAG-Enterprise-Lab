"""Générateur reproductible du corpus et des identités du lab multi-pays.

Même graine => même manifeste, mêmes valeurs métier, mêmes ACL, mêmes users.
Aucune donnée réelle : noms, partenaires et valeurs sont synthétiques.
"""

from __future__ import annotations

import random
from datetime import date
from enum import StrEnum

from pydantic import BaseModel, Field, model_validator

from rag_enterprise_lab.domain.organization import Clearance
from rag_enterprise_lab.multinational.catalog import (
    BU_LABELS,
    COUNTRIES,
    COUNTRY_BY_CODE,
    CORPORATE_EMAIL_DOMAIN,
    FIXED_DOCUMENT_COUNTS,
    GROUP_ALL_EMPLOYEES,
    GROUP_COMMERCIAL_DIRECTION,
    MAISON_NAME,
    RANDOM_COUNT_RANGE,
    BusinessUnit,
    Country,
    Zone,
    country_bu_group,
    country_group,
    document_acl,
    zone_management_group,
)
from rag_enterprise_lab.multinational.policy import (
    GROUP_SCOPE,
    LabRole,
    document_requirements,
    scope_covers,
    scoped_token,
)

DEFAULT_SEED = 2026


class DocType(StrEnum):
    POLITIQUE_COMMERCIALE = "POLITIQUE_COMMERCIALE"
    GRILLE_TARIFAIRE = "GRILLE_TARIFAIRE"
    AVENANT_CONTRAT_DISTRIBUTION = "AVENANT_CONTRAT_DISTRIBUTION"
    CONDITIONS_GENERALES_VENTE = "CONDITIONS_GENERALES_VENTE"
    POLITIQUE_RETOURS = "POLITIQUE_RETOURS"
    PROCEDURE_CLIENTELING_VIP = "PROCEDURE_CLIENTELING_VIP"
    ACCORD_CONCESSION = "ACCORD_CONCESSION"
    NOTE_CONFORMITE_LOCALE = "NOTE_CONFORMITE_LOCALE"
    POLITIQUE_TRAVEL_RETAIL = "POLITIQUE_TRAVEL_RETAIL"
    CHARTE_GROUPE = "CHARTE_GROUPE"


class DocStatus(StrEnum):
    APPROVED = "APPROVED"
    SIGNED = "SIGNED"
    SUPERSEDED = "SUPERSEDED"


class Section(BaseModel):
    heading: str
    body: str


class LabDocument(BaseModel):
    document_id: str
    logical_id: str
    country_code: str | None
    zone: Zone | None
    business_unit: BusinessUnit | None
    document_type: DocType
    title: str
    version_label: str
    status: DocStatus
    valid_from: date
    classification: str
    allowed_groups: list[str]
    # RBAC : un des rôles listés est requis (liste vide = pas d'exigence de rôle).
    required_roles: list[str] = Field(default_factory=list)
    # ABAC : habilitation minimale (None = pas d'exigence).
    minimum_clearance: Clearance | None = None
    supersedes: str | None = None
    facts: dict[str, str] = Field(default_factory=dict)
    sections: list[Section]

    @property
    def pdf_filename(self) -> str:
        return f"{self.document_id}.pdf"


class RoleAssignment(BaseModel):
    """Un rôle valable sur un périmètre : pays, zone ou GROUP."""

    role: str
    scope: str


class LabUser(BaseModel):
    user_id: str
    display_name: str
    email: str
    job_title: str
    country_code: str | None
    zone: Zone | None
    business_unit: BusinessUnit | None
    groups: list[str]
    roles: list[str] = Field(default_factory=list)
    # RBAC : rôles rattachés à un périmètre. Si absent, chaque rôle est rattaché
    # au périmètre naturel du profil (pays, sinon zone, sinon groupe).
    role_assignments: list[RoleAssignment] = Field(default_factory=list)
    clearance: Clearance = Clearance.STANDARD
    employment_type: str = "CDI"

    @model_validator(mode="after")
    def _default_role_scopes(self) -> LabUser:
        if not self.role_assignments:
            scope = self.country_code or (self.zone.value if self.zone else GROUP_SCOPE)
            self.role_assignments = [RoleAssignment(role=r, scope=scope) for r in self.roles]
        return self

    def roles_for(self, country_code: str | None, zone: str | None) -> list[str]:
        """Rôles effectifs pour un document de ce pays / cette zone."""
        return sorted({a.role for a in self.role_assignments
                       if scope_covers(a.scope, country_code, zone)})

    @property
    def scoped_roles(self) -> list[str]:
        return [scoped_token(a.role, a.scope) for a in self.role_assignments]


class LabDataset(BaseModel):
    seed: int
    maison: str
    documents: list[LabDocument]
    users: list[LabUser]

    def documents_for_country(self, code: str) -> list[LabDocument]:
        return [d for d in self.documents if d.country_code == code]

    def user(self, user_id: str) -> LabUser:
        for user in self.users:
            if user.user_id == user_id:
                return user
        raise KeyError(user_id)


# --- Banques de noms fictifs par pays --------------------------------------

_NAMES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "FR": (("Claire", "Hugo", "Margaux", "Theo"), ("Lemaire", "Garnier", "Roussel", "Vasseur")),
    "CH": (("Marc", "Lea", "Nils", "Anouk"), ("Favre", "Rochat", "Imhof", "Baumann")),
    "DE": (("Jonas", "Lena", "Felix", "Mia"), ("Krause", "Vogel", "Hartmann", "Brandt")),
    "IT": (("Giulia", "Matteo", "Chiara", "Luca"), ("Ferri", "Galli", "Moretti", "Conti")),
    "BE": (("Lucas", "Emma", "Arthur", "Louise"), ("Peeters", "Janssens", "Maes", "Claes")),
    "ES": (("Lucia", "Pablo", "Carmen", "Diego"), ("Navarro", "Ortega", "Ruiz", "Molina")),
    "GB": (("Oliver", "Amelia", "Harry", "Isla"), ("Hughes", "Turner", "Walsh", "Barker")),
    "AE": (("Omar", "Layla", "Yousef", "Mariam"), ("Haddad", "Nasser", "Saleh", "Khalil")),
    "US": (("Ethan", "Ava", "Noah", "Harper"), ("Brooks", "Reed", "Coleman", "Hayes")),
    "BR": (("Rafael", "Beatriz", "Thiago", "Larissa"), ("Pereira", "Rocha", "Teixeira", "Lima")),
    "JP": (("Haruto", "Yui", "Sota", "Aoi"), ("Tanaka", "Sato", "Kobayashi", "Yamada")),
    "CN": (("Wei", "Lin", "Jun", "Mei"), ("Zhang", "Chen", "Liu", "Zhao")),
    "SG": (("Ryan", "Chloe", "Darren", "Shu"), ("Tan", "Lim", "Ong", "Goh")),
    "KR": (("Minjun", "Seoyeon", "Jiho", "Haeun"), ("Kim", "Park", "Choi", "Jung")),
}
_HQ_NAMES = (("Helene", "Victor", "Sarah", "Antoine"), ("Delaunay", "Morel", "Benoit", "Carre"))

_PARTNERS = (
    "Galeries Orion", "Maison Belvedere", "Atelier Saphir", "Grands Magasins Astra",
    "Boutiques Meridien", "Concept Store Lys", "Duty Free Horizon", "Comptoir Ambre",
)

_BU_ROLES: dict[BusinessUnit, LabRole] = {
    BusinessUnit.RETAIL: LabRole.SALES_ADVISOR,
    BusinessUnit.WHOLESALE: LabRole.KEY_ACCOUNT_MANAGER,
    BusinessUnit.ECOMMERCE: LabRole.ECOMMERCE_MANAGER,
    BusinessUnit.TRAVEL_RETAIL: LabRole.TRAVEL_RETAIL_MANAGER,
}

_JOB_TITLES: dict[BusinessUnit, str] = {
    BusinessUnit.RETAIL: "Conseiller·e de vente boutique",
    BusinessUnit.WHOLESALE: "Key Account Manager distribution",
    BusinessUnit.ECOMMERCE: "Responsable e-commerce",
    BusinessUnit.TRAVEL_RETAIL: "Responsable Travel Retail",
}

# Types documentaires secondaires et BU compatibles (None = document pays).
_SECONDARY_TYPES: tuple[tuple[DocType, BusinessUnit | None], ...] = (
    (DocType.GRILLE_TARIFAIRE, BusinessUnit.RETAIL),
    (DocType.GRILLE_TARIFAIRE, BusinessUnit.WHOLESALE),
    (DocType.GRILLE_TARIFAIRE, BusinessUnit.ECOMMERCE),
    (DocType.AVENANT_CONTRAT_DISTRIBUTION, BusinessUnit.WHOLESALE),
    (DocType.CONDITIONS_GENERALES_VENTE, None),
    (DocType.CONDITIONS_GENERALES_VENTE, BusinessUnit.ECOMMERCE),
    (DocType.POLITIQUE_RETOURS, BusinessUnit.RETAIL),
    (DocType.PROCEDURE_CLIENTELING_VIP, BusinessUnit.RETAIL),
    (DocType.ACCORD_CONCESSION, BusinessUnit.WHOLESALE),
    (DocType.NOTE_CONFORMITE_LOCALE, None),
    (DocType.POLITIQUE_TRAVEL_RETAIL, BusinessUnit.TRAVEL_RETAIL),
)

_TYPE_LABELS: dict[DocType, str] = {
    DocType.POLITIQUE_COMMERCIALE: "Politique commerciale",
    DocType.GRILLE_TARIFAIRE: "Grille tarifaire",
    DocType.AVENANT_CONTRAT_DISTRIBUTION: "Avenant au contrat de distribution",
    DocType.CONDITIONS_GENERALES_VENTE: "Conditions générales de vente",
    DocType.POLITIQUE_RETOURS: "Politique de retours et échanges",
    DocType.PROCEDURE_CLIENTELING_VIP: "Procédure clienteling clients VIP",
    DocType.ACCORD_CONCESSION: "Accord de concession grand magasin",
    DocType.NOTE_CONFORMITE_LOCALE: "Note de conformité locale",
    DocType.POLITIQUE_TRAVEL_RETAIL: "Politique Travel Retail",
    DocType.CHARTE_GROUPE: "Charte groupe",
}


# --- Contenu ---------------------------------------------------------------


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def _amount(country: Country, base_eur: int) -> str:
    """Montant en devise locale, arrondi à deux chiffres significatifs."""
    value = base_eur * country.fx
    magnitude = 10 ** max(len(str(int(value))) - 2, 0)
    rounded = int(round(value / magnitude) * magnitude)
    return f"{rounded:,}".replace(",", " ")


def _scope_sentence(country: Country, bu: BusinessUnit | None) -> str:
    if bu is None:
        return (
            f"Le présent document s'applique à toutes les activités de {MAISON_NAME} "
            f"{country.in_name} (zone {country.zone.value}, devise {country.currency})."
        )
    return (
        f"Le présent document s'applique au canal {BU_LABELS[bu]} de {MAISON_NAME} "
        f"{country.in_name} (zone {country.zone.value}, devise {country.currency})."
    )


def _content(
    rng: random.Random,
    doc_type: DocType,
    country: Country,
    bu: BusinessUnit | None,
    year: int,
    ordinal: int,
) -> tuple[str, dict[str, str], list[Section]]:
    """Retourne (complément de titre, faits métier, sections)."""
    cur = country.currency
    scope = Section(heading="Objet et périmètre", body=_scope_sentence(country, bu))

    if doc_type is DocType.POLITIQUE_COMMERCIALE:
        vip = rng.choice((8, 10, 12, 15, 18, 20))
        staff = rng.choice((20, 25, 30))
        payment = rng.choice((30, 45, 60))
        approver = rng.choice(("Directeur pays", "Directeur commercial zone"))
        facts = {
            "remise_vip_max_pct": str(vip),
            "remise_collaborateur_pct": str(staff),
            "delai_paiement_jours": str(payment),
            "validateur_derogation": approver,
        }
        sections = [
            scope,
            Section(
                heading="Remises clients",
                body=(
                    f"La remise maximale autorisée pour un client VIP {country.in_name} est "
                    f"de {vip} %. Toute remise supérieure à {vip} % pour un client VIP "
                    f"nécessite une dérogation écrite du {approver}. La remise collaborateur "
                    f"est fixée à {staff} %."
                ),
            ),
            Section(
                heading="Conditions de paiement",
                body=(
                    f"Le délai de paiement applicable aux comptes professionnels "
                    f"{country.in_name} est de {payment} jours calendaires à compter de la "
                    f"date de facture, en {cur}."
                ),
            ),
        ]
        return f"{country.name} {year}", facts, sections

    if doc_type is DocType.GRILLE_TARIFAIRE:
        increase = rng.choice(("2,5", "3", "4", "4,5", "5", "6"))
        month = rng.choice(("janvier", "mars", "septembre"))
        facts = {"hausse_tarifaire_pct": increase, "mois_application": month}
        sections = [
            scope,
            Section(
                heading="Évolution tarifaire",
                body=(
                    f"La hausse tarifaire moyenne du canal {BU_LABELS[bu or BusinessUnit.RETAIL]} "
                    f"{country.in_name} est de {increase} %, applicable à partir de "
                    f"{month} {year}. Les prix sont exprimés en {cur} toutes taxes comprises."
                ),
            ),
        ]
        return f"{country.name} {year}", facts, sections

    if doc_type is DocType.AVENANT_CONTRAT_DISTRIBUTION:
        partner = rng.choice(_PARTNERS)
        commission = rng.choice((18, 22, 25, 28, 32))
        minimum = _amount(country, rng.choice((150_000, 250_000, 400_000, 600_000)))
        end_year = year + rng.choice((1, 2, 3))
        facts = {
            "partenaire": partner,
            "numero_avenant": str(ordinal),
            "marge_distributeur_pct": str(commission),
            "minimum_achat": f"{minimum} {cur}",
            "fin_contrat": f"31/12/{end_year}",
        }
        sections = [
            scope,
            Section(
                heading="Modifications contractuelles",
                body=(
                    f"Par le présent avenant n°{ordinal}, la marge distributeur accordée à "
                    f"{partner} {country.in_name} est portée à {commission} %. Le minimum "
                    f"d'achat annuel est fixé à {minimum} {cur}. Le contrat de distribution "
                    f"est prolongé jusqu'au 31/12/{end_year}."
                ),
            ),
            Section(
                heading="Confidentialité",
                body="Les conditions du présent avenant sont strictement confidentielles.",
            ),
        ]
        return f"n°{ordinal} - {partner} ({country.name})", facts, sections

    if doc_type is DocType.CONDITIONS_GENERALES_VENTE:
        returns = rng.choice((14, 30))
        delivery = rng.choice((2, 3, 5, 7))
        facts = {"delai_retractation_jours": str(returns), "delai_livraison_jours": str(delivery)}
        sections = [
            scope,
            Section(
                heading="Livraison et rétractation",
                body=(
                    f"Le délai de livraison standard {country.in_name} est de {delivery} jours "
                    f"ouvrés. Le client dispose d'un délai de rétractation de {returns} jours."
                ),
            ),
        ]
        return f"{country.name} {year}", facts, sections

    if doc_type is DocType.POLITIQUE_RETOURS:
        window = rng.choice((14, 21, 30))
        facts = {"delai_echange_jours": str(window)}
        sections = [
            scope,
            Section(
                heading="Retours et échanges en boutique",
                body=(
                    f"{_cap(country.in_name)}, les articles peuvent être échangés en boutique "
                    f"dans un délai de {window} jours sur présentation du ticket. Aucun "
                    f"remboursement en espèces n'est effectué."
                ),
            ),
        ]
        return f"{country.name} {year}", facts, sections

    if doc_type is DocType.PROCEDURE_CLIENTELING_VIP:
        threshold = _amount(country, rng.choice((10_000, 15_000, 25_000, 50_000)))
        events = rng.choice((2, 3, 4))
        facts = {"seuil_statut_vip": f"{threshold} {cur}", "evenements_prives_an": str(events)}
        sections = [
            scope,
            Section(
                heading="Statut client VIP",
                body=(
                    f"{_cap(country.in_name)}, le statut VIP est attribué à partir de "
                    f"{threshold} {cur} d'achats cumulés sur douze mois. Les clients VIP sont "
                    f"invités à {events} événements privés par an."
                ),
            ),
        ]
        return f"{country.name} {year}", facts, sections

    if doc_type is DocType.ACCORD_CONCESSION:
        partner = rng.choice(_PARTNERS)
        commission = rng.choice((25, 30, 35, 38))
        facts = {"partenaire": partner, "commission_concession_pct": str(commission)}
        sections = [
            scope,
            Section(
                heading="Commission de concession",
                body=(
                    f"La commission de concession versée à {partner} {country.in_name} est de "
                    f"{commission} % du chiffre d'affaires net réalisé sur l'espace "
                    f"{MAISON_NAME}."
                ),
            ),
        ]
        return f"{partner} ({country.name}) {year}", facts, sections

    if doc_type is DocType.NOTE_CONFORMITE_LOCALE:
        cash = _amount(country, rng.choice((1_000, 3_000, 5_000, 10_000)))
        facts = {"plafond_especes": f"{cash} {cur}"}
        sections = [
            scope,
            Section(
                heading="Paiements en espèces",
                body=(
                    f"{_cap(country.in_name)}, tout paiement en espèces supérieur à {cash} {cur} "
                    f"est refusé et doit être signalé au responsable conformité."
                ),
            ),
        ]
        return f"{country.name} {year}", facts, sections

    if doc_type is DocType.POLITIQUE_TRAVEL_RETAIL:
        gap = rng.choice((5, 8, 10, 12))
        facts = {"ecart_prix_duty_free_pct": str(gap)}
        sections = [
            scope,
            Section(
                heading="Écart de prix Travel Retail",
                body=(
                    f"{_cap(country.in_name)}, l'écart de prix maximal entre le Travel Retail "
                    f"et les boutiques est de {gap} %."
                ),
            ),
        ]
        return f"{country.name} {year}", facts, sections

    raise ValueError(f"unsupported doc type {doc_type}")


def _global_documents() -> list[LabDocument]:
    acl = document_acl(None, None)
    return [
        LabDocument(
            document_id="MN-GRP-0001",
            logical_id="MN-GRP-CHARTE-ETHIQUE",
            country_code=None,
            zone=None,
            business_unit=None,
            document_type=DocType.CHARTE_GROUPE,
            title="Charte groupe - Éthique commerciale",
            version_label="v1",
            status=DocStatus.APPROVED,
            valid_from=date(2026, 1, 1),
            classification="INTERNAL",
            allowed_groups=acl,
            facts={"cadeau_max_eur": "150"},
            sections=[
                Section(
                    heading="Cadeaux et avantages",
                    body=(
                        f"Chez {MAISON_NAME}, aucun collaborateur ne peut accepter un cadeau "
                        f"d'une valeur supérieure à 150 EUR d'un client ou d'un partenaire."
                    ),
                )
            ],
        ),
        LabDocument(
            document_id="MN-GRP-0002",
            logical_id="MN-GRP-IA-GENERATIVE",
            country_code=None,
            zone=None,
            business_unit=None,
            document_type=DocType.CHARTE_GROUPE,
            title="Charte groupe - Usage de l'IA générative",
            version_label="v1",
            status=DocStatus.APPROVED,
            valid_from=date(2026, 3, 1),
            classification="INTERNAL",
            allowed_groups=acl,
            facts={"outil_autorise": "GPT interne Maison Nova"},
            sections=[
                Section(
                    heading="Outils autorisés",
                    body=(
                        "L'outil d'IA générative autorisé pour traiter des données clients est "
                        "le GPT interne Maison Nova. Les données clients ne doivent jamais être "
                        "saisies dans un outil d'IA générative public."
                    ),
                )
            ],
        ),
    ]


def document_counts(seed: int = DEFAULT_SEED) -> dict[str, int]:
    rng = random.Random(f"counts-{seed}")
    counts: dict[str, int] = {}
    for country in COUNTRIES:
        if country.code in FIXED_DOCUMENT_COUNTS:
            counts[country.code] = FIXED_DOCUMENT_COUNTS[country.code]
        else:
            counts[country.code] = rng.randint(*RANDOM_COUNT_RANGE)
    return counts


def _country_documents(country: Country, count: int, seed: int) -> list[LabDocument]:
    rng = random.Random(f"docs-{seed}-{country.code}")
    docs: list[LabDocument] = []
    seq = 0

    def make(
        doc_type: DocType,
        bu: BusinessUnit | None,
        year: int,
        status: DocStatus,
        logical_suffix: str,
        ordinal: int = 1,
        supersedes: str | None = None,
        version_label: str = "v1",
    ) -> LabDocument:
        nonlocal seq
        seq += 1
        complement, facts, sections = _content(rng, doc_type, country, bu, year, ordinal)
        confidential = doc_type in (DocType.AVENANT_CONTRAT_DISTRIBUTION, DocType.ACCORD_CONCESSION)
        title = f"{_TYPE_LABELS[doc_type]} {complement}"
        if bu is not None and doc_type is not DocType.AVENANT_CONTRAT_DISTRIBUTION:
            title += f" - {BU_LABELS[bu]}"
        return LabDocument(
            document_id=f"MN-{country.code}-{seq:04d}",
            logical_id=f"MN-{country.code}-{logical_suffix}",
            country_code=country.code,
            zone=country.zone,
            business_unit=bu,
            document_type=doc_type,
            title=title,
            version_label=version_label,
            status=status,
            valid_from=date(year, rng.choice((1, 3, 6, 9)), 1)
            if doc_type is not DocType.POLITIQUE_COMMERCIALE
            else date(year, 1, 1),
            classification="CONFIDENTIAL" if confidential else "INTERNAL",
            allowed_groups=document_acl(country.code, bu),
            required_roles=document_requirements(doc_type.value)[0],
            minimum_clearance=document_requirements(doc_type.value)[1],
            supersedes=supersedes,
            facts=facts,
            sections=sections,
        )

    # 1. Politique commerciale : version précédente (si volume suffisant) + version en vigueur.
    previous_id: str | None = None
    if count >= 10:
        previous = make(DocType.POLITIQUE_COMMERCIALE, None, 2025, DocStatus.SUPERSEDED,
                        "POLCOM", version_label="2025")
        docs.append(previous)
        previous_id = previous.document_id
    docs.append(
        make(DocType.POLITIQUE_COMMERCIALE, None, 2026, DocStatus.APPROVED, "POLCOM",
             supersedes=previous_id, version_label="2026")
    )

    # 2. Un avenant de distribution garanti si le pays a une BU Wholesale.
    avenant_count = 0
    if BusinessUnit.WHOLESALE in country.business_units and len(docs) < count:
        avenant_count += 1
        docs.append(make(DocType.AVENANT_CONTRAT_DISTRIBUTION, BusinessUnit.WHOLESALE,
                         2026, DocStatus.SIGNED, f"AVENANT-{avenant_count}",
                         ordinal=avenant_count))

    # 3. Complément aléatoire parmi les types compatibles avec les BU du pays.
    compatible = [
        (t, bu) for t, bu in _SECONDARY_TYPES if bu is None or bu in country.business_units
    ]
    while len(docs) < count:
        doc_type, bu = rng.choice(compatible)
        year = rng.choice((2025, 2026))
        if doc_type is DocType.AVENANT_CONTRAT_DISTRIBUTION:
            avenant_count += 1
            docs.append(make(doc_type, bu, year, DocStatus.SIGNED,
                             f"AVENANT-{avenant_count}", ordinal=avenant_count))
        else:
            status = DocStatus.SIGNED if doc_type is DocType.ACCORD_CONCESSION else (
                DocStatus.APPROVED
            )
            docs.append(make(doc_type, bu, year, status, f"{doc_type.value}-{len(docs)}"))
    return _chain_versions(country, docs)


# Types « contrat » : chaque document est un engagement distinct (partenaire,
# numéro d'avenant). Les autres types sont des politiques : un seul document en
# vigueur par (type, BU, pays), les précédents sont des versions remplacées.
_DISTINCT_DOCUMENT_TYPES = frozenset(
    {DocType.AVENANT_CONTRAT_DISTRIBUTION, DocType.ACCORD_CONCESSION}
)


def _chain_versions(country: Country, docs: list[LabDocument]) -> list[LabDocument]:
    """Relie les politiques de même type et même périmètre en chaîne de versions.

    Évite deux documents « en vigueur » contradictoires (ex. deux notes de
    conformité avec des plafonds différents) : seule la plus récente fait foi.
    """
    groups: dict[tuple[DocType, BusinessUnit | None], list[int]] = {}
    for index, doc in enumerate(docs):
        if doc.document_type in _DISTINCT_DOCUMENT_TYPES:
            continue
        if doc.document_type is DocType.POLITIQUE_COMMERCIALE:
            continue  # chaîne déjà construite (2025 -> 2026)
        groups.setdefault((doc.document_type, doc.business_unit), []).append(index)

    result = list(docs)
    for (doc_type, bu), indexes in groups.items():
        ordered = sorted(indexes, key=lambda i: (docs[i].valid_from, docs[i].document_id))
        logical_id = f"MN-{country.code}-{doc_type.value}-{bu.value if bu else 'PAYS'}"
        previous: str | None = None
        for rank, i in enumerate(ordered):
            is_last = rank == len(ordered) - 1
            result[i] = docs[i].model_copy(update={
                "logical_id": logical_id,
                "version_label": f"v{rank + 1}",
                "supersedes": previous,
                "status": docs[i].status if is_last else DocStatus.SUPERSEDED,
            })
            previous = docs[i].document_id
    return result


def _users(seed: int) -> list[LabUser]:
    rng = random.Random(f"users-{seed}")
    users: list[LabUser] = []

    def name(code: str | None, index: int) -> tuple[str, str]:
        firsts, lasts = _NAMES[code] if code else _HQ_NAMES
        first = firsts[index % len(firsts)]
        last = rng.choice(lasts)
        return f"{first} {last}", f"{first}.{last}".lower()

    for country in COUNTRIES:
        for index, bu in enumerate(country.business_units):
            display, handle = name(country.code, index)
            users.append(
                LabUser(
                    user_id=f"NV-{country.code}-{bu.value}",
                    display_name=display,
                    email=f"{handle}@{CORPORATE_EMAIL_DOMAIN}",
                    job_title=f"{_JOB_TITLES[bu]} - {country.name}",
                    country_code=country.code,
                    zone=country.zone,
                    business_unit=bu,
                    groups=sorted({GROUP_ALL_EMPLOYEES, country_group(country.code),
                                   country_bu_group(country.code, bu)}),
                    roles=[_BU_ROLES[bu].value],
                    clearance=(Clearance.ELEVATED if bu is BusinessUnit.WHOLESALE
                               else Clearance.STANDARD),
                )
            )
        display, handle = name(country.code, len(country.business_units))
        users.append(
            LabUser(
                user_id=f"NV-{country.code}-MANAGER",
                display_name=display,
                email=f"{handle}@{CORPORATE_EMAIL_DOMAIN}",
                job_title=f"Directeur·rice pays - {country.name}",
                country_code=country.code,
                zone=country.zone,
                business_unit=None,
                groups=sorted(
                    {GROUP_ALL_EMPLOYEES, country_group(country.code)}
                    | {country_bu_group(country.code, bu) for bu in country.business_units}
                ),
                roles=[LabRole.COUNTRY_MANAGER.value],
                clearance=Clearance.ELEVATED,
            )
        )

    for index, zone in enumerate(Zone):
        display, handle = name(None, index)
        users.append(
            LabUser(
                user_id=f"NV-ZONE-{zone.value}",
                display_name=display,
                email=f"{handle}@{CORPORATE_EMAIL_DOMAIN}",
                job_title=f"Directeur·rice commercial·e zone {zone.value}",
                country_code=None,
                zone=zone,
                business_unit=None,
                groups=sorted({GROUP_ALL_EMPLOYEES, zone_management_group(zone)}),
                roles=[LabRole.ZONE_DIRECTOR.value],
                clearance=Clearance.EXECUTIVE,
            )
        )
    display, handle = name(None, 3)
    users.append(
        LabUser(
            user_id="NV-GROUP-DIRECTION",
            display_name=display,
            email=f"{handle}@{CORPORATE_EMAIL_DOMAIN}",
            job_title="Directeur·rice commercial·e groupe",
            country_code=None,
            zone=None,
            business_unit=None,
            groups=sorted({GROUP_ALL_EMPLOYEES, GROUP_COMMERCIAL_DIRECTION}),
            roles=[LabRole.GROUP_DIRECTOR.value],
            clearance=Clearance.EXECUTIVE,
        )
    )

    # Profils de contrôle RBAC/ABAC : mêmes groupes que le Key Account Manager
    # France (l'ACL les laisse passer), mais rôle ou habilitation insuffisants.
    wholesale_fr = sorted({GROUP_ALL_EMPLOYEES, country_group("FR"),
                           country_bu_group("FR", BusinessUnit.WHOLESALE)})
    users.append(
        LabUser(
            user_id="NV-FR-WHOLESALE-INTERN",
            display_name="Lina Marchal",
            email=f"lina.marchal@{CORPORATE_EMAIL_DOMAIN}",
            job_title="Stagiaire distribution (Wholesale) - France",
            country_code="FR",
            zone=Zone.EMEA,
            business_unit=BusinessUnit.WHOLESALE,
            groups=wholesale_fr,
            roles=[LabRole.INTERN.value],
            clearance=Clearance.STANDARD,
            employment_type="APPRENTICESHIP",
        )
    )
    users.append(
        LabUser(
            user_id="NV-FR-WHOLESALE-EXTERNAL",
            display_name="Paul Ferrand",
            email=f"paul.ferrand@{CORPORATE_EMAIL_DOMAIN}",
            job_title="Consultant externe Key Account Management - France",
            country_code="FR",
            zone=Zone.EMEA,
            business_unit=BusinessUnit.WHOLESALE,
            groups=wholesale_fr,
            roles=[LabRole.KEY_ACCOUNT_MANAGER.value],
            clearance=Clearance.STANDARD,
            employment_type="FREELANCE",
        )
    )
    # Double rattachement : Key Account Manager en France, simple conseiller
    # Wholesale en Suisse. Ses groupes lui ouvrent les deux BU Wholesale ; seul
    # le rattachement des rôles à un pays l'empêche de lire les contrats suisses.
    users.append(
        LabUser(
            user_id="NV-FR-CH-DUAL",
            display_name="Marc Lapaul",
            email=f"marc.lapaul@{CORPORATE_EMAIL_DOMAIN}",
            job_title="Key Account Manager France · Conseiller Wholesale Suisse",
            country_code="FR",
            zone=Zone.EMEA,
            business_unit=BusinessUnit.WHOLESALE,
            groups=sorted({
                GROUP_ALL_EMPLOYEES,
                country_group("FR"), country_bu_group("FR", BusinessUnit.WHOLESALE),
                country_group("CH"), country_bu_group("CH", BusinessUnit.WHOLESALE),
            }),
            roles=[LabRole.KEY_ACCOUNT_MANAGER.value, LabRole.SALES_ADVISOR.value],
            role_assignments=[
                RoleAssignment(role=LabRole.KEY_ACCOUNT_MANAGER.value, scope="FR"),
                RoleAssignment(role=LabRole.SALES_ADVISOR.value, scope="CH"),
            ],
            clearance=Clearance.ELEVATED,
        )
    )
    # Profil d'audit : lit le journal des requêtes, aucun accès documentaire
    # au-delà des chartes groupe.
    users.append(
        LabUser(
            user_id="NV-GROUP-AUDIT",
            display_name="Nadia Lefort",
            email=f"nadia.lefort@{CORPORATE_EMAIL_DOMAIN}",
            job_title="Responsable audit & conformité groupe",
            country_code=None,
            zone=None,
            business_unit=None,
            groups=[GROUP_ALL_EMPLOYEES],
            roles=[LabRole.AUDITOR.value],
            clearance=Clearance.ELEVATED,
        )
    )
    return users


def generate_lab_dataset(seed: int = DEFAULT_SEED) -> LabDataset:
    counts = document_counts(seed)
    documents: list[LabDocument] = _global_documents()
    for country in COUNTRIES:
        documents.extend(_country_documents(country, counts[country.code], seed))
    return LabDataset(seed=seed, maison=MAISON_NAME, documents=documents, users=_users(seed))


def country_of(code: str) -> Country:
    return COUNTRY_BY_CODE[code]
