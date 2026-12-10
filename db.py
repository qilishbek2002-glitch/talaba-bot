"""
db.py — SQLite ma'lumotlar bazasi: foydalanuvchilar, balans, buyurtmalar, to'lovlar.
"""
import sqlite3
import time
import threading

import config

_lock = threading.Lock()


def _conn():
    c = sqlite3.connect(config.DB_PATH)
    c.row_factory = sqlite3.Row
    return c


def init():
    with _lock, _conn() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            user_id     INTEGER PRIMARY KEY,
            username    TEXT,
            full_name   TEXT,
            balance     INTEGER DEFAULT 0,
            lang        TEXT DEFAULT 'uz',
            referred_by INTEGER,
            invited     INTEGER DEFAULT 0,
            created     INTEGER
        );
        CREATE TABLE IF NOT EXISTS orders (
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
        );
        CREATE TABLE IF NOT EXISTS payments (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id   INTEGER,
            amount    INTEGER,
            status    TEXT DEFAULT 'pending',  -- pending/approved/rejected
            created   INTEGER
        );
        """)


def get_user(user_id: int):
    with _lock, _conn() as c:
        row = c.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()
        return dict(row) if row else None


def ensure_user(user_id: int, username: str = "", full_name: str = "") -> bool:
    """Foydalanuvchini qo'shadi/yangilaydi. Yangi bo'lsa True qaytaradi."""
    with _lock, _conn() as c:
        row = c.execute("SELECT user_id FROM users WHERE user_id=?", (user_id,)).fetchone()
        if not row:
            c.execute(
                "INSERT INTO users(user_id,username,full_name,balance,created) VALUES(?,?,?,0,?)",
                (user_id, username, full_name, int(time.time())),
            )
            return True
        c.execute("UPDATE users SET username=?, full_name=? WHERE user_id=?",
                  (username, full_name, user_id))
        return False


def set_referrer(user_id: int, referrer_id: int) -> bool:
    """Taklif qilgan odamni belgilaydi (bir marta). Belgilansa True."""
    with _lock, _conn() as c:
        row = c.execute("SELECT referred_by FROM users WHERE user_id=?", (user_id,)).fetchone()
        if not row or row["referred_by"] is not None:
            return False
        c.execute("UPDATE users SET referred_by=? WHERE user_id=?", (referrer_id, user_id))
        c.execute("UPDATE users SET invited = invited + 1 WHERE user_id=?", (referrer_id,))
        return True


def get_balance(user_id: int) -> int:
    u = get_user(user_id)
    return u["balance"] if u else 0


def add_balance(user_id: int, amount: int):
    with _lock, _conn() as c:
        c.execute("UPDATE users SET balance = balance + ? WHERE user_id=?",
                  (amount, user_id))


def deduct_balance(user_id: int, amount: int) -> bool:
    """Yetarli bo'lsa yechadi va True qaytaradi; bo'lmasa False."""
    with _lock, _conn() as c:
        row = c.execute("SELECT balance FROM users WHERE user_id=?", (user_id,)).fetchone()
        if not row or row["balance"] < amount:
            return False
        c.execute("UPDATE users SET balance = balance - ? WHERE user_id=?",
                  (amount, user_id))
        return True


def create_order(user_id, order: dict, price: int) -> int:
    with _lock, _conn() as c:
        cur = c.execute(
            "INSERT INTO orders(user_id,type,subject,topic,pages,price,lang,status,created) "
            "VALUES(?,?,?,?,?,?,?,'new',?)",
            (user_id, order.get("type"), order.get("subject"), order.get("topic"),
             int(order.get("pages", 0)), price, order.get("language", "uz"),
             int(time.time())),
        )
        return cur.lastrowid


def set_order_status(order_id: int, status: str):
    with _lock, _conn() as c:
        c.execute("UPDATE orders SET status=? WHERE id=?", (status, order_id))


def create_payment(user_id: int, amount: int) -> int:
    with _lock, _conn() as c:
        cur = c.execute(
            "INSERT INTO payments(user_id,amount,status,created) VALUES(?,?,'pending',?)",
            (user_id, amount, int(time.time())),
        )
        return cur.lastrowid


def get_payment(pay_id: int):
    with _lock, _conn() as c:
        row = c.execute("SELECT * FROM payments WHERE id=?", (pay_id,)).fetchone()
        return dict(row) if row else None


def set_payment_status(pay_id: int, status: str):
    with _lock, _conn() as c:
        c.execute("UPDATE payments SET status=? WHERE id=?", (status, pay_id))


def stats():
    with _lock, _conn() as c:
        users = c.execute("SELECT COUNT(*) n FROM users").fetchone()["n"]
        orders = c.execute("SELECT COUNT(*) n FROM orders").fetchone()["n"]
        income = c.execute(
            "SELECT COALESCE(SUM(amount),0) s FROM payments WHERE status='approved'"
        ).fetchone()["s"]
        return {"users": users, "orders": orders, "income": income}
