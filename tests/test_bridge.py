"""Мост для расширения Chrome: отвечает только расширению E9pay, данные формы KICA."""

import json
import urllib.error
import urllib.request

import pytest

from e9pass import browser_bridge
from e9pass.db import Database


@pytest.fixture(scope="module")
def bridge(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("bridge")
    db = Database(tmp / "db.sqlite3")
    cid = db.add_client("2026-10", full_name="EGAMBERDIEV AZAM- AT PULATOVICH", arc_number="860511-5710023",
                        nationality="UZBEKISTAN", registered_address="경상남도 김해시", phone="01012345678",
                        email="Azamat@Gmail.com", folder_path=str(tmp))
    port = browser_bridge.start(db, get_period=lambda: "2026-10", get_temp=lambda: "112233")
    yield port, cid
    browser_bridge.stop()


def get(port, path, headers):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, None


def test_only_extension_is_allowed(bridge):
    port, _ = bridge
    assert get(port, "/clients", {})[0] == 403                                    # без заголовка
    assert get(port, "/clients", {"Origin": "https://evil.example"})[0] == 403    # чужой сайт
    assert get(port, "/clients", {"Origin": "https://evil.example", "X-E9pay": "1"})[0] == 403
    code, data = get(port, "/clients", {"Origin": f"chrome-extension://{browser_bridge.EXTENSION_ID}"})
    assert code == 200 and data["clients"][0]["arc"] == "860511-5710023"


def test_form_data_for_kica(bridge):
    port, cid = bridge
    code, d = get(port, f"/client/{cid}", {"X-E9pay": "1"})
    assert code == 200
    assert d["name"] == "egamberdiev azamat pulatovich"          # строчными, перенос склеен
    assert (d["rrn1"], d["rrn2"]) == ("860511", "5710023")
    assert d["temp_number"] == "112233"
    assert d["phone"] == ["010", "1234", "5678"]
    assert d["country_ko"] == "우즈베키스탄"
    assert (d["email_local"], d["email_domain"]) == ("azamat", "gmail.com")


def test_address_search_keywords():
    from e9pass.browser_bridge import address_search
    assert address_search("경기도 화성시 향남읍 발안로 45, 101동 202호") == \
        (["발안로 45", "경기도 화성시 향남읍 발안로 45"], "101동 202호")
    assert address_search("대전광역시 중구 산성동 334-11")[0][0] == "산성동 334-11"
    kw, detail = address_search("경기도 수원시 팔달구 효원로 123 101동 202호")
    assert kw[0] == "효원로 123" and "101동 202" not in kw and detail == "101동 202호"


def test_current_client_for_page_panel(bridge):
    port, _ = bridge
    assert get(port, "/current", {})[0] == 403
    code, data = get(port, "/current", {"X-E9pay": "1"})
    assert code == 200 and data == {"id": None}


def test_route_client_is_given_once(bridge):
    port, cid = bridge
    browser_bridge.start_route(cid)
    assert get(port, "/route/take", {})[0] == 403                       # чужому не отдается и не тратится
    assert get(port, "/route/take", {"X-E9pay": "1"})[1] == {"id": cid}
    assert get(port, "/route/take", {"X-E9pay": "1"})[1] == {"id": None}


def test_route_takes_documents_and_offers_next(tmp_path, monkeypatch):
    """«Понятно»: документы личной папки — к клиенту, этап «Собрано», следующим идет неготовый клиент."""
    import pikepdf

    from e9pass import hometax, services
    monkeypatch.setattr(hometax, "route_dir", lambda cid: (tmp_path / "route" / str(cid)))
    monkeypatch.setattr(hometax, "staging_dir", lambda: tmp_path / "stage")
    (tmp_path / "stage").mkdir()
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "25.pdf").write_bytes(b"%PDF-1.4 other person %%EOF")            # чужой файл в общей папке офиса
    db = Database(tmp_path / "db.sqlite3")

    def client(name, **kw):
        (tmp_path / name).mkdir()
        return db.add_client("2026-12", full_name=name, birth_date="900101", folder_path=str(tmp_path / name), **kw)
    done, a, ready, b = client("DONE", stage="done"), client("AAA"), client("READY", stage="collected"), client("BBB")
    folder = hometax.route_dir(a)
    folder.mkdir(parents=True)

    def pdf(name, password=""):
        p = pikepdf.new()
        p.add_blank_page()
        p.save(folder / name, encryption=pikepdf.Encryption(user=password, owner="x") if password else None)
    pdf("25.pdf")
    pdf("nhis.pdf", "900101")
    assert not hometax.collect_contract(a, "AAA")                               # договор еще не напечатан
    pdf("신청서 출력.pdf")
    (folder / "신청서 출력.pdf").rename(tmp_path / "stage" / "신청서 출력.pdf")
    assert hometax.collect_contract(a, "AAA") and (folder / "AAA договор.pdf").exists()
    assert [c.id for c in services.next_for_route(db, a)] == [b]                # готовые и собранные пропущены
    assert services.next_for_route(db, a, seen=[b]) == [] and [c.id for c in services.next_for_route(db, b)] == [a]
    r = services.finish_route(db, a, inbox=str(inbox))
    assert r == {"taken": 3, "collected": True, "problems": []} and db.client(a).stage == "collected"
    assert {d.original_name: d.doc_type for d in db.documents(a)}["AAA договор.pdf"] == "contract"
    assert (inbox / "25.pdf").exists() and not services.inbox_files(folder)     # общая папка не тронута
    services.mark_changed(db, a)
    assert db.client(a).stage == "collected"                                    # правка не отправляет собирать заново
    services.mark_done(db, [a])
    services.mark_changed(db, a)
    assert db.client(a).stage == "collected" and services.next_for_route(db, b) == []
    # чужая страховка (другая дата рождения) и неполная выгрузка — не «Собрано»
    folder = hometax.route_dir(b)
    folder.mkdir(parents=True)
    pdf("25.pdf")
    assert services.finish_route(db, b, partial=True)["collected"] is False and db.client(b).stage == "progress"
    pdf("nhis.pdf", "850505")
    r = services.finish_route(db, b)
    assert not r["collected"] and "другим человеком" in r["problems"][0] and db.client(b).stage == "progress"
    assert services.finish_route(db, b)["taken"] == 0                           # второй раз забирать нечего
