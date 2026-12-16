"""
db.py — ma'lumotlar bazasi: foydalanuvchilar, balans, buyurtmalar, to'lovlar.

Ikki rejim:
- DATABASE_URL o'rnatilgan bo'lsa  -> Postgres (Neon, DOIMIY — server o'chsa ham saqlanadi)
- Aks holda                        -> SQLite (lokal/test, vaqtinchalik)
"""
import os
import time
import threading

import config

_lock = threading.Lock()

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
USE_PG = bool(DATABASE_URL)

if USE_PG:
    import psycopg
    from psycopg.rows import dict_row
else:
    import sqlite3


def _connect():
    if USE_PG:
        return psycopg.connect(DATABASE_URL, row_factory=dict_row)
    c = sqlite3.connect(config.DB_PATH)
    c.row_factory = sqlite3.Row
    return c


def _run(sql: str, params=(), fetch: str = None):
    """
    fetch: None | "one" | "all" | "rowcount" | "id"
    "id" -> INSERT dan keyin yangi yozuv id sini qaytaradi.
    """
    q = sql.replace("?", "%s") if USE_PG else sql
    if fetch == "id" and USE_PG:
        q = q.rstrip().rstrip(";") + " RETURNING id"
    with _lock:
        conn = _connect()
        try:
            cur = conn.execute(q, params)
            result = None
            if fetch == "one":
                row = cur.fetchone()
                result = dict(row) if row else None
            elif fetch == "all":
                result = [dict(r) for r in cur.fetchall()]
            elif fetch == "rowcount":
                result = cur.rowcount
            elif fetch == "id":
                if USE_PG:
                    row = cur.fetchone()
                    result = (row["id"] if row else None)
                else:
                    result = cur.lastrowid
            conn.commit()
            return result
        finally:
            conn.close()


def init():
    if USE_PG:
        stmts = [
            """CREATE TABLE IF NOT EXISTS users (
                user_id     BIGINT PRIMARY KEY,
                username    TEXT,
                full_name   TEXT,
                balance     BIGINT DEFAULT 0,
                lang        TEXT DEFAULT 'uz',
                referred_by BIGINT,
                invited     INTEGER DEFAULT 0,
                created     BIGINT
            )""",
            """CREATE TABLE IF NOT EXISTS orders (
                id        BIGSERIAL PRIMARY KEY,
                user_id   BIGINT,
                type      TEXT,
                subject   TEXT,
                topic     TEXT,
                pages     INTEGER,
                price     BIGINT,
                lang      TEXT,
                status    TEXT DEFAULT 'new',
                created   BIGINT
            )""",
            """CREATE TABLE IF NOT EXISTS payments (
                id        BIGSERIAL PRIMARY KEY,
                user_id   BIGINT,
                amount    BIGINT,
                status    TEXT DEFAULT 'pending',
                created   BIGINT
            )""",
        ]
    else:
        stmts = [
            """CREATE TABLE IF NOT EXISTS users (
                user_id     INTEGER PRIMARY KEY,
                username    TEXT,
                full_name   TEXT,
                balance     INTEGER DEFAULT 0,
                lang        TEXT DEFAULT 'uz',
                referred_by INTEGER,
                invited     INTEGER DEFAULT 0,
                created     INTEGER
            )""",
            """CREATE TABLE IF NOT EXISTS orders (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id   INTEGER,
                type      TEXT,
                subject   TEXT,
                topic     TEXT,
                pages     INTEGER,
                price     INTEGER,
                lang      TEXT,
                status    TEXT DEFAULT 'new',
                created   INTEGER
            )""",
            """CREATE TABLE IF NOT EXISTS payments (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id   INTEGER,
                amount    INTEGER,
                status    TEXT DEFAULT 'pending',
                created   INTEGER
            )""",
        ]
    for s in stmts:
        _run(s)

    # Birinchi bepul ish belgisi (users jadvaliga)
    if USE_PG:
        _run("ALTER TABLE users ADD COLUMN IF NOT EXISTS free_used INTEGER DEFAULT 0")
    else:
        try:
            _run("ALTER TABLE users ADD COLUMN free_used INTEGER DEFAULT 0")
        except Exception:
            pass

    # Fayl saqlash uchun ustunlar (orders jadvaliga) — fayllar bazada turadi
    blob_type = "BYTEA" if USE_PG else "BLOB"
    if USE_PG:
        for col, typ in [("fname", "TEXT"), ("mime", "TEXT"), ("blob", blob_type)]:
            _run(f"ALTER TABLE orders ADD COLUMN IF NOT EXISTS {col} {typ}")
    else:
        for col, typ in [("fname", "TEXT"), ("mime", "TEXT"), ("blob", blob_type)]:
            try:
                _run(f"ALTER TABLE orders ADD COLUMN {col} {typ}")
            except Exception:
                pass  # ustun allaqachon bor
    print("DB tayyor:", "Postgres (doimiy)" if USE_PG else "SQLite (vaqtinchalik)")


def free_available(user_id: int) -> bool:
    u = get_user(user_id)
    return bool(u) and not int(u.get("free_used") or 0)


