import csv
import io
import json
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.calculations import MAX_VOLUME_DM3, MAX_WEIGHT_G, calculate_delivery
from app.database import (
    cancel_order_atomic,
    create_order_atomic,
    get_db,
    init_db,
    log_event,
    reset_demo_trips,
    transfer_order_atomic,
)

BASE_DIR = Path(__file__).resolve().parent.parent
app = FastAPI(title="Северный Завоз — Доставка грузов")
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

DISPATCH_USER = "dispatcher"
DISPATCH_PASS = "siberia2026"
SESSION_TOKEN = "siberia_auth_token_v2"


@app.on_event("startup")
def on_startup():
    init_db()


def is_dispatcher(request: Request) -> bool:
    return request.cookies.get("dispatch_session") == SESSION_TOKEN


@app.get("/", response_class=HTMLResponse)
def index_page(request: Request):
    with get_db() as conn:
        directions = conn.execute("SELECT * FROM directions ORDER BY id").fetchall()
        products = conn.execute("SELECT * FROM products WHERE active = 1 ORDER BY id").fetchall()
        trips = conn.execute(
            "SELECT t.*, d.name AS direction_name FROM trips t "
            "JOIN directions d ON d.id = t.direction_id "
            "WHERE t.status = 'open' ORDER BY t.id ASC"
        ).fetchall()

        return templates.TemplateResponse(
        request,
        "index.html",
        {
            "directions": directions,
            "products": products,
            "trips": trips,
        },
    )


@app.post("/api/calculate")
async def api_calculate(request: Request):
    data = await request.json()
    items = data.get("items", [])
    calc = calculate_delivery(items)
    return JSONResponse(
        {
            "total_weight_kg": calc.total_weight_kg,
            "total_volume_m3": calc.total_volume_m3,
            "goods_sum_rub": calc.goods_sum_rub,
            "delivery_cost_rub": calc.delivery_cost_rub,
            "total_sum_rub": calc.total_sum_rub,
            "billing_basis": calc.billing_basis,
        }
    )


@app.post("/api/orders")
async def api_create_order(request: Request):
    data = await request.json()
    direction_id = int(data.get("direction_id", 0))
    customer_name = str(data.get("customer_name", "")).strip()
    customer_contact = str(data.get("customer_contact", "")).strip()
    items = data.get("items", [])

    if not customer_name or not customer_contact:
        raise HTTPException(status_code=400, detail="Укажите имя и контакт заказчика.")

    valid_items = [i for i in items if int(i.get("qty", 0)) > 0]
    if not valid_items:
        raise HTTPException(status_code=400, detail="Добавьте хотя бы один товар или груз в заявку.")

    calc = calculate_delivery(valid_items)
    if calc.total_weight_g <= 0 or calc.total_volume_dm3 <= 0:
        raise HTTPException(status_code=400, detail="Вес и объём груза должны быть больше нуля.")

    try:
        with get_db() as conn:
            result = create_order_atomic(
                conn=conn,
                direction_id=direction_id,
                customer_name=customer_name,
                customer_contact=customer_contact,
                items=valid_items,
                calc=calc,
            )
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))

    return JSONResponse(
        {
            "ok": True,
            "code": result["code"],
            "trip_id": result["trip_id"],
            "departure_at": result["departure_at"],
            "total_sum_rub": calc.total_sum_rub,
            "delivery_cost_rub": calc.delivery_cost_rub,
            "billing_basis": calc.billing_basis,
        }
    )

@app.get("/track", response_class=HTMLResponse)
def track_page(request: Request, code: str = ""):
    order = None
    items = []

    clean_code = code.strip().upper()

    if clean_code:
        with get_db() as conn:
            order = conn.execute(
                "SELECT o.*, d.name AS direction_name, t.departure_at "
                "FROM orders o "
                "JOIN directions d ON d.id = o.direction_id "
                "JOIN trips t ON t.id = o.trip_id "
                "WHERE o.code = ?",
                (clean_code,),
            ).fetchone()

            if order:
                items = conn.execute(
                    "SELECT * FROM order_items WHERE order_id = ?",
                    (order["id"],)
                ).fetchall()

    return templates.TemplateResponse(
        request,
        "track.html",
        {
            "code": clean_code,
            "order": order,
            "items": items
        },
    )

