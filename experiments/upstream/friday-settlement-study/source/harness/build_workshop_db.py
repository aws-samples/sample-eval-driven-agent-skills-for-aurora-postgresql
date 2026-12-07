#!/usr/bin/env python3
"""Build the AgentEats workshop database consistently for everyone.

Provisions the `agenteats` schema and seeds the deterministic `workshop`
dataset (seed 8871) into a target Aurora PostgreSQL cluster, by calling the
repository's OWN schema/seed code -- never a hand-copied SQL file -- so every
teammate's cluster is byte-identical and produces the same dataset fingerprint.

This is a thin, auditable wrapper. It does not invent any SQL: it emits exactly
the statements from:
  - schema.create_statements()   (tables, incl. inventory_reservations)
  - schema.index_statements()    (indexes)
  - seed.seed_statements(WORKSHOP, SEED)   (the deterministic rows)

Connection: psycopg2 over a normal PostgreSQL connection (the Studio-event
transport). Pass the target with flags or PG* env vars.

Usage:
  python3 scripts/build_workshop_db.py \
      --host <cluster-endpoint> --port 5432 --dbname appdb \
      --user <admin> --password <pw> --sslmode require

  # or rely on env: PGHOST PGPORT PGDATABASE PGUSER PGPASSWORD PGSSLMODE
  python3 scripts/build_workshop_db.py

Flags:
  --seed N        deterministic dataset seed (default 8871 -- keep it)
  --drop          drop the schema first for a clean rebuild (destructive)
  --dry-run       print the statement plan and row counts, execute nothing
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

# Make the repo's `scenarios` package importable when run from the repo root.
_REPO = Path(__file__).resolve().parent.parent
_SCENARIOS = _REPO / "scenarios"
if str(_SCENARIOS) not in sys.path:
    sys.path.insert(0, str(_SCENARIOS))

from aurora_pg_scenarios.agenteats import schema, seed  # noqa: E402
from aurora_pg_scenarios.agenteats.scale import WORKSHOP  # noqa: E402

#: The agreed deterministic seed. Do not change it without telling the team --
#: it is what makes every cluster's dataset fingerprint comparable.
DEFAULT_SEED = 8871


def _plan(seed_value: int) -> tuple[list[str], list[str], list[str]]:
    """The exact statement plan, from the repository's own code."""
    creates = list(schema.create_statements())
    indexes = list(schema.index_statements())
    seeds = [s.sql for s in seed.seed_statements(WORKSHOP, seed_value)]
    return creates, indexes, seeds


def _connect(args: argparse.Namespace):
    import psycopg2  # imported lazily so --dry-run needs no driver

    return psycopg2.connect(
        host=args.host or os.environ.get("PGHOST"),
        port=int(args.port or os.environ.get("PGPORT", "5432")),
        dbname=args.dbname or os.environ.get("PGDATABASE", "appdb"),
        user=args.user or os.environ.get("PGUSER"),
        password=args.password or os.environ.get("PGPASSWORD"),
        sslmode=args.sslmode or os.environ.get("PGSSLMODE", "require"),
        connect_timeout=int(os.environ.get("PGCONNECT_TIMEOUT", "10")),
    )


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--host")
    p.add_argument("--port")
    p.add_argument("--dbname")
    p.add_argument("--user")
    p.add_argument("--password")
    p.add_argument("--sslmode")
    p.add_argument("--seed", type=int, default=DEFAULT_SEED)
    p.add_argument("--drop", action="store_true", help="DROP SCHEMA agenteats CASCADE first")
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args()

    creates, indexes, seeds = _plan(args.seed)

    print(f"AgentEats workshop build  (schema={schema.SCHEMA}, profile={WORKSHOP.name}, seed={args.seed})")
    print(f"  tables:  {len(creates)} statements")
    print(f"  indexes: {len(indexes)} statements")
    print(f"  seed:    {len(seeds)} statements")
    print(f"  target rows (profile 'workshop'): ~2.6M "
          f"(active={WORKSHOP.active_orders:,}, historical={WORKSHOP.historical_orders:,}, "
          f"customers={WORKSHOP.customers:,}, inventory={WORKSHOP.inventory_rows:,})")
    print(f"  app_pool_size (profile) = {WORKSHOP.app_pool_size}   "
          f"[note: Friday's checkout role uses CONNECTION LIMIT 10 in checkout_leak.py]")

    if args.dry_run:
        print("\n--dry-run: no statements executed. First few statements:")
        for stmt in (creates[:2] + indexes[:1] + seeds[:1]):
            print("  " + " ".join(stmt.split())[:160])
        return 0

    conn = _connect(args)
    conn.autocommit = False
    try:
        with conn.cursor() as cur:
            if args.drop:
                print(f"\nDROP SCHEMA {schema.SCHEMA} CASCADE (destructive) ...")
                cur.execute(f"DROP SCHEMA IF EXISTS {schema.SCHEMA} CASCADE")
            cur.execute(f"CREATE SCHEMA IF NOT EXISTS {schema.SCHEMA}")
            print("\nCreating tables ...")
            for stmt in creates:
                cur.execute(stmt)
            print("Creating indexes ...")
            for stmt in indexes:
                cur.execute(stmt)
            print(f"Seeding deterministic dataset (seed {args.seed}) ... this generates ~2.6M rows")
            for i, stmt in enumerate(seeds, 1):
                cur.execute(stmt)
                if i % 5 == 0 or i == len(seeds):
                    print(f"  seeded {i}/{len(seeds)} statements")
        conn.commit()
        print("\nCommitted. Workshop database is ready.")
    except Exception:
        conn.rollback()
        print("\nRolled back due to error.", file=sys.stderr)
        raise
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