def claim_free(user_id: int) -> bool:
    """Bepul imkoniyatni ATOMIK band qiladi. Muvaffaqiyatli bo'lsa True."""
    n = _run("UPDATE users SET free_used = 1 WHERE user_id=? "
             "AND (free_used IS NULL OR free_used = 0)", (user_id,), fetch="rowcount")
    return bool(n and n > 0)


def reset_free(user_id: int):
    """Xatolik bo'lsa bepul imkoniyatni qaytaradi."""
    _run("UPDATE users SET free_used = 0 WHERE user_id=?", (user_id,))


def save_order_file(order_id: int, fname: str, mime: str, blob: bytes):
    """Tayyor faylni bazaga saqlaydi (saytdan yuklab olish uchun)."""
    data = blob if USE_PG else (memoryview(blob) if blob else blob)
    _run("UPDATE orders SET fname=?, mime=?, blob=? WHERE id=?",
         (fname, mime, data, order_id))


def get_order_file(order_id: int, user_id: int):
    """Faylni qaytaradi (faqat egasiga). (fname, mime, blob) yoki None."""
    row = _run("SELECT fname, mime, blob FROM orders WHERE id=? AND user_id=?",
               (order_id, user_id), fetch="one")
    if not row or row.get("blob") is None:
        return None
    blob = row["blob"]
    if not isinstance(blob, (bytes, bytearray)):
        blob = bytes(blob)
    return row["fname"], (row.get("mime") or "application/octet-stream"), bytes(blob)


def list_user_files(user_id: int, limit: int = 50):
    """Foydalanuvchining tayyor fayllari ro'yxati (yangi birinchi)."""
    rows = _run(
        "SELECT id, type, topic, fname, created FROM orders "
        "WHERE user_id=? AND status='done' AND blob IS NOT NULL "
        "ORDER BY id DESC LIMIT ?",
        (user_id, limit), fetch="all")
    return rows or []


def get_user(user_id: int):
    return _run("SELECT * FROM users WHERE user_id=?", (user_id,), fetch="one")


def ensure_user(user_id: int, username: str = "", full_name: str = "") -> bool:
    """Foydalanuvchini qo'shadi/yangilaydi. Yangi bo'lsa True qaytaradi."""
    row = _run("SELECT user_id FROM users WHERE user_id=?", (user_id,), fetch="one")
    if not row:
        _run("INSERT INTO users(user_id,username,full_name,balance,created) "
             "VALUES(?,?,?,0,?)",
             (user_id, username, full_name, int(time.time())))
        return True
    _run("UPDATE users SET username=?, full_name=? WHERE user_id=?",
         (username, full_name, user_id))
    return False


def set_referrer(user_id: int, referrer_id: int) -> bool:
    """Taklif qilgan odamni belgilaydi (bir marta). Belgilansa True."""
    row = _run("SELECT referred_by FROM users WHERE user_id=?", (user_id,), fetch="one")
    if not row or row.get("referred_by") is not None:
        return False
    _run("UPDATE users SET referred_by=? WHERE user_id=?", (referrer_id, user_id))
    _run("UPDATE users SET invited = invited + 1 WHERE user_id=?", (referrer_id,))
    return True


def get_balance(user_id: int) -> int:
    u = get_user(user_id)
    return int(u["balance"]) if u else 0


def add_balance(user_id: int, amount: int):
    _run("UPDATE users SET balance = balance + ? WHERE user_id=?", (amount, user_id))


def deduct_balance(user_id: int, amount: int) -> bool:
    """Yetarli bo'lsa ATOMIK yechadi va True qaytaradi; bo'lmasa False."""
    n = _run("UPDATE users SET balance = balance - ? "
             "WHERE user_id=? AND balance >= ?",
             (amount, user_id, amount), fetch="rowcount")
    return bool(n and n > 0)


def create_order(user_id, order: dict, price: int) -> int:
    return _run(
        "INSERT INTO orders(user_id,type,subject,topic,pages,price,lang,status,created) "
        "VALUES(?,?,?,?,?,?,?,'new',?)",
        (user_id, order.get("type"), order.get("subject"), order.get("topic"),
         int(order.get("pages", 0)), price, order.get("language", "uz"),
         int(time.time())),
        fetch="id")


def set_order_status(order_id: int, status: str):
    _run("UPDATE orders SET status=? WHERE id=?", (status, order_id))


def create_payment(user_id: int, amount: int) -> int:
    return _run(
        "INSERT INTO payments(user_id,amount,status,created) VALUES(?,?,'pending',?)",
        (user_id, amount, int(time.time())), fetch="id")


def get_payment(pay_id: int):
    return _run("SELECT * FROM payments WHERE id=?", (pay_id,), fetch="one")


def set_payment_status(pay_id: int, status: str):
    _run("UPDATE payments SET status=? WHERE id=?", (status, pay_id))


def stats():
    users = _run("SELECT COUNT(*) AS n FROM users", fetch="one")["n"]
    orders = _run("SELECT COUNT(*) AS n FROM orders", fetch="one")["n"]
    income = _run("SELECT COALESCE(SUM(amount),0) AS s FROM payments "
                  "WHERE status='approved'", fetch="one")["s"]
    return {"users": users, "orders": orders, "income": income}
