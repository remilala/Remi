"""Masukan dari pengguna. Disimpan di database (di Volume), jadi tidak hilang saat deploy.

Baca dari terminal:   python feedback.py            (tampilkan)
                      python feedback.py --md       (tulis ke masukan.md)
"""
import sys
from datetime import datetime

from radar import db, WIB

KINDS = ("saran", "bug", "lainnya")


def _ensure(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS feedback (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT,
            kind TEXT,
            message TEXT,
            contact TEXT
        )
    """)


def save_feedback(kind: str, message: str, contact: str = "") -> int:
    kind = kind if kind in KINDS else "lainnya"
    with db() as conn:
        _ensure(conn)
        cur = conn.execute(
            "INSERT INTO feedback (created_at, kind, message, contact) VALUES (?, ?, ?, ?)",
            (datetime.now(WIB).isoformat(timespec="seconds"), kind, message.strip(), contact.strip()))
        return cur.lastrowid


def list_feedback(limit: int = 500) -> list:
    with db() as conn:
        _ensure(conn)
        rows = conn.execute("SELECT * FROM feedback ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def to_markdown(rows: list) -> str:
    if not rows:
        return "# Masukan REMI\n\nBelum ada masukan.\n"
    out = [f"# Masukan REMI ({len(rows)})\n"]
    for r in rows:
        contact = f" - kontak: {r['contact']}" if r["contact"] else ""
        out.append(f"## #{r['id']} [{r['kind']}] {r['created_at']}{contact}\n\n{r['message']}\n")
    return "\n".join(out)


if __name__ == "__main__":
    text = to_markdown(list_feedback())
    if "--md" in sys.argv:
        with open("masukan.md", "w", encoding="utf-8") as f:
            f.write(text)
        print("Ditulis ke masukan.md")
    else:
        print(text)
