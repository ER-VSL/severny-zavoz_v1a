from pathlib import Path
from docx import Document
from docx.shared import Pt

BASE_DIR = Path(__file__).resolve().parent
IMG_DIR = BASE_DIR / "static" / "img"
DOCS_DIR = BASE_DIR / "docs"

def create_svg_icons():
    IMG_DIR.mkdir(parents=True, exist_ok=True)
    icons = {
        "oil.svg": ("#fef08a", "#ca8a04", "МАСЛО"),
        "eggs.svg": ("#ffedd5", "#ea580c", "ЯЙЦО"),
        "flour.svg": ("#e0f2fe", "#0284c7", "МУКА"),
        "sugar.svg": ("#f3e8ff", "#7e22ce", "САХАР"),
        "canned.svg": ("#fee2e2", "#dc2626", "ГОСТ"),
        "insulation.svg": ("#dcfce7", "#15803d", "УТЕПЛ."),
    }
    s = chr(47)
    ns = f"http:{s}{s}www.w3.org{s}2000{s}svg"

    for filename, (bg, fg, label) in icons.items():
        svg = (
            f'<svg xmlns="{ns}" viewBox="0 0 80 80">'
            f'<rect width="80" height="80" rx="14" fill="{bg}"/>'
            f'<rect x="14" y="18" width="52" height="44" rx="8" fill="#ffffff" stroke="{fg}" stroke-width="3"/>'
            f'<text x="40" y="45" font-family="Arial, sans-serif" font-size="11" font-weight="bold" '
            f'fill="{fg}" text-anchor="middle">{label}</text>'
            f'</svg>'
        )
        (IMG_DIR / filename).write_text(svg, encoding="utf-8")


def add_table(doc, headers, rows):
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    hdr_cells = table.rows[0].cells
    for idx, text in enumerate(headers):
        hdr_cells[idx].text = text
        for p in hdr_cells[idx].paragraphs:
            for r in p.runs:
                r.bold = True
    for row in rows:
        cells = table.add_row().cells
        for idx, val in enumerate(row):
            cells[idx].text = str(val)
    doc.add_paragraph("")

def generate_tz():
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    doc = Document()
    doc.styles["Normal"].font.name = "Times New Roman"
    doc.styles["Normal"].font.size = Pt(12)

    doc.add_heading("ТЕХНИЧЕСКОЕ ЗАДАНИЕ", level=0)
    doc.add_paragraph("На разработку веб-информационной системы «Северный Завоз: расчёт стоимости и бронирование грузовых рейсов в северные улусы» (Кейс №2).")
    doc.add_paragraph("Специальность: 09.02.07 Информационные системы и программирование")
    doc.add_paragraph("Выполнил: _________________________ (Группа: _________) | Колледж: _________________________")

    doc.add_heading("1. Назначение и цели создания системы", level=1)
    doc.add_paragraph("Система автоматизирует приём оптовых и сборных заявок на грузоперевозки из г. Якутска в северные улусы. Главная задача — исключить перегруз транспорта за счёт контроля двух ограничений фуры (4 000 кг и 16 м3) и обеспечить прозрачный расчёт тарифа по большему параметру (100 руб/кг или 25 000 руб/м3).")

    doc.add_heading("2. Сравнительный анализ существующих аналогов", level=1)
    add_table(
        doc,
        ["Критерий", "СДЭК / Почта России", "Деловые Линии", "ИС «Северный Завоз»"],
        [
            ["Контроль двойного лимита (кг + м3)", "Нет (приём без привязки к вместимости фуры)", "Частично (через менеджера при заказе фуры)", "Да, автоматический контроль в реальном времени"],
            ["Витрина товаров + свой груз", "Нет (только ввод габаритов)", "Нет (только калькулятор)", "Да, каталог с весом/объёмом + свой груз"],
            ["Автоперенос на следующий рейс", "Нет", "Ручное согласование по телефону", "Да, автоподбор ближайшего рейса с квотой"],
            ["Автономная работа без внешнего API", "Нет (облачный сервис)", "Нет (облачный сервис)", "Да, локальный стек Python + FastAPI + SQLite"],
        ],
    )
    doc.add_heading("3. Матрица ролей и разграничение доступа", level=1)
    add_table(
        doc,
        ["Роль", "Маршруты (URL)", "Доступные действия и видимость данных"],
        [
            ["Заказчик (Клиент)", "/ (Витрина),\n/track (Поиск заявки)", "Просмотр открытых рейсов и остатков (кг и м3); выбор товаров из каталога; добавление своего груза; онлайн-расчёт цены; оформление заявки; проверка статуса по коду ORD-XXXXXX. Не видит контакты других клиентов и панель управления."],
            ["Диспетчер (Администратор)", "/dispatch/login,\n/dispatch,\n/dispatch/trips/{id}/export.csv", "Авторизация; создание рейсов; добавление товаров на витрину; просмотр прогресса загрузки фур; отмена заявок с возвратом квоты; перенос заявок между рейсами одного направления; выгрузка CSV-манифеста; просмотр журнала аудита."],
        ],
    )

    doc.add_heading("4. Пошаговые пользовательские сценарии (Use Cases)", level=1)
    doc.add_paragraph("Сценарий 1. Оформление заявки заказчиком:")
    doc.add_paragraph("1) Клиент на странице / выбирает направление и указывает количество товаров из каталога или добавляет свой груз (название, кол-во, вес 1 места в кг, объём 1 места в м3).")
    doc.add_paragraph("2) Система через POST /api/calculate рассчитывает вес, объём, сумму товаров, стоимость доставки max(вес*100, объём*25000) и указывает, по какому параметру выполнен расчёт.")
    doc.add_paragraph("3) Клиент вводит имя и контакт и нажимает «Подтвердить заявку». Система в транзакции BEGIN IMMEDIATE находит первый открытый рейс выбранного направления с достаточным остатком веса и объёма.")
    doc.add_paragraph("4) Если на рейсе №1 места не хватает, заявка автоматически назначается на рейс №2, списывает квоту и получает трек-код ORD-XXXXXX.")

    doc.add_paragraph("Сценарий 2. Перенос и отмена заявки диспетчером:")
    doc.add_paragraph("1) Диспетчер входит по адресу /dispatch/login и открывает /dispatch.")
    doc.add_paragraph("2) При отмене заявки (POST /dispatch/orders/{id}/cancel) статус меняется на cancelled, а вес и объём возвращаются в остаток рейса.")
    doc.add_paragraph("3) При переносе заявки (POST /dispatch/orders/{id}/transfer) проверяется совпадение направления и наличие места на целевом рейсе, после чего квоты пересчитываются.")

    doc.add_heading("5. Дополнительные функции сверх базового ТЗ", level=1)
    features = [
        "Целочисленная арифметика хранения (вес в граммах, объём в дм3) без ошибок округления float.",
        "Атомарные транзакции SQLite (BEGIN IMMEDIATE + условный UPDATE) для защиты от гонки запросов.",
        "Живой калькулятор тарифа (/api/calculate) с индикацией расчёта по весу или объёму.",
        "Защита от переноса заявки на рейс другого направления.",
        "Добавление новых товаров на витрину прямо из кабинета диспетчера.",
        "Экспорт погрузочного манифеста в CSV (UTF-8 BOM) и журнал аудита всех действий.",
    ]
    for f in features:
        doc.add_paragraph(f, style="List Bullet")

    doc.save(DOCS_DIR / "ТЗ_Кейс_2.docx")

