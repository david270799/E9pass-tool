"""Связь с расширением Chrome для автозаполнения форм (сайт KICA / signra).

Пока E9pay запущена, она слушает адрес 127.0.0.1 (только этот компьютер, из сети недоступен)
и отвечает ТОЛЬКО расширению E9pay (проверка Origin = chrome-extension://<наш id>).
Данные никуда не отправляются — расширение вставляет их в форму на открытой странице.
"""

import json
import logging
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional
from urllib.parse import parse_qs, urlparse

from .db import Database
from .ocr.front import COUNTRIES_KO, normalize_name

log = logging.getLogger("e9pay")

PORTS = (47821, 47822, 47823)
# id расширения задается ключом в extension/manifest.json и поэтому одинаков на всех компьютерах
EXTENSION_ID = "poihmknhhlkbkghkhcgepgmhjaoelgjk"
ALLOWED_ORIGINS = {f"chrome-extension://{EXTENSION_ID}"}
MAX_SCREENSHOT = 40 * 1024 * 1024
DEFAULT_TEMP_NUMBER = "112233"   # «발급용 임시번호» — 6 цифр, которые клиент «придумывает» сам

_EN_TO_KO = {}
for ko, en in COUNTRIES_KO.items():
    _EN_TO_KO.setdefault(en, ko)


def address_search(address: str):
    """Запросы для окна «우편번호 찾기» (от точного к общему) и «детальный» адрес (дом/квартира).

    Сайт ищет по «도로명 + 건물번호» или «동·리 + 번지»: короткий запрос надежнее полного адреса,
    в котором OCR мог ошибиться в одной букве.
    """
    import re
    address = (address or "").strip()
    main, _, detail = address.partition(",")
    keywords = []
    road = re.search(r"([가-힣0-9]+(?:로|길))\s*(\d+(?:-\d+)?)", main)
    if road:
        keywords.append(f"{road.group(1)} {road.group(2)}")
    # «산성동 334-11»; номер корпуса квартиры («101동 202호») начинается с цифры — не подходит
    lot = re.search(r"(?<![가-힣0-9])([가-힣][가-힣0-9]*(?:동|리|가))\s*(\d+(?:-\d+)?)(?!\s*호)", main)
    if lot:
        keywords.append(f"{lot.group(1)} {lot.group(2)}")
    if main.strip():
        keywords.append(main.strip())
    if not detail.strip():
        m = re.search(r"(\d+\s*동\s*\d+\s*호|\d+\s*호|\d+\s*층.*)$", main)
        detail = m.group(1) if m and (not road or m.start() > road.end()) else ""
    seen = set()
    return [k for k in keywords if not (k in seen or seen.add(k))], detail.strip()


def form_data(c, temp_number: str = DEFAULT_TEMP_NUMBER) -> dict:
    """Поля формы KICA для клиента."""
    digits = "".join(ch for ch in c.arc_number if ch.isdigit())
    phone = "".join(ch for ch in (c.phone or "") if ch.isdigit())
    if len(phone) == 11:
        phone_parts = [phone[:3], phone[3:7], phone[7:]]
    elif len(phone) == 10:
        phone_parts = [phone[:3], phone[3:6], phone[6:]]
    else:
        phone_parts = ["", "", ""]
    email = (c.email or "").strip().lower()
    local, _, domain = email.partition("@")
    return {
        "id": c.id, "full_name": c.full_name,
        "name": normalize_name(c.full_name).lower(),        # сайт принимает имя строчными буквами
        "rrn1": digits[:6], "rrn2": digits[6:13],            # 주민등록번호: дата рождения + 7 цифр ARC
        "temp_number": temp_number,
        "phone": phone_parts,
        "country_en": c.nationality,
        "country_ko": _EN_TO_KO.get((c.nationality or "").upper(), ""),
        "address": c.registered_address,
        "address_keywords": address_search(c.registered_address)[0],
        "address_detail": address_search(c.registered_address)[1],
        "email_local": local, "email_domain": domain,
    }


