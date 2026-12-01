"""Outillage du lab multi-pays.

    python scripts/multinational_lab.py seed   # manifeste + identités -> data/seed/multinational/
    python scripts/multinational_lab.py pdf    # PDF synthétiques -> .local/multinational/pdf/ (non versionné)
    python scripts/multinational_lab.py sql    # script SQL -> .local/multinational/load.sql
    python scripts/multinational_lab.py sql --apply "postgresql://..."   # charge via psycopg

Le chargement SQL suppose les migrations 0001, 0002 et 0003 appliquées.
Il est idempotent et ne supprime aucune donnée.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from rag_enterprise_lab.multinational.catalog import all_groups  # noqa: E402
from rag_enterprise_lab.multinational.generator import (  # noqa: E402
    DEFAULT_SEED,
    document_counts,
    generate_lab_dataset,
)

SEED_DIR = ROOT / "data" / "seed" / "multinational"
LOCAL_DIR = ROOT / ".local" / "multinational"


def write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def cmd_seed(seed: int) -> None:
    ds = generate_lab_dataset(seed)
    write_json(SEED_DIR / "documents.json", [d.model_dump(mode="json") for d in ds.documents])
    write_json(SEED_DIR / "users.json", [u.model_dump(mode="json") for u in ds.users])
    write_json(
        SEED_DIR / "manifest.json",
        {
            "seed": seed,
            "maison": ds.maison,
            "synthetic": True,
            "document_total": len(ds.documents),
            "documents_per_country": document_counts(seed),
            "group_documents": sum(1 for d in ds.documents if d.country_code is None),
            "documents_per_type": dict(sorted(Counter(d.document_type.value
                                                      for d in ds.documents).items())),
            "user_total": len(ds.users),
            "groups": all_groups(),
        },
    )
    print(f"{len(ds.documents)} documents, {len(ds.users)} utilisateurs -> "
          f"{SEED_DIR.relative_to(ROOT)}")


def cmd_pdf(seed: int) -> None:
    from rag_enterprise_lab.multinational.pdf import build_corpus

    out = LOCAL_DIR / "pdf"
    checksums = build_corpus(generate_lab_dataset(seed), out)
    write_json(LOCAL_DIR / "pdf_checksums.json", checksums)
    print(f"{len(checksums)} PDF -> {out.relative_to(ROOT)}")


def cmd_sql(seed: int, apply_dsn: str | None) -> None:
    from rag_enterprise_lab.multinational.sql_export import export_sql

    sql = export_sql(generate_lab_dataset(seed))
    target = LOCAL_DIR / "load.sql"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(sql, encoding="utf-8")
    print(f"Script SQL -> {target.relative_to(ROOT)}")
    if apply_dsn:
        import psycopg

        with psycopg.connect(apply_dsn, autocommit=True) as conn:
            conn.execute(sql)  # type: ignore[arg-type]
        print("Chargement terminé.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("seed", "pdf", "sql"))
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--apply", metavar="DSN", help="Charger le SQL dans PostgreSQL")
    args = parser.parse_args()
    if args.command == "seed":
        cmd_seed(args.seed)
    elif args.command == "pdf":
        cmd_pdf(args.seed)
    else:
        cmd_sql(args.seed, args.apply)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
