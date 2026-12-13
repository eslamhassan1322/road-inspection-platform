"""Give records saved before along-road placement a position, and mark them as worked out.

Run against a database that already holds inspections:

    python -m app.backfill_along [--db PATH]

Every row it fills carries ``backfilled_at``, because a position computed later is a
different claim from one recorded when the photo was taken, and the pass view says which
one a reader is looking at. Rows the projection refuses are listed with their reasons and
left alone. Nothing is guessed and no coordinate is moved.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from app import config, database


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=None, help="path to inspections.db (default: the app's own)")
    arguments = parser.parse_args()
    path = Path(arguments.db) if arguments.db else config.DB_PATH
    database.init_db(path)
    result = database.backfill_along_positions(path)
    print(f"database: {path}")
    print(f"considered {result['considered']} record(s) with no stored position")
    print(f"placed {len(result['placed'])}, marked backfilled at {result['when']}")
    for row in result["placed"]:
        print(f"  {row['record']}: {row['along_m']} m along, {row['offset_m']} m off")
    if result["skipped_no_segment"]:
        print(f"skipped {result['skipped_no_segment']} record(s) with no segment")
    print(f"refused {len(result['refused'])}:")
    for row in result["refused"]:
        print(f"  {row['record']}: {row['reason']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