@app.get("/dispatch/login", response_class=HTMLResponse)
def dispatch_login_page(request: Request, error: str = ""):
    if is_dispatcher(request):
        return RedirectResponse("/dispatch", status_code=303)
    return templates.TemplateResponse(request, "login.html", {"error": error})



@app.post("/dispatch/login")
def dispatch_login_post(username: str = Form(...), password: str = Form(...)):
    if username == DISPATCH_USER and password == DISPATCH_PASS:
        resp = RedirectResponse("/dispatch", status_code=303)
        resp.set_cookie("dispatch_session", SESSION_TOKEN, httponly=True, samesite="lax")
        return resp
    return RedirectResponse("/dispatch/login?error=1", status_code=303)


@app.get("/dispatch/logout")
def dispatch_logout():
    resp = RedirectResponse("/dispatch/login", status_code=303)
    resp.delete_cookie("dispatch_session")
    return resp


@app.get("/dispatch", response_class=HTMLResponse)
def dispatch_page(request: Request, msg: str = "", err: str = ""):
    if not is_dispatcher(request):
        return RedirectResponse("/dispatch/login", status_code=303)

    with get_db() as conn:
        directions = conn.execute("SELECT * FROM directions ORDER BY id").fetchall()
        trips = conn.execute(
            "SELECT t.*, d.name AS direction_name FROM trips t "
            "JOIN directions d ON d.id = t.direction_id "
            "ORDER BY t.id ASC"
        ).fetchall()
        orders = conn.execute("SELECT * FROM orders ORDER BY id DESC").fetchall()
        products = conn.execute("SELECT * FROM products ORDER BY id ASC").fetchall()
        logs = conn.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT 20").fetchall()

        orders_by_trip = {}
        active_orders = [o for o in orders if o["status"] == "confirmed"]
        for o in orders:
            orders_by_trip.setdefault(o["trip_id"], []).append(o)

        kpi = {
            "revenue": sum(o["total_sum_rub"] for o in active_orders),
            "active_count": len(active_orders),
            "total_weight_kg": round(sum(o["total_weight_g"] for o in active_orders) / 1000, 1),
            "open_trips": sum(1 for t in trips if t["status"] == "open"),
        }

    return templates.TemplateResponse(
        request,
        "dispatch.html",
        {
            "directions": directions,
            "trips": trips,
            "products": products,
            "orders_by_trip": orders_by_trip,
            "logs": logs,
            "kpi": kpi,
            "msg": msg,
            "err": err,
        },
    )




@app.post("/dispatch/trips/create")
def dispatch_create_trip(
    request: Request,
    direction_id: int = Form(...),
    departure_at: str = Form(...),
):
    if not is_dispatcher(request):
        return RedirectResponse("/dispatch/login", status_code=303)

    dt_clean = departure_at.replace("T", " ").strip()
    try:
        dt_obj = datetime.strptime(dt_clean, "%Y-%m-%d %H:%M")
        formatted_dt = dt_obj.strftime("%d.%m.%Y %H:%M")
    except ValueError:
        formatted_dt = dt_clean

    with get_db() as conn:
        conn.execute(
            "INSERT INTO trips (direction_id, departure_at, max_weight_g, max_volume_dm3, status) "
            "VALUES (?, ?, ?, ?, 'open')",
            (direction_id, formatted_dt, MAX_WEIGHT_G, MAX_VOLUME_DM3),
        )
        log_event(conn, "TRIP_CREATED", f"Создан рейс на {formatted_dt}")

    return RedirectResponse("/dispatch?msg=Рейс+успешно+создан", status_code=303)


@app.post("/dispatch/products/create")
def dispatch_create_product(
    request: Request,
    name: str = Form(...),
    unit: str = Form(...),
    price_rub: int = Form(...),
    weight_kg: float = Form(...),
    volume_m3: float = Form(...),
    image_url: str = Form("/static/img/canned.svg"),
):
    if not is_dispatcher(request):
        return RedirectResponse("/dispatch/login", status_code=303)

    weight_g = max(1, int(round(weight_kg * 1000)))
    volume_dm3 = max(1, int(round(volume_m3 * 1000)))

    with get_db() as conn:
        conn.execute(
            "INSERT INTO products (name, unit, price_rub, weight_g, volume_dm3, image_url) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (name.strip(), unit.strip(), price_rub, weight_g, volume_dm3, image_url),
        )
        log_event(conn, "PRODUCT_ADDED", f"Добавлен товар: {name.strip()}")

    return RedirectResponse("/dispatch?msg=Товар+добавлен+на+витрину", status_code=303)


