"""
db.py — ma'lumotlar bazasi: foydalanuvchilar, balans, buyurtmalar, to'lovlar.

- DATABASE_URL berilsa (masalan Neon Postgres) -> Postgres ishlatiladi.
  Render qayta ishga tushsa ham balanslar YO'QOLMAYDI.
- DATABASE_URL bo'lmasa -> lokal SQLite (faqat kompyuterda sinash uchun).
"""
import sqlite3
import threading
import time
from contextlib import contextmanager

import config

IS_PG = bool(config.DATABASE_URL)
_lock = threading.Lock()
_pool = None

if IS_PG:
    from psycopg.rows import dict_row
    from psycopg_pool import ConnectionPool


def _sql(q: str) -> str:
    # Kodda "?" yozamiz; Postgres uchun "%s" ga almashtiramiz
    return q.replace("?", "%s") if IS_PG else q


@contextmanager
def _cur():
    """Bitta tranzaksiya: hammasi bajarilsa commit, xato bo'lsa rollback."""
    global _pool
    if IS_PG:
        if _pool is None:
            _pool = ConnectionPool(
                config.DATABASE_URL, min_size=1, max_size=5,
                kwargs={"row_factory": dict_row},
                check=ConnectionPool.check_connection,  # Neon uxlab qolgan ulanishni tekshiradi
            )
        with _pool.connection() as conn:
            with conn.cursor() as cur:
                yield cur
    else:
        with _lock:
            conn = sqlite3.connect(config.DB_PATH)
            conn.row_factory = sqlite3.Row
            try:
                cur = conn.cursor()
                yield cur
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()


def _one(cur):
    row = cur.fetchone()
    return dict(row) if row else None


def _all(cur):
    return [dict(r) for r in cur.fetchall()]


def init():
    pk = "BIGSERIAL PRIMARY KEY" if IS_PG else "INTEGER PRIMARY KEY AUTOINCREMENT"
    stmts = [
        # Telegram ID lar 2^31 dan katta bo'lishi mumkin -> BIGINT
        """CREATE TABLE IF NOT EXISTS users (
            user_id     BIGINT PRIMARY KEY,
            username    TEXT,
            full_name   TEXT,
            balance     INTEGER DEFAULT 0,
            lang        TEXT DEFAULT 'uz',
            referred_by BIGINT,
            ref_paid    INTEGER DEFAULT 0,
            invited     INTEGER DEFAULT 0,
            created     BIGINT
        )""",
        f"""CREATE TABLE IF NOT EXISTS orders (
            id        {pk},
            user_id   BIGINT,
            type      TEXT,
            subject   TEXT,
            topic     TEXT,
            pages     INTEGER,
            price     INTEGER,
            lang      TEXT,
            status    TEXT DEFAULT 'new',
            created   BIGINT
        )""",
        f"""CREATE TABLE IF NOT EXISTS payments (
            id        {pk},
            user_id   BIGINT,
            amount    INTEGER,
            status    TEXT DEFAULT 'pending',
            created   BIGINT
        )""",
    ]
    with _cur() as c:
        for s in stmts:
            c.execute(s)
    # Oldingi versiyada yaratilgan bazada ref_paid ustuni yo'q bo'lishi mumkin.
    # Oldingi versiya bonusni darhol bergan, shuning uchun eski takliflarni
    # "to'langan" deb belgilaymiz — bonus ikki marta berilmasin.
    with _cur() as c:
        if IS_PG:
            c.execute("SELECT 1 FROM information_schema.columns "
                      "WHERE table_name='users' AND column_name='ref_paid'")
            has_col = c.fetchone() is not None
        else:
            c.execute("PRAGMA table_info(users)")
            has_col = any(dict(r)["name"] == "ref_paid" for r in c.fetchall())
        if not has_col:
            c.execute("ALTER TABLE users ADD COLUMN ref_paid INTEGER DEFAULT 0")
            c.execute("UPDATE users SET ref_paid=1 WHERE referred_by IS NOT NULL")


# ---------------- FOYDALANUVCHI ----------------

def get_user(user_id: int):
    with _cur() as c:
        c.execute(_sql("SELECT * FROM users WHERE user_id=?"), (user_id,))
        return _one(c)


def ensure_user(user_id: int, username: str = "", full_name: str = "") -> bool:
    """Foydalanuvchini qo'shadi/yangilaydi. Yangi bo'lsa True qaytaradi."""
    with _cur() as c:
        c.execute(_sql(
            "INSERT INTO users(user_id,username,full_name,balance,created) "
            "VALUES(?,?,?,0,?) ON CONFLICT(user_id) DO NOTHING RETURNING user_id"),
            (user_id, username, full_name, int(time.time())))
        is_new = c.fetchone() is not None
        if not is_new:
            c.execute(_sql("UPDATE users SET username=?, full_name=? WHERE user_id=?"),
                      (username, full_name, user_id))
        return is_new


def set_lang(user_id: int, lang: str):
    with _cur() as c:
        c.execute(_sql("UPDATE users SET lang=? WHERE user_id=?"), (lang, user_id))


def set_referrer(user_id: int, referrer_id: int) -> bool:
    """Taklif qilgan odamni belgilaydi (bir marta). Bonus hali BERILMAYDI."""
    with _cur() as c:
        c.execute(_sql(
            "UPDATE users SET referred_by=? WHERE user_id=? AND referred_by IS NULL "
            "RETURNING user_id"), (referrer_id, user_id))
        if c.fetchone() is None:
            return False
        c.execute(_sql("UPDATE users SET invited = invited + 1 WHERE user_id=?"),
                  (referrer_id,))
        return True


