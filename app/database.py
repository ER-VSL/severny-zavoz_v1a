import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

from app.calculations import MAX_VOLUME_DM3, MAX_WEIGHT_G

DB_PATH = Path(__file__).resolve().parent.parent / "delivery.db"


@contextmanager
def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def log_event(conn: sqlite3.Connection, action: str, details: str):
    now = datetime.now().strftime("%d.%m.%Y %H:%M:%S")
    conn.execute(
        "INSERT INTO audit_log (created_at, action, details) VALUES (?, ?, ?)",
        (now, action, details),
    )


def init_db():
    with get_db() as conn:
        conn.executescript(
            "CREATE TABLE IF NOT EXISTS directions ("
            "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
            "  name TEXT NOT NULL UNIQUE"
            ");"
            "CREATE TABLE IF NOT EXISTS products ("
            "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
            "  name TEXT NOT NULL,"
            "  unit TEXT NOT NULL,"
            "  price_rub INTEGER NOT NULL,"
            "  weight_g INTEGER NOT NULL,"
            "  volume_dm3 INTEGER NOT NULL,"
            "  image_url TEXT NOT NULL,"
            "  active INTEGER NOT NULL DEFAULT 1"
            ");"
            "CREATE TABLE IF NOT EXISTS trips ("
            "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
            "  direction_id INTEGER NOT NULL,"
            "  departure_at TEXT NOT NULL,"
            "  max_weight_g INTEGER NOT NULL,"
            "  max_volume_dm3 INTEGER NOT NULL,"
            "  used_weight_g INTEGER NOT NULL DEFAULT 0,"
            "  used_volume_dm3 INTEGER NOT NULL DEFAULT 0,"
            "  status TEXT NOT NULL DEFAULT 'open',"
            "  FOREIGN KEY (direction_id) REFERENCES directions(id)"
            ");"
            "CREATE TABLE IF NOT EXISTS orders ("
            "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
            "  code TEXT NOT NULL UNIQUE,"
            "  direction_id INTEGER NOT NULL,"
            "  trip_id INTEGER NOT NULL,"
            "  customer_name TEXT NOT NULL,"
            "  customer_contact TEXT NOT NULL,"
            "  total_weight_g INTEGER NOT NULL,"
            "  total_volume_dm3 INTEGER NOT NULL,"
            "  goods_sum_rub INTEGER NOT NULL,"
            "  delivery_cost_rub INTEGER NOT NULL,"
            "  total_sum_rub INTEGER NOT NULL,"
            "  billing_basis TEXT NOT NULL,"
            "  status TEXT NOT NULL DEFAULT 'confirmed',"
            "  created_at TEXT NOT NULL,"
            "  FOREIGN KEY (direction_id) REFERENCES directions(id),"
            "  FOREIGN KEY (trip_id) REFERENCES trips(id)"
            ");"
            "CREATE TABLE IF NOT EXISTS order_items ("
            "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
            "  order_id INTEGER NOT NULL,"
            "  title TEXT NOT NULL,"
            "  qty INTEGER NOT NULL,"
            "  weight_g INTEGER NOT NULL,"
            "  volume_dm3 INTEGER NOT NULL,"
            "  price_rub INTEGER NOT NULL,"
            "  is_custom INTEGER NOT NULL DEFAULT 0,"
            "  FOREIGN KEY (order_id) REFERENCES orders(id) ON DELETE CASCADE"
            ");"
            "CREATE TABLE IF NOT EXISTS audit_log ("
            "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
            "  created_at TEXT NOT NULL,"
            "  action TEXT NOT NULL,"
            "  details TEXT NOT NULL"
            ");"
        )

        if conn.execute("SELECT COUNT(*) FROM directions").fetchone()[0] == 0:
            directions = [
                ("Якутск — Нижний Бестях и северные улусы",),
                ("Якутск — Верхоянск (зимник)",),
                ("Якутск — Среднеколымск (арктический рейс)",),
            ]
            conn.executemany("INSERT INTO directions (name) VALUES (?)", directions)

        if conn.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 0:
            products = [
                ("Масло Sunny Gold (ящик 12 бут.)", "ящик", 1800, 12000, 40, "/static/img/oil.svg"),
                ("Яйца куриные С1 (десяток 10 шт)", "десяток", 120, 750, 5, "/static/img/eggs.svg"),
                ("Мука пшеничная в/с (мешок 50 кг)", "мешок", 2400, 50000, 75, "/static/img/flour.svg"),
                ("Сахар-песок (мешок 25 кг)", "мешок", 1950, 25000, 32, "/static/img/sugar.svg"),
                ("Тушёнка говяжья ГОСТ (коробка 24 б.)", "коробка", 4320, 10500, 22, "/static/img/canned.svg"),
                ("Утеплитель базальтовый (упаковка)", "упаковка", 1350, 14000, 280, "/static/img/insulation.svg"),
            ]
            conn.executemany(
                "INSERT INTO products (name, unit, price_rub, weight_g, volume_dm3, image_url) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                products,
            )

        if conn.execute("SELECT COUNT(*) FROM trips").fetchone()[0] == 0:
            reset_demo_trips(conn)


