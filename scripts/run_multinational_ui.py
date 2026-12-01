"""Lance l'interface web du lab multi-pays.

    python scripts/run_multinational_ui.py                 # moteur local
    python scripts/run_multinational_ui.py --dsn "postgresql://..."   # + PostgreSQL

Puis ouvrir http://127.0.0.1:8765. Le DSN peut aussi venir de RAG_LAB_PG_DSN
(dans .env, jamais dans Git).
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dsn", default=os.environ.get("RAG_LAB_PG_DSN"),
                        help="PostgreSQL avec migrations 0001-0004 et lab chargé")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()

    import uvicorn

    from rag_enterprise_lab.multinational.web import create_app

    print(f"Maison Nova — http://{args.host}:{args.port}  "
          f"(moteur PostgreSQL : {'activé' if args.dsn else 'désactivé'})")
    uvicorn.run(create_app(dsn=args.dsn), host=args.host, port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