def claim_referral_bonus(user_id: int, bonus: int):
    """Do'st BIRINCHI marta pul to'laganda taklif qilganga bonus beradi.
    Bonus berilsa referrer_id ni, aks holda None qaytaradi."""
    with _cur() as c:
        c.execute(_sql(
            "UPDATE users SET ref_paid=1 WHERE user_id=? AND referred_by IS NOT NULL "
            "AND ref_paid=0 RETURNING referred_by"), (user_id,))
        row = _one(c)
        if not row:
            return None
        ref_id = row["referred_by"]
        c.execute(_sql("UPDATE users SET balance = balance + ? WHERE user_id=?"),
                  (bonus, ref_id))
        return ref_id


# ---------------- BALANS ----------------

def get_balance(user_id: int) -> int:
    u = get_user(user_id)
    return u["balance"] if u else 0


def add_balance(user_id: int, amount: int):
    with _cur() as c:
        c.execute(_sql("UPDATE users SET balance = balance + ? WHERE user_id=?"),
                  (amount, user_id))


def deduct_balance(user_id: int, amount: int) -> bool:
    """Bitta so'rovda: yetarli bo'lsa yechadi (ikki marta bosilsa ham minusga tushmaydi)."""
    with _cur() as c:
        c.execute(_sql(
            "UPDATE users SET balance = balance - ? WHERE user_id=? AND balance >= ? "
            "RETURNING balance"), (amount, user_id, amount))
        return c.fetchone() is not None


# ---------------- BUYURTMA ----------------

def create_order(user_id, order: dict, price: int) -> int:
    with _cur() as c:
        c.execute(_sql(
            "INSERT INTO orders(user_id,type,subject,topic,pages,price,lang,status,created) "
            "VALUES(?,?,?,?,?,?,?,'new',?) RETURNING id"),
            (user_id, order.get("type"), order.get("subject"), order.get("topic"),
             int(order.get("pages", 0)), price, order.get("language", "uz"),
             int(time.time())))
        return _one(c)["id"]


def set_order_status(order_id: int, status: str):
    with _cur() as c:
        c.execute(_sql("UPDATE orders SET status=? WHERE id=?"), (status, order_id))


def fail_order(order_id: int) -> bool:
    """Xato bo'lgan buyurtma pulini BIR MARTA qaytaradi. Qaytarilsa True."""
    with _cur() as c:
        c.execute(_sql(
            "UPDATE orders SET status='error' WHERE id=? AND status IN ('new','processing') "
            "RETURNING user_id, price"), (order_id,))
        row = _one(c)
        if not row:
            return False
        c.execute(_sql("UPDATE users SET balance = balance + ? WHERE user_id=?"),
                  (row["price"], row["user_id"]))
        return True


def refund_stale_orders(max_age_sec: int):
    """Juda uzoq osilib qolgan buyurtmalar (server qayta ishga tushib, ish yo'qolgan)
    pulini qaytaradi. Qaytarilganlar ro'yxatini beradi."""
    cutoff = int(time.time()) - max_age_sec
    with _cur() as c:
        c.execute(_sql(
            "UPDATE orders SET status='refunded' WHERE status IN ('new','processing') "
            "AND created < ? RETURNING id, user_id, price"), (cutoff,))
        rows = _all(c)
        for r in rows:
            c.execute(_sql("UPDATE users SET balance = balance + ? WHERE user_id=?"),
                      (r["price"], r["user_id"]))
        return rows


# ---------------- TO'LOV ----------------

def create_payment(user_id: int, amount: int) -> int:
    with _cur() as c:
        c.execute(_sql(
            "INSERT INTO payments(user_id,amount,status,created) "
            "VALUES(?,?,'pending',?) RETURNING id"),
            (user_id, amount, int(time.time())))
        return _one(c)["id"]


def get_payment(pay_id: int):
    with _cur() as c:
        c.execute(_sql("SELECT * FROM payments WHERE id=?"), (pay_id,))
        return _one(c)


def last_pending_payment(user_id: int):
    with _cur() as c:
        c.execute(_sql(
            "SELECT * FROM payments WHERE user_id=? AND status='pending' "
            "ORDER BY id DESC LIMIT 1"), (user_id,))
        return _one(c)


def decide_payment(pay_id: int, approve: bool):
    """Faqat 'pending' to'lovni bir marta o'zgartiradi. Tasdiqlansa balansga qo'shadi.
    Ikki marta bosilsa ham pul ikki marta qo'shilmaydi. Natija: to'lov dict yoki None."""
    new_status = "approved" if approve else "rejected"
    with _cur() as c:
        c.execute(_sql(
            "UPDATE payments SET status=? WHERE id=? AND status='pending' "
            "RETURNING id, user_id, amount"), (new_status, pay_id))
        pay = _one(c)
        if pay and approve:
            c.execute(_sql("UPDATE users SET balance = balance + ? WHERE user_id=?"),
                      (pay["amount"], pay["user_id"]))
        return pay


def pending_payments(limit: int = 20):
    with _cur() as c:
        c.execute(_sql(
            "SELECT * FROM payments WHERE status='pending' ORDER BY id DESC LIMIT ?"),
            (limit,))
        return _all(c)


def stats():
    with _cur() as c:
        c.execute("SELECT COUNT(*) AS n FROM users")
        users = _one(c)["n"]
        c.execute("SELECT COUNT(*) AS n FROM orders")
        orders = _one(c)["n"]
        c.execute("SELECT COALESCE(SUM(amount),0) AS s FROM payments WHERE status='approved'")
        income = _one(c)["s"]
        return {"users": users, "orders": orders, "income": income}