def reset_demo_trips(conn: sqlite3.Connection):
    conn.execute("DELETE FROM order_items")
    conn.execute("DELETE FROM orders")
    conn.execute("DELETE FROM trips")

    dir_id = conn.execute("SELECT id FROM directions ORDER BY id LIMIT 1").fetchone()["id"]
    now = datetime.now()
    t1 = (now + timedelta(days=7)).strftime("%d.%m.%Y %H:%M")
    t2 = (now + timedelta(days=14)).strftime("%d.%m.%Y %H:%M")

    conn.execute(
        "INSERT INTO trips (direction_id, departure_at, max_weight_g, max_volume_dm3, used_weight_g, used_volume_dm3, status) "
        "VALUES (?, ?, ?, ?, ?, ?, 'open')",
        (dir_id, t1, MAX_WEIGHT_G, MAX_VOLUME_DM3, 3900 * 1000, 15850),
    )
    conn.execute(
        "INSERT INTO trips (direction_id, departure_at, max_weight_g, max_volume_dm3, used_weight_g, used_volume_dm3, status) "
        "VALUES (?, ?, ?, ?, 0, 0, 'open')",
        (dir_id, t2, MAX_WEIGHT_G, MAX_VOLUME_DM3),
    )
    log_event(conn, "DEMO_RESET", "Созданы 2 рейса: #1 (остаток 100 кг / 0.15 м3), #2 (свободен)")
def create_order_atomic(
    conn: sqlite3.Connection,
    direction_id: int,
    customer_name: str,
    customer_contact: str,
    items: list[dict],
    calc,
) -> dict:
    conn.execute("BEGIN IMMEDIATE")

    trips = conn.execute(
        "SELECT * FROM trips WHERE direction_id = ? AND status = 'open' ORDER BY id ASC",
        (direction_id,),
    ).fetchall()

    chosen_trip = None
    for trip in trips:
        free_w = trip["max_weight_g"] - trip["used_weight_g"]
        free_v = trip["max_volume_dm3"] - trip["used_volume_dm3"]
        if free_w >= calc.total_weight_g and free_v >= calc.total_volume_dm3:
            chosen_trip = trip
            break

    if not chosen_trip:
        raise ValueError("На выбранном направлении нет открытого рейса с достаточным свободным местом.")

    res = conn.execute(
        "UPDATE trips "
        "SET used_weight_g = used_weight_g + ?, used_volume_dm3 = used_volume_dm3 + ? "
        "WHERE id = ? AND status = 'open' "
        "AND (max_weight_g - used_weight_g) >= ? "
        "AND (max_volume_dm3 - used_volume_dm3) >= ?",
        (
            calc.total_weight_g,
            calc.total_volume_dm3,
            chosen_trip["id"],
            calc.total_weight_g,
            calc.total_volume_dm3,
        ),
    )
    if res.rowcount == 0:
        raise ValueError("Место на рейсе только что заняли. Попробуйте оформить заявку повторно.")

    code = f"ORD-{uuid.uuid4().hex[:6].upper()}"
    created_at = datetime.now().strftime("%d.%m.%Y %H:%M")

    cur = conn.execute(
        "INSERT INTO orders ("
        "  code, direction_id, trip_id, customer_name, customer_contact, "
        "  total_weight_g, total_volume_dm3, goods_sum_rub, "
        "  delivery_cost_rub, total_sum_rub, billing_basis, status, created_at"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'confirmed', ?)",
        (
            code,
            direction_id,
            chosen_trip["id"],
            customer_name,
            customer_contact,
            calc.total_weight_g,
            calc.total_volume_dm3,
            calc.goods_sum_rub,
            calc.delivery_cost_rub,
            calc.total_sum_rub,
            calc.billing_basis,
            created_at,
        ),
    )
    order_id = cur.lastrowid

    for item in items:
        if int(item["qty"]) <= 0:
            continue
        conn.execute(
            "INSERT INTO order_items (order_id, title, qty, weight_g, volume_dm3, price_rub, is_custom) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                order_id,
                item["title"],
                int(item["qty"]),
                int(item["weight_g"]),
                int(item["volume_dm3"]),
                int(item.get("price_rub", 0)),
                int(item.get("is_custom", 0)),
            ),
        )

    log_event(
        conn,
        "ORDER_CONFIRMED",
        f"{code} на рейс #{chosen_trip['id']} ({calc.total_weight_kg} кг, {calc.total_volume_m3} м3)",
    )
    return {"code": code, "trip_id": chosen_trip["id"], "departure_at": chosen_trip["departure_at"]}


