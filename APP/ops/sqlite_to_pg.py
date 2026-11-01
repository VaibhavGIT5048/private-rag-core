"""Copies the SQLite database into the empty PostgreSQL at DATABASE_URL, keeping every id, then proves the
copy: the same rows in every table. The SQLite file is opened read-only, so it stays as the rollback. Run
again on a copied database it only checks.      python -m APP.ops.sqlite_to_pg data/rag.db"""
import hashlib
import json
import sqlite3
import sys
import time
from pathlib import Path

from APP import db


class _Mismatch(Exception):
    pass


def _order(lite) -> list[str]:
    """Tables with the ones others point at first, so foreign keys hold during the copy."""
    tables = [r[0] for r in lite.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
    needs = {t: {r[2] for r in lite.execute(f'PRAGMA foreign_key_list("{t}")') if r[2] != t} for t in tables}
    order = []
    while needs:
        ready = sorted(t for t, parents in needs.items() if parents <= set(order))
        if not ready:
            raise RuntimeError(f"foreign keys form a cycle among {sorted(needs)}")
        order += ready
        for t in ready:
            del needs[t]
    return order


def _digest(rows) -> str:
    # A whole-number REAL can come back as 5 from SQLite and 5.0 from PostgreSQL; it is the same value.
    norm = lambda v: int(v) if isinstance(v, float) and v.is_integer() else v
    h = hashlib.sha256()
    for line in sorted(repr(tuple(norm(v) for v in row)) for row in rows):
        h.update(line.encode())
    return h.hexdigest()


def migrate(path: Path) -> dict:
    started = time.monotonic()
    lite = sqlite3.connect(f"file:{Path(path).resolve()}?mode=ro", uri=True)
    try:
        db.init_db()
        tables = _order(lite)
        report = {"ok": False, "copied": False, "tables": {}, "mismatched": []}
        try:
            with db._connect(owner=True) as conn:       # a migration job: the table owner, not the API's limited role
                cols = {}
                for t in tables:
                    target = {r[0] for r in conn.execute(
                        "SELECT column_name FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = ?", (t,))}
                    cols[t] = ", ".join(f'"{c[1]}"' for c in lite.execute(f'PRAGMA table_info("{t}")') if c[1] in target)
                empty = all(conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] == 0 for t in tables)
                if empty:
                    for t in tables:
                        rows = lite.execute(f'SELECT {cols[t]} FROM "{t}"').fetchall()
                        if rows:
                            marks = ", ".join("?" * len(rows[0]))
                            conn.executemany(f'INSERT INTO "{t}" ({cols[t]}) VALUES ({marks})', rows)
                    # Copied ids skip the identity counter; new events must start after the highest one.
                    conn.execute("SELECT setval(pg_get_serial_sequence('events', 'id'), COALESCE((SELECT MAX(id) FROM events), 0) + 1, false)")
                for t in tables:
                    source = lite.execute(f'SELECT {cols[t]} FROM "{t}"').fetchall()
                    target = conn.execute(f'SELECT {cols[t]} FROM "{t}"').fetchall()
                    report["tables"][t] = len(source)
                    if len(source) != len(target) or _digest(source) != _digest(target):
                        report["mismatched"].append(t)
                if report["mismatched"] and empty:
                    raise _Mismatch()                     # undo a copy that does not match, all of it
                report["copied"], report["ok"] = empty, not report["mismatched"]
        except _Mismatch:
            pass
        report["seconds"] = round(time.monotonic() - started, 2)
        return report
    finally:
        lite.close()


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not db._database_url():
        print("DATABASE_URL is not set: there is no PostgreSQL to copy into", file=sys.stderr)
        return 2
    if len(argv) != 1:
        print("usage: python -m APP.ops.sqlite_to_pg <path to rag.db>", file=sys.stderr)
        return 2
    report = migrate(Path(argv[0]))
    print(json.dumps(report))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
