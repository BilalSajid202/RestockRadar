"""
Restock Radar backend entry point.

    python run.py                 # migrate + seed (idempotent), then serve the API on 127.0.0.1:8000
    python run.py --reload        # development auto-reload
    python run.py --skip-init     # serve without touching the schema
"""
import argparse
import logging
import os
import sys

backend_dir = os.path.dirname(os.path.abspath(__file__))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

import uvicorn  # noqa: E402

from src.shelfwatcher.config import settings  # noqa: E402
from src.shelfwatcher.db.init_db import init_db  # noqa: E402

logger = logging.getLogger("restockradar")


def main() -> None:
    parser = argparse.ArgumentParser(description="Restock Radar API server")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--host", type=str, default="127.0.0.1")
    parser.add_argument("--reload", action="store_true", help="Enable uvicorn hot reload")
    parser.add_argument("--skip-init", action="store_true", help="Do not create/migrate/seed the database")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    backend = "SQLite" if settings.is_sqlite else "PostgreSQL"
    logger.info("Restock Radar — visible shelf monitoring (%s, device=%s)", backend, settings.inference_device)

    if not args.skip_init:
        init_db(seed=True)
        logger.info("Database schema migrated and demo data ensured.")

    logger.info("API on http://%s:%d  (docs at /docs)", args.host, args.port)
    uvicorn.run("src.shelfwatcher.api.main:app", host=args.host, port=args.port, reload=args.reload)


if __name__ == "__main__":
    main()
