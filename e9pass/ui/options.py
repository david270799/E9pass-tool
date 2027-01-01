"""Что показывать в программе: включатели раздела «Настройки». По умолчанию включено все."""

from .state import _settings

# раздел → (заголовок, пояснение, [(ключ, название, подсказка)])
SECTIONS = {
    "menu": ("Меню слева", "Чего нет в работе — уберите, в меню останется только нужное.", [
        ("menu_intake", "Приемка архивов", ""),
        ("menu_print", "Печать отчетности", ""),
        ("menu_reshoot", "Плохие фото ID", ""),
        ("menu_training", "Обучение OCR", ""),
        ("menu_contracts", "Договоры → Excel", ""),
        ("menu_data", "Данные клиентов", "отдельное узкое окно для копирования"),
        ("menu_chrome", "Открыть Chrome", "маршрут KICA → Хомтакс → страховка"),
        ("menu_extension", "Расширение Chrome", "ссылка внизу меню"),
    ]),
    "home": ("Главный экран", "", [
        ("home_tiles", "Плитки со счетчиками", "сколько получено, в процессе, собрано, готово"),
        ("home_docs", "Фильтр по документу", "у кого есть договор, страховка и другие, а у кого нет"),
        ("home_import", "Импорт реестра", ""),
        ("home_transfer", "Передать / Принять клиентов", "файлы .e9pay для коллеги"),
    ]),
    "client": ("Карточка клиента", "", [
        ("client_arrows", "Стрелки ‹ › к соседнему клиенту", "и с клавиатуры: Alt + ← / →"),
        ("client_report", "Отчет OCR", ""),
        ("client_take", "Забрать", "маршрут в Chrome забирает документы сам"),
        ("client_bank", "Банк и счет", ""),
        ("client_notreg", "Отметка «Не зарег.»", ""),
        ("client_delete", "Удалить клиента", ""),
    ]),
    "scan": ("Редактор скана", "Помощники при выравнивании ID-карты.", [
        ("scan_finder", "Новый поиск углов", "настроен по вашим фото, помогает и чтению номера; выключите — будет прежний способ"),
        ("scan_loupe", "Лупа у точки", "увеличенный угол, пока тянете точку"),
        ("scan_magnet", "Магнит к краю карты", "отпустили точку рядом с краем — встанет точно на него; с Ctrl не прилипает"),
        ("scan_sides", "Точки на сторонах", "двигают сразу всю сторону"),
        ("scan_fill", "Дорисовка обрезанного края", "точку можно вывести за край фото до 5% стороны"),
        ("scan_clean", "Убирать полоску стола по краю", "подтягивает скан к настоящему краю карты"),
        ("scan_exact", "Точные пропорции ID-карты", "85,6 × 54 мм, скан не растянут"),
    ]),
}


def on(key: str) -> bool:
    return _settings().value(f"show/{key}", True, type=bool)


def set_on(key: str, value: bool):
    _settings().setValue(f"show/{key}", bool(value))


# ------------------------------------------------------------ с чего начинает редактор скана

def scan_defaults() -> dict:
    from .. import scan
    s = _settings()
    style = s.value("scan/filter", scan.FILTER_ENHANCE, type=str)
    if style not in [f[0] for f in scan.FILTERS]:
        style = scan.FILTER_ENHANCE
    return {"filter": style, "strength": s.value("scan/strength", 50, type=int),
            "margin": s.value("scan/margin", 10, type=int), "rounded": s.value("scan/rounded", True, type=bool)}


def set_scan_default(key: str, value):
    _settings().setValue(f"scan/{key}", value)
    apply_to_scan()


def apply_to_scan():
    """Настройки ID-карт — и для сканов, которые программа делает сама при приемке."""
    from .. import scan
    from ..ocr import ocr_engine
    ocr_engine.NEW_FINDER = on("scan_finder")
    scan.AUTO.update(scan_defaults(), exact=on("scan_exact"), clean=on("scan_clean"), fill=on("scan_fill"))
