"""Copy one school from a restored backup into the live database.

The runbook is "Restoring one school from a backup" in
docs/SERVER_SETUP_GUIDE.md. In short: restore the backup into a scratch
database on the same Postgres, bring it to the code's migration head, then,
inside the backend container (`make prod-shell r=<code>`):

    python scripts/copy_school.py --from postgresql://USER:PASS@postgres:5432/scratch \\
        --company <company id>                  # a dry run: what would be copied
    python scripts/copy_school.py ... --apply   # copy it, in one transaction

`--replace` deletes the school in the live database first (its rows, not its
history) and puts the backup's copy in its place; without it a school that
still exists is refused. `--to` names another target than DATABASE_URL.
Stored files are not in the database: their keys are listed at the end, to
bring back from the storage backup.
The logic is api/v1/tenants/restore.py (tested by
tests/api/v1/tenants/test_restore.py).
"""

from __future__ import annotations

import argparse
import os
import sys
from uuid import UUID

# Run as `python scripts/copy_school.py` from /app: the app's packages are
# under /app/app, and a few modules import `app.*` (see seed_hr_demo_data.py).
sys.path.insert(0, os.getcwd())
sys.path.insert(0, os.path.join(os.getcwd(), "app"))

from core.model_loader import auto_import_models  # noqa: E402

auto_import_models("api.v1")

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from api.v1.tenants.restore import RestoreError, copy_school  # noqa: E402


def _url(text: str):
    """A URL as typed, on the driver the app uses (psycopg 3)."""
    url = make_url(text)
    if url.drivername == "postgresql":
        url = url.set(drivername="postgresql+psycopg")
    return url


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--from", dest="source", required=True, help="the scratch database's URL"
    )
    parser.add_argument(
        "--to",
        dest="target",
        default=os.getenv("DATABASE_URL"),
        help="default: DATABASE_URL",
    )
    parser.add_argument(
        "--company", required=True, type=UUID, help="the school's company id"
    )
    parser.add_argument(
        "--replace", action="store_true", help="delete the school in the target first"
    )
    parser.add_argument(
        "--apply", action="store_true", help="commit (default: a dry run)"
    )
    args = parser.parse_args()
    if not args.target:
        print("No target: set DATABASE_URL or pass --to.", file=sys.stderr)
        return 2
    source_url, target_url = _url(args.source), _url(args.target)
    if (source_url.host, source_url.port, source_url.database) == (
        target_url.host,
        target_url.port,
        target_url.database,
    ):
        print("--from and --to are the same database.", file=sys.stderr)
        return 2

    source_engine = create_engine(source_url)
    target_engine = create_engine(target_url)
    with Session(source_engine) as source, Session(target_engine) as target:
        try:
            result = copy_school(source, target, args.company, replace=args.replace)
        except RestoreError as exc:
            print(f"Stopped: {exc}", file=sys.stderr)
            return 1
        except Exception as exc:  # noqa: BLE001 — the target refused a row
            target.rollback()
            print(f"Stopped, nothing was copied: {exc}", file=sys.stderr)
            return 1
        total = sum(result.rows.values())
        for name, count in sorted(result.rows.items()):
            print(f"  {name}: {count}")
        print(
            f"{total} rows in {len(result.rows)} tables; {len(result.files)} stored files."
        )
        if result.files:
            # Tab-separated (backend, key): the files to bring back from the
            # storage backup. Keep this output (`| tee`).
            print("Stored files:")
            for backend, key in result.files:
                print(f"  {backend}\t{key}")
        if args.apply:
            target.commit()
            print(
                "Copied. Restart the backend (or wait 30 seconds) for the school's state to show."
            )
        else:
            target.rollback()
            print("Dry run: nothing was written. Run again with --apply to copy.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
