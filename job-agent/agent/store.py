"""SQLite 저장소: 공고, 판단 결과, 지원 이력."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path

# 이 상태의 공고는 어떤 경우에도 자동 재지원/재시도하지 않는다.
FINAL_APPLY_STATUSES = {"applied", "attempted", "unknown", "duplicate"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    gi_no TEXT PRIMARY KEY,
    url TEXT, title TEXT, company TEXT, keyword TEXT,
    detail_json TEXT, ai_json TEXT,
    decision TEXT, score INTEGER, reasons TEXT,
    apply_status TEXT, apply_message TEXT,
    first_seen TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS apply_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    gi_no TEXT, status TEXT, message TEXT, at TEXT
);
"""


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path))
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def get(self, gi_no: str) -> dict | None:
        row = self.db.execute("SELECT * FROM jobs WHERE gi_no=?", (gi_no,)).fetchone()
        if not row:
            return None
        d = dict(row)
        for k in ("detail_json", "ai_json"):
            d[k] = json.loads(d[k]) if d[k] else None
        return d

    def upsert(self, gi_no: str, **fields) -> None:
        for k in ("detail_json", "ai_json"):
            if k in fields and not isinstance(fields[k], (str, type(None))):
                fields[k] = json.dumps(fields[k], ensure_ascii=False)
        if "reasons" in fields and isinstance(fields["reasons"], list):
            fields["reasons"] = " / ".join(fields["reasons"])
        fields["updated_at"] = now()
        if self.get(gi_no) is None:
            fields.setdefault("first_seen", now())
            cols = ["gi_no", *fields]
            self.db.execute(
                f"INSERT INTO jobs ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                [gi_no, *fields.values()],
            )
        else:
            sets = ",".join(f"{k}=?" for k in fields)
            self.db.execute(f"UPDATE jobs SET {sets} WHERE gi_no=?", [*fields.values(), gi_no])
        self.db.commit()

    def set_apply_status(self, gi_no: str, status: str, message: str = "") -> None:
        self.upsert(gi_no, apply_status=status, apply_message=message)
        self.db.execute(
            "INSERT INTO apply_log (gi_no, status, message, at) VALUES (?,?,?,?)",
            (gi_no, status, message, now()),
        )
        self.db.commit()

    def already_applied(self, gi_no: str) -> bool:
        row = self.get(gi_no)
        return bool(row and row.get("apply_status") in FINAL_APPLY_STATUSES)