def cancel_order_atomic(conn: sqlite3.Connection, order_id: int):
    conn.execute("BEGIN IMMEDIATE")
    order = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    if not order:
        raise ValueError("Заявка не найдена.")
    if order["status"] == "cancelled":
        raise ValueError("Заявка уже отменена.")

    conn.execute("UPDATE orders SET status = 'cancelled' WHERE id = ?", (order_id,))
    conn.execute(
        "UPDATE trips "
        "SET used_weight_g = MAX(0, used_weight_g - ?), used_volume_dm3 = MAX(0, used_volume_dm3 - ?) "
        "WHERE id = ?",
        (order["total_weight_g"], order["total_volume_dm3"], order["trip_id"]),
    )
    w_kg = order["total_weight_g"] / 1000
    v_m3 = order["total_volume_dm3"] / 1000
    log_event(conn, "ORDER_CANCELLED", f"{order['code']}: возвращено {w_kg} кг, {v_m3} м3")


def transfer_order_atomic(conn: sqlite3.Connection, order_id: int, target_trip_id: int):
    conn.execute("BEGIN IMMEDIATE")
    order = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    if not order or order["status"] != "confirmed":
        raise ValueError("Можно переносить только подтверждённую заявку.")
    if order["trip_id"] == target_trip_id:
        raise ValueError("Заявка уже назначена на этот рейс.")

    target = conn.execute("SELECT * FROM trips WHERE id = ?", (target_trip_id,)).fetchone()
    if not target or target["status"] != "open":
        raise ValueError("Целевой рейс недоступен.")

    if target["direction_id"] != order["direction_id"]:
        raise ValueError("Нельзя перенести заявку на рейс другого направления.")

    res = conn.execute(
        "UPDATE trips "
        "SET used_weight_g = used_weight_g + ?, used_volume_dm3 = used_volume_dm3 + ? "
        "WHERE id = ? AND status = 'open' "
        "AND (max_weight_g - used_weight_g) >= ? "
        "AND (max_volume_dm3 - used_volume_dm3) >= ?",
        (
            order["total_weight_g"],
            order["total_volume_dm3"],
            target_trip_id,
            order["total_weight_g"],
            order["total_volume_dm3"],
        ),
    )
    if res.rowcount == 0:
        raise ValueError("На выбранном рейсе недостаточно места по весу или объёму.")

    conn.execute(
        "UPDATE trips "
        "SET used_weight_g = MAX(0, used_weight_g - ?), used_volume_dm3 = MAX(0, used_volume_dm3 - ?) "
        "WHERE id = ?",
        (order["total_weight_g"], order["total_volume_dm3"], order["trip_id"]),
    )
    conn.execute("UPDATE orders SET trip_id = ? WHERE id = ?", (target_trip_id, order_id))
    log_event(
        conn,
        "ORDER_TRANSFERRED",
        f"{order['code']} перенесена с рейса #{order['trip_id']} на рейс #{target_trip_id}",
    )
