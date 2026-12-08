"""Export a local SQLite trace store to portable JSONL (and import it back).

Usage:
  python scripts/migrate_sqlite.py export traceedge.db out/corpus
  python scripts/migrate_sqlite.py import out/corpus traceedge-new.db
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
from pathlib import Path

TABLES = (
    "tenants",
    "traces",
    "events",
    "contracts",
    "evaluations",
    "evidence",
    "cassettes",
    "replay_runs",
    "fault_scenarios",
    "scenario_results",
    "regressions",
    "certificates",
    "assurance_runs",
)


def _table_exists(connection: sqlite3.Connection, table: str) -> bool:
    row = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
    ).fetchone()
    return row is not None


def export(db_path: str | Path, out_dir: str | Path) -> dict:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(db_path)
    manifest: dict = {"source": str(db_path), "tables": {}}
    for table in TABLES:
        if not _table_exists(connection, table):
            continue
        rows = connection.execute(f"SELECT * FROM {table}").fetchall()
        columns = [d[0] for d in connection.execute(f"SELECT * FROM {table} LIMIT 0").description]
        path = out / f"{table}.jsonl"
        digest = hashlib.sha256()
        with path.open("w", encoding="utf-8", newline="\n") as handle:
            for row in rows:
                line = json.dumps(dict(zip(columns, row)), sort_keys=True, default=str)
                handle.write(line + "\n")
                digest.update(line.encode("utf-8"))
        manifest["tables"][table] = {"rows": len(rows), "sha256": digest.hexdigest()}
    connection.close()
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def import_corpus(in_dir: str | Path, db_path: str | Path) -> dict:
    source = Path(in_dir)
    manifest = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    from traceedge.storage import SCHEMA

    connection = sqlite3.connect(db_path)
    connection.executescript(SCHEMA)
    imported: dict[str, int] = {}
    for table, info in manifest["tables"].items():
        path = source / f"{table}.jsonl"
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
        if not rows:
            imported[table] = 0
            continue
        columns = list(rows[0])
        placeholders = ", ".join("?" for _ in columns)
        connection.executemany(
            f"INSERT OR IGNORE INTO {table} ({', '.join(columns)}) VALUES ({placeholders})",
            [tuple(row[c] for c in columns) for row in rows],
        )
        imported[table] = len(rows)
    connection.commit()
    connection.close()
    return imported


def main(argv: list[str] | None = None) -> int:
    args = argv or sys.argv[1:]
    if len(args) != 3 or args[0] not in ("export", "import"):
        print(__doc__)
        return 2
    if args[0] == "export":
        manifest = export(args[1], args[2])
        print(json.dumps(manifest, indent=2))
        return 0
    print(import_corpus(args[1], args[2]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