@app.post("/dispatch/orders/{order_id}/cancel")
def dispatch_cancel_order(request: Request, order_id: int):
    if not is_dispatcher(request):
        return RedirectResponse("/dispatch/login", status_code=303)
    try:
        with get_db() as conn:
            cancel_order_atomic(conn, order_id)
        return RedirectResponse("/dispatch?msg=Заявка+отменена,+место+освобождено", status_code=303)
    except ValueError as e:
        return RedirectResponse(f"/dispatch?err={e}", status_code=303)


@app.post("/dispatch/orders/{order_id}/transfer")
def dispatch_transfer_order(request: Request, order_id: int, target_trip_id: int = Form(...)):
    if not is_dispatcher(request):
        return RedirectResponse("/dispatch/login", status_code=303)
    try:
        with get_db() as conn:
            transfer_order_atomic(conn, order_id, target_trip_id)
        return RedirectResponse("/dispatch?msg=Заявка+перенесена+на+новый+рейс", status_code=303)
    except ValueError as e:
        return RedirectResponse(f"/dispatch?err={e}", status_code=303)


@app.post("/dispatch/demo/reset")
def dispatch_demo_reset(request: Request):
    if not is_dispatcher(request):
        return RedirectResponse("/dispatch/login", status_code=303)
    with get_db() as conn:
        reset_demo_trips(conn)
    return RedirectResponse("/dispatch?msg=Демо-сценарий+сброшен", status_code=303)



@app.get("/dispatch/trips/{trip_id}/export.csv")
def dispatch_export_csv(request: Request, trip_id: int):
    if not is_dispatcher(request):
        raise HTTPException(status_code=403, detail="Необходима авторизация")

    with get_db() as conn:
        orders = conn.execute(
            "SELECT * FROM orders WHERE trip_id = ? AND status = 'confirmed' ORDER BY id ASC",
            (trip_id,),
        ).fetchall()

    output = io.StringIO()
    writer = csv.writer(output, delimiter=";")

    writer.writerow([
        "Код заявки",
        "Заказчик",
        "Контакт",
        "Вес (кг)",
        "Объём (м3)",
        "Сумма (руб)",
        "Тариф",
    ])

    for o in orders:
        weight = f'{o["total_weight_g"] / 1000:.3f}'.replace(".", ",")
        volume = f'{o["total_volume_dm3"] / 1000:.3f}'.replace(".", ",") + " м3"

        writer.writerow([
            o["code"],
            o["customer_name"],
            o["customer_contact"],
            weight,
            volume,
            o["total_sum_rub"],
            "По весу" if o["billing_basis"] == "weight" else "По объёму",
        ])

    csv_bytes = ("\ufeff" + output.getvalue()).encode("utf-8")

    return StreamingResponse(
        io.BytesIO(csv_bytes),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition":
                f"attachment; filename=manifest_trip_{trip_id}.csv"
        },
    )


@app.post("/dispatch/trips/{trip_id}/close")
def dispatch_close_trip(request: Request, trip_id: int):
    if not is_dispatcher(request):
        return RedirectResponse("/dispatch/login", status_code=303)
    with get_db() as conn:
        conn.execute("UPDATE trips SET status = 'closed' WHERE id = ?", (trip_id,))
        log_event(conn, "TRIP_CLOSED", f"Рейс #{trip_id} закрыт и отправлен в путь")
    return RedirectResponse("/dispatch?msg=Рейс+закрыт+и+отправлен", status_code=303)

@app.post("/dispatch/products/{product_id}/toggle")
def dispatch_toggle_product(request: Request, product_id: int):
    if not is_dispatcher(request):
        return RedirectResponse("/dispatch/login", status_code=303)
    with get_db() as conn:
        row = conn.execute("SELECT name, active FROM products WHERE id = ?", (product_id,)).fetchone()
        if row:
            new_state = 0 if row["active"] == 1 else 1
            conn.execute("UPDATE products SET active = ? WHERE id = ?", (new_state, product_id))
            action_txt = "возвращён на витрину" if new_state == 1 else "скрыт с витрины"
            log_event(conn, "PRODUCT_TOGGLED", f"Товар «{row['name']}» {action_txt}")
    return RedirectResponse("/dispatch?msg=Статус+товара+обновлён", status_code=303)