def generate_report():
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    doc = Document()
    doc.styles["Normal"].font.name = "Times New Roman"
    doc.styles["Normal"].font.size = Pt(12)

    doc.add_heading("ОТЧЁТ О ВЫПОЛНЕНИИ УЧЕБНОЙ ПРАКТИКИ", level=0)
    doc.add_paragraph("Учебная практика: 08.12.2026 — 24.12.2026 | Специальность: 09.02.07 Информационные системы и программирование")
    doc.add_paragraph("Тема: Веб-система расчёта стоимости и бронирования грузоперевозок в северные улусы (Кейс №2)")
    doc.add_paragraph("Студент: _________________________ | Группа: _________")
    doc.add_paragraph("Руководитель практики: Абрамов Павел _________________________")

    doc.add_heading("1. Цель и задачи практики", level=1)
    doc.add_paragraph("Целью работы является разработка и тестирование информационной системы для автоматизации грузоперевозок из г. Якутска в северные улусы с использованием SQLite (6 таблиц), FastAPI и шаблонизатора Jinja2.")

    doc.add_heading("2. Архитектура проекта", level=1)
    doc.add_paragraph("Бизнес-логика расчётов вынесена в app/calculations.py, транзакционная работа с БД — в app/database.py, маршруты и API — в app/main.py, HTML-шаблоны — в templates/, стили и графика — в static/.")

    doc.add_heading("3. Демонстрация работы системы (скриншоты)", level=1)
    doc.add_paragraph("[ВСТАВЬТЕ СКРИНШОТ 1: Оптовая витрина с выбранными товарами и расчётом стоимости доставки]")
    doc.add_paragraph("[ВСТАВЬТЕ СКРИНШОТ 2: Карточка подтверждённой заявки на странице /track с назначенным рейсом]")
    doc.add_paragraph("[ВСТАВЬТЕ СКРИНШОТ 3: Кабинет диспетчера /dispatch с прогресс-барами загрузки рейсов №1 и №2]")

    doc.add_heading("4. Заключение", level=1)
    doc.add_paragraph("Разработанный веб-сервис полностью решает задачи Кейса №2, контролирует двойные ограничения транспорта и прошёл тестирование граничных случаев.")

    doc.save(DOCS_DIR / "Отчет_Кейс_2.docx")

if __name__ == "__main__":
    create_svg_icons()
    generate_tz()
    generate_report()
    print("Готово! Созданы SVG-иконки и документы в папке docs/.")
