"""Démo « même question, profils différents » — lab multi-pays (14 pays, 4 BU).

Exemples :

    python scripts/demo_multinational.py                  # scénario complet
    python scripts/demo_multinational.py --from-pdf       # texte ré-extrait des PDF
    python scripts/demo_multinational.py --list-users
    python scripts/demo_multinational.py --user NV-CH-RETAIL \
        --question "Quelle est la remise maximale pour un client VIP ?"
    python scripts/demo_multinational.py --llm claude     # nécessite ANTHROPIC_API_KEY

Aucune clé, base ou service cloud n'est nécessaire pour le mode par défaut.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from rag_enterprise_lab.multinational.catalog import COUNTRIES  # noqa: E402
from rag_enterprise_lab.multinational.generator import (  # noqa: E402
    DEFAULT_SEED,
    LabDataset,
    LabUser,
    generate_lab_dataset,
)
from rag_enterprise_lab.multinational.retrieval import (  # noqa: E402
    GovernedAnswer,
    GovernedIndex,
    Outcome,
    build_chunks,
)

PDF_DIR = ROOT / ".local" / "multinational" / "pdf"
VIP_QUESTION = "Quelle est la remise maximale autorisée pour un client VIP ?"


def _load_env() -> None:
    env = ROOT / ".env"
    if not env.exists():
        return
    for line in env.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


def build_index(dataset: LabDataset, from_pdf: bool) -> GovernedIndex:
    if not from_pdf:
        return GovernedIndex(dataset)
    from rag_enterprise_lab.multinational.pdf import build_corpus, extract_corpus

    if not PDF_DIR.exists():
        print(f"Génération des PDF dans {PDF_DIR.relative_to(ROOT)} ...")
        build_corpus(dataset, PDF_DIR)
    return GovernedIndex(dataset, build_chunks(dataset, extract_corpus(dataset, PDF_DIR)))


def show(user: LabUser, question: str, answer: GovernedAnswer, llm: str) -> None:
    print(f"\n👤 {user.display_name} — {user.job_title} [{user.user_id}]")
    print(f"   Groupes : {', '.join(user.groups)}")
    print(f"   Rôle : {', '.join(user.roles)} · Habilitation : {user.clearance.value} · "
          f"Contrat : {user.employment_type}")
    print(f"❓ {question}")
    print(f"   Chunks autorisés avant ranking : {answer.authorized_chunk_count}")
    if answer.outcome is Outcome.ANSWERED and llm == "claude":
        from rag_enterprise_lab.multinational.generation import generate_with_claude

        print(f"🤖 {generate_with_claude(question, answer)}")
    else:
        print(f"💬 {answer.message}")
    if answer.context_document_ids:
        print(f"   Contexte transmis au LLM : {', '.join(answer.context_document_ids)}")
    if answer.discarded_versions:
        print(f"   Versions écartées (remplacées) : {', '.join(answer.discarded_versions)}")
    if answer.denied_after_acl:
        detail = ", ".join(f"{reason} x{count}" for reason, count in answer.denied_after_acl.items())
        print(f"   Trace d'audit — documents admis par l'ACL puis refusés : {detail}")


def scenario(index: GovernedIndex, llm: str) -> None:
    ds = index.dataset
    print("=" * 78)
    print("1. Même question, 14 pays : chaque conseiller ne voit que la politique de son pays")
    print("=" * 78)
    print(f"Question : {VIP_QUESTION}\n")
    print(f"{'Pays':<22}{'Profil':<20}{'Remise VIP':<12}Source")
    for country in COUNTRIES:
        user = ds.user(f"NV-{country.code}-{country.business_units[0].value}")
        answer = index.ask(user, VIP_QUESTION)
        top = answer.sources[0] if answer.sources else None
        value = top.facts.get("remise_vip_max_pct", "?") + " %" if top else "-"
        source = top.document_id if top else answer.outcome.value
        print(f"{country.name:<22}{user.user_id:<20}{value:<12}{source}")

    print("\n" + "=" * 78)
    print("2. Contrôle d'accès ACL : pays, BU et management de zone")
    print("=" * 78)
    cases = [
        ("NV-FR-RETAIL", VIP_QUESTION),
        ("NV-FR-RETAIL", "Quelle est la remise maximale pour un client VIP en Suisse ?"),
        ("NV-ZONE-EMEA", "Quelle est la remise maximale pour un client VIP en Suisse ?"),
        ("NV-ZONE-APAC", "Quelle est la remise maximale pour un client VIP en Suisse ?"),
        ("NV-ZONE-EMEA", VIP_QUESTION),
        ("NV-FR-RETAIL", "Quelle est la marge distributeur prévue par l'avenant ?"),
        ("NV-JP-RETAIL", "Quel est l'outil d'IA générative autorisé pour les données clients ?"),
    ]
    for user_id, question in cases:
        show(ds.user(user_id), question, index.ask(ds.user(user_id), question), llm)

    print("\n" + "=" * 78)
    print("3. RBAC / ABAC : mêmes groupes, résultat différent selon le rôle et l'habilitation")
    print("=" * 78)
    margin = "Quelle est la marge distributeur prévue par l'avenant ?"
    for user_id in ("NV-FR-WHOLESALE", "NV-FR-WHOLESALE-INTERN", "NV-FR-WHOLESALE-EXTERNAL"):
        show(ds.user(user_id), margin, index.ask(ds.user(user_id), margin), llm)

    print("\n" + "=" * 78)
    print("4. Anti-pattern : ranking SANS filtrage préalable (jamais envoyé au LLM)")
    print("=" * 78)
    user = ds.user("NV-FR-RETAIL")
    question = "Quelle est la remise maximale pour un client VIP en Suisse ?"
    naive = index.ask_naive(question)
    leaked = [h.chunk.document.document_id for h in naive
              if not index.access_decision(user, h.chunk.document).allowed]
    print(f"Profil {user.user_id}, question : {question}")
    print(f"Top {len(naive)} sans filtrage : "
          f"{', '.join(h.chunk.document.document_id for h in naive)}")
    print(f"➡️  {len(leaked)} document(s) interdit(s) auraient été envoyés au LLM : "
          f"{', '.join(leaked) or 'aucun'}")
    print("   Une consigne « ne divulgue pas » dans le prompt ne protège pas ce contexte.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--from-pdf", action="store_true",
                        help="Indexer le texte ré-extrait des PDF générés localement")
    parser.add_argument("--list-users", action="store_true")
    parser.add_argument("--user")
    parser.add_argument("--question")
    parser.add_argument("--llm", choices=("none", "claude"), default="none")
    args = parser.parse_args()

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    _load_env()
    if args.llm == "claude" and not (os.environ.get("ANTHROPIC_API_KEY")
                                     or os.environ.get("ANTHROPIC_AUTH_TOKEN")):
        print("--llm claude demande ANTHROPIC_API_KEY (dans .env, jamais dans Git).")
        return 2

    dataset = generate_lab_dataset(args.seed)
    if args.list_users:
        for user in dataset.users:
            print(f"{user.user_id:<22}{user.display_name:<22}{user.job_title}")
        return 0

    index = build_index(dataset, args.from_pdf)
    if args.user or args.question:
        if not (args.user and args.question):
            parser.error("--user et --question vont ensemble")
        user = dataset.user(args.user)
        show(user, args.question, index.ask(user, args.question), args.llm)
        return 0

    scenario(index, args.llm)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