def client_list(db: Database, period: Optional[str]) -> list:
    periods = [period] if period else db.periods()[:3]
    out = []
    for p in periods:
        for c in db.clients(p):
            out.append({"id": c.id, "name": c.full_name, "arc": c.arc_number, "period": c.batch_period,
                        "phone": c.phone, "email": c.email, "status": c.status, "stage": c.stage})
    return out


class _Handler(BaseHTTPRequestHandler):
    db: Database = None
    get_period = staticmethod(lambda: None)
    get_temp = staticmethod(lambda: DEFAULT_TEMP_NUMBER)
    get_inbox = staticmethod(lambda: "")
    get_current = staticmethod(lambda: None)
    on_change = staticmethod(lambda: None)      # данные клиента изменил маршрут — обновить окно программы
    route_lock = threading.Lock()               # два нажатия «Понятно» не должны забирать дважды
    route_client = None                         # общий для всех запросов: ставит программа, забирает расширение

    def log_message(self, *_args):  # не пишем запросы в консоль
        pass

    def _origin_ok(self) -> bool:
        """Только наше расширение.

        Chrome не всегда добавляет Origin к запросам расширения с host_permissions, поэтому
        расширение шлет свой заголовок X-E9pay. Веб-страница не может отправить такой заголовок
        без предварительного запроса OPTIONS со своим Origin — а его мы отклоняем.
        """
        origin = self.headers.get("Origin", "")
        if origin:
            return origin in ALLOWED_ORIGINS
        return self.headers.get("X-E9pay") == "1"

    def _send(self, code: int, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        origin = self.headers.get("Origin", "")
        if origin in ALLOWED_ORIGINS:
            self.send_header("Access-Control-Allow-Origin", origin)
        self.end_headers()
        self.wfile.write(body)

    def _folder(self, q):
        """Куда складывать документы: маршрут (client=…) — в личную папку клиента, иначе — в общую. → (папка, личная ли)"""
        from . import hometax
        cid = q.get("client", [""])[0]
        if cid.isdigit() and self.db.client(int(cid)):
            return str(hometax.route_dir(int(cid))), True
        return self.get_inbox(), False

    def _route(self, action: str, q) -> Optional[dict]:
        from . import hometax, services
        cid = q.get("client", [""])[0]
        if not cid.isdigit() or not self.db.client(int(cid)):
            return None
        if action == "contract":                # заявление KICA: begin — освободить место, потом — готово ли
            if q.get("begin", [""])[0] == "1":
                hometax.begin(first=True)
                return {"saved": False}
            return {"saved": hometax.collect_contract(int(cid), self.db.client(int(cid)).full_name)}
        if action == "next":
            seen = [int(x) for x in q.get("seen", [""])[0].split(",") if x.isdigit()]
            left = services.next_for_route(self.db, int(cid), seen)
            return {"id": left[0].id if left else None, "name": left[0].full_name if left else "", "left": len(left)}
        with self.route_lock:
            result = services.finish_route(self.db, int(cid), q.get("partial", [""])[0] == "1", self.get_inbox())
        self.on_change()
        return result

    def do_OPTIONS(self):
        if not self._origin_ok():
            self.send_response(403)
            self.end_headers()
            return
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", self.headers.get("Origin"))
        self.send_header("Access-Control-Allow-Methods", "GET, POST")
        self.send_header("Access-Control-Allow-Headers", "X-E9pay")
        self.send_header("Access-Control-Allow-Private-Network", "true")
        self.end_headers()

    def do_GET(self):
        if not self._origin_ok():
            self._send(403, {"error": "forbidden"})
            return
        url = urlparse(self.path)
        q = parse_qs(url.query)
        try:
            if url.path == "/ping":
                self._send(200, {"app": "E9pay", "period": self.get_period()})
            elif url.path == "/clients":
                period = q.get("period", [self.get_period()])[0] or None
                self._send(200, {"period": period, "clients": client_list(self.db, period)})
            elif url.path == "/route/take":  # «Открыть Chrome»: с каким клиентом начать (отдается один раз)
                _Handler.route_client, cid = None, _Handler.route_client
                self._send(200, {"id": cid})
            elif url.path in ("/route/next", "/route/finish", "/route/contract"):
                result = self._route(url.path.rsplit("/", 1)[1], q)
                self._send(200 if result else 404, result or {"error": "not found"})
            elif url.path == "/current":     # клиент, открытый сейчас в программе
                self._send(200, {"id": self.get_current()})
            elif url.path.startswith("/client/"):
                c = self.db.client(int(url.path.rsplit("/", 1)[1]))
                if not c:
                    self._send(404, {"error": "not found"})
                else:
                    self._send(200, form_data(c, self.get_temp()))
            elif url.path == "/hometax/folder":   # выгрузка Хомтакса: куда сохраняется и нет ли там старых файлов
                from . import hometax
                folder, own = self._folder(q)
                self._send(200, {"folder": folder, "leftovers": hometax.leftovers(folder) if folder and not own else [],
                                 "chrome": sys.platform != "win32" or hometax.is_running()})
            elif url.path == "/nhis/folder":      # страховка: общая папка и не лежит ли там прошлая справка
                from . import hometax
                folder, own = self._folder(q)
                self._send(200, {"folder": folder,
                                 "leftovers": hometax.insurance_leftovers(folder) if folder and not own else []})
            elif url.path == "/nhis/collect":
                from . import hometax
                folder, own = self._folder(q)
                self._send(200, {"ok": hometax.collect_insurance(folder, q.get("path", [""])[0], own)})
            elif url.path == "/hometax/begin":
                from . import hometax
                hometax.begin(first=q.get("first", [""])[0] == "1")
                self._send(200, {"ok": True})
            elif url.path == "/hometax/saved":
                from . import hometax
                folder, own = self._folder(q)
                self._send(200, {"saved": hometax.collect(folder, q.get("name", [""])[0], own)})
            else:
                self._send(404, {"error": "unknown"})
        except Exception as e:  # noqa: BLE001
            log.exception("bridge error")
            self._send(500, {"error": str(e)})


    def do_POST(self):
        """Единственный прием данных: скриншот списка с Хомтакса от нашего расширения."""
        if not self._origin_ok():
            self._send(403, {"error": "forbidden"})
            return
        url = urlparse(self.path)
        size = int(self.headers.get("Content-Length") or 0)
        if url.path != "/hometax/screenshot" or not 0 < size <= MAX_SCREENSHOT:
            self._send(404, {"error": "unknown"})
            return
        from . import hometax
        q = parse_qs(url.query)
        folder, own = self._folder(q)
        ok = hometax.save_screenshot(folder, q.get("n", [""])[0], self.rfile.read(size),
                                     own or q.get("replace", ["0"])[0] == "1")
        self._send(200, {"ok": ok})


_server: Optional[ThreadingHTTPServer] = None


def start(db: Database, get_period=lambda: None, get_temp=lambda: DEFAULT_TEMP_NUMBER,
          get_inbox=lambda: "", get_current=lambda: None, on_change=lambda: None) -> Optional[int]:
    """Запускает мост в фоне. Возвращает порт или None, если все порты заняты."""
    global _server
    handler = type("Handler", (_Handler,), {"db": db, "get_period": staticmethod(get_period),
                                            "get_temp": staticmethod(get_temp),
                                            "get_inbox": staticmethod(get_inbox),
                                            "get_current": staticmethod(get_current),
                                            "on_change": staticmethod(on_change)})
    for port in PORTS:
        try:
            _server = ThreadingHTTPServer(("127.0.0.1", port), handler)
        except OSError:
            continue
        threading.Thread(target=_server.serve_forever, daemon=True, name="e9pay-bridge").start()
        log.info("мост для расширения Chrome: 127.0.0.1:%d", port)
        return port
    log.warning("мост для расширения Chrome не запущен: порты заняты")
    return None


def start_route(client_id: Optional[int]):
    """Следующая открытая расширением страница начнет маршрут с этого клиента."""
    _Handler.route_client = client_id


def stop():
    if _server:
        _server.shutdown()
