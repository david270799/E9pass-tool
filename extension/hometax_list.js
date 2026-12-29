// Хомтакс: панель E9pay. Одна кнопка проходит четыре раздела клиента, сохраняет документы в PDF и скриншоты списков:
//   1. 지급명세서            → 25, 25-1, 24…      + Screenshot 1
//   2. 중소기업 취업자 감면명세 → 1, 2, 3…           + Screenshot 2
//   3. 환급금 상세조회 за 5 лет                    → Screenshot 3
//   4. 종합소득세 신고내역     → 01, 02, 03…        + Screenshot 4
(() => {
  if (window.top !== window || location.pathname.endsWith("/popup.html")) return;
  const send = (m) => chrome.runtime.sendMessage({ app: "hometax", ...m }).catch(() => null);
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const all = (css, root = document) => [...root.querySelectorAll(css)];
  const seen = (el) => !!el && el.getClientRects().length > 0;
  const byId = (id) => document.getElementById(id);
  const ko = (s) => (s || "").replace(/[^가-힣]/g, "");
  const text = (el) => (el ? el.textContent.replace(/\s+/g, " ").trim() : "");

  const R = window.__e9payRoute;                // общая полоска этапов
  const FRAME = "mf_txppWframe_";
  const MY = FRAME + "iLinkFrame_UTXPPBAD23_wframe";     // окно «나의 홈택스»
  const LIST = MY + "_contNon_";
  const TAX = FRAME + "UTERNAAZ0Z31_wframe";             // окно «신고내역 조회»
  const HOME = FRAME + "iLinkFrame_info_link_a2";        // второй блок на главной

  let running = false, stop = false, client = null, panel = null, firstDocument = true;
  const done = new Map();                       // имя → строка сайта: что уже сохранено в этой выгрузке
  let files = [];                               // что лежит в общей папке

  // ------------------------------------------------------------ ожидания
  async function until(get, sec, error) {
    for (let i = 0; i < sec * 4; i++) { const v = get(); if (v) return v; await sleep(250); }
    if (error) throw new Error(error);
    return null;
  }
  const visible = (get, sec, error) => until(() => { const e = get(); return seen(e) ? e : null; }, sec, error);

  // Нажать «조회» и дождаться списка. Сообщение сайта («조회가 완료되었습니다») закрываем.
  async function results(rows, box, soft = false) {
    let empty = false, count = -1, same = 0;
    await sleep(1500);
    for (let i = 0; i < 50; i++) {
      const ok = all('input[id$="_btn_confirm"]').find(seen);
      if (ok) {
        const p = byId(ok.id.replace(/btn_confirm$/, "tbx_message")), m = text(p);
        await R.pace();
        ok.click();
        if (/없습니다/.test(m)) empty = true;
        else if (m && !/완료/.test(m)) throw new Error("сайт: " + m);
        same = 0;
        await sleep(600);
        continue;
      }
      const n = rows().length;
      const none = empty || all("*", byId(box) || document).some((e) => !e.children.length && /(조회|검색|내역|결과|자료)[^.]{0,12}없습니다/.test(e.textContent) && seen(e));
      same = n === count ? same + 1 : 0;
      count = n;
      if (same >= 3 && (n || none)) return rows();
      await sleep(500);
    }
    if (soft) return null;                      // нужен только скриншот: сделать его и попросить проверить
    throw new Error("список не загрузился");
  }
  // На сайте записей больше, чем на экране (следующая страница)?
  function missing(box, n) {
    const m = /총\s*(\d+)\s*건/.exec((byId(box) || document.body).innerText);
    return m && +m[1] > n ? ` На сайте ${m[1]}, на первой странице ${n} — остальные скачайте вручную.` : "";
  }

  // ------------------------------------------------------------ скриншот и документ
  async function screenshot(n) {
    panel.host.style.display = "none";
    R.hide(true);
    await sleep(150);
    const name = `Screenshot ${n}.png`;
    const r = await send({ t: "screen", n, replace: done.has(name) });
    panel.host.style.display = "";
    R.hide(false);
    if (!r || !r.ok) throw new Error("скриншот не сохранился");
    done.set(name, "");
  }

  async function one(kind, name, open, show, pick = 0) {
    await R.gate();
    await send({ t: "start", kind, name, pick, first: firstDocument });
    firstDocument = false;
    await R.pace();
    open();
    const limit = { open: 60, popup: kind === "tax" ? 260 : 120, printed: kind === "tax" ? 300 : 150 };
    let stage = "open", step = "", count = null, since = Date.now(), res = null;
    while (!res) {
      await sleep(600);
      const st = await send({ t: "poll" });
      if (!st) { res = { error: "перезагрузите страницу" }; break; }
      if (st.stage === "saved") { res = { ok: true, check: st.check, count: st.count }; break; }
      if (st.step) { step = st.step; show(step); }
      if (st.count) count = st.count;
      if (st.stage && st.stage !== stage) { stage = st.stage; since = Date.now(); }
      if (Date.now() - since > limit[stage] * 1000) {
        res = { error: { open: "окно не открылось", popup: "документ не загрузился", printed: "файл не сохранился" }[stage] + (step ? ` (${step.replace("…", "")})` : ""), count };
      }
    }
    await send({ t: "end" });
    await R.pace();
    return res;
  }

  // Все документы раздела. row: {name, key — содержимое строки, open, year — для 지급명세서}
  // В 지급명세서 одна строка — это окно с одним или несколькими документами; номер (25, 25-1, 25-2) сквозной за год.
  const moved = () => client !== null && !(R.on("hometax") && R.route.id === client);   // маршрут ушел дальше
  const counts = new Map();                     // строка → сколько в ней документов
  async function documents(stage, rows) {
    const used = {}, broken = new Set();
    let ok = 0, total = 0;
    for (const { name: fixed, year, key } of rows()) {
      for (let pick = 0; pick < (counts.get(key) || 1); pick++) {
        const n = year ? (used[year] = (used[year] || 0) + 1) : 0;
        const name = year ? year + (n > 1 ? `-${n - 1}` : "") : fixed;
        const mark = `${key}#${pick}`;
        total++;
        if (moved()) stop = true;
        if (stop) { line(stage, name, "не начато"); continue; }
        if (broken.has(year)) { line(stage, name, `после ${year}`, "bad"); continue; }   // номер пока неизвестен
        if (done.has(name + ".pdf")) {
          if (done.get(name + ".pdf") !== mark) throw new Error("открыт другой клиент — сначала заберите файлы прошлого и обновите страницу (F5)");
          ok++; line(stage, name, "готово", "ok");
          continue;
        }
        let res = null;
        for (let attempt = 0; attempt < 2 && !stop && !(res && res.ok); attempt++) {   // не вышло — еще одна попытка
          line(stage, name, attempt ? "еще раз…" : "сохраняю…");
          const row = rows().find((r) => r.key === key);   // таблица могла перерисоваться
          res = row ? await one(stage.kind, name, row.open, (t) => line(stage, name, t), pick) : { error: "строка пропала" };
          if (res.count) counts.set(key, res.count);
        }
        if (res.ok) { ok++; done.set(name + ".pdf", mark); }
        else if (year && !counts.has(key)) broken.add(year);
        line(stage, name, res.ok ? (res.check ? "проверьте" : "готово") : res.error, res.ok ? (res.check ? "warn" : "ok") : "bad");
      }
    }
    return { ok, total };
  }

  // ------------------------------------------------------------ разделы
  // Сайт слушает и click, и mousedown — нажимаем как мышью
  function press(el) {
    for (const t of ["mousedown", "mouseup"]) el.dispatchEvent(new MouseEvent(t, { bubbles: true, cancelable: true, view: window }));
    el.click();
  }
  function select(el, label) {
    const o = [...el.options].find((x) => ko(x.textContent) === ko(label));
    if (!o) throw new Error("на сайте нет варианта " + label);
    el.value = o.value;
    o.selected = true;
    el.dispatchEvent(new Event("change", { bubbles: true }));
  }

  async function myPage(xml) {                  // «나의 홈택스» → пункт меню слева
    const item = () => all(`[id^="menu_fir_sub_a_"][src$="${xml}"]`)[0];
    if (!seen(byId(MY + "_trigger1"))) {
      const block = byId(HOME);
      if (!block) throw new Error("откройте главную страницу Хомтакса и нажмите еще раз");
      // первое нажатие «открывает» квадратик (замок → число), второе — переходит в раздел
      const card = block.closest(".link_card"), front = card && card.querySelector(".link_front");
      const opened = () => byId(MY + "_trigger1");
      for (let k = 0; k < 4 && !seen(opened()); k++) {
        if (front) { front.click(); await sleep(2000); }
        await R.pace();
        if (!seen(opened())) block.click();
        await visible(opened, 6);
      }
      if (!seen(opened())) throw new Error("«나의 홈택스» не открылась");
    }
    const a = await until(item, 20, "пункт меню не найден");
    await R.pace();
    if (!seen(a)) {
      const group = a.closest('[id^="menu_fir_li_"]');
      const head = group && group.querySelector('[id^="menu_fir_a_"]');
      if (head) head.click();
      await visible(item, 6);
    }
    await R.pace();
    item().click();
  }
  function closeMyPage() { const b = byId(MY + "_trigger1"); if (seen(b)) b.click(); }
  const topMenu = (name) => all("#mf_wfHeader_hdGroup911 > li > a").find((a) => ko(text(a)) === name);

  const payRows = () => {
    return all('[id*="_grdList_"][id$="_tbx_txnrmYm"]').filter(seen).flatMap((y) => {
      const cell = (s) => byId(y.id.replace(/_tbx_txnrmYm$/, s));
      const year = (/20\d\d/.exec(text(y)) || [])[0], btn = cell("_tbx_pymnSpcfRpt") && cell("_tbx_pymnSpcfRpt").querySelector("button");
      if (!year || !btn || text(cell("_tbx_mateKndNm")) !== "근로소득지급명세서") return [];
      return [{ year: year.slice(2), key: `${y.id}|${year}|${text(cell("_tbx_sbmtNm"))}`, open: () => btn.click() }];
    });
  };
  const gridRow = (el) => text(el.closest("tr"));
  const smeRows = () => all('td[id*="_grdSnmcEmprInctxReSpcfBrkd_cell_"][id$="_4"] img').filter(seen)
    .map((img, i) => ({ name: String(i + 1), key: gridRow(img), open: () => press(img) }));
  const taxRows = () => all(`td[id^="${TAX}_ttirnam101DVOListDes_cell_"][id$="_10"] a`).filter(seen)
    .map((a, i) => ({ name: String(i + 1).padStart(2, "0"), key: gridRow(a), open: () => press(a) }));
  const refundRows = () => all(`[id^="${FRAME}lsv_list_"][id$="_btn_request"], [id^="${FRAME}lsv_list_"][id$="_btn_ntfc"]`)
    .filter((e) => seen(e) && e.id.endsWith("_btn_ntfc"));

  const STAGES = [
    { n: 1, kind: "pay", title: "지급명세서", files: "25, 25-1, 24…", async run() {
      await myPage("UTXPPBAA48.xml");
      const kind = await visible(() => byId(LIST + "selectbox4"), 20, "страница не открылась");
      await sleep(1000);
      select(byId(LIST + "selectboxYear"), "전체");
      await R.pace();
      select(kind, "근로소득지급명세서");
      await R.pace();
      byId(LIST + "trigger1").click();
      await results(payRows, MY);
      const more = missing(MY, payRows().length);
      await screenshot(1);
      return { ...(await documents(this, payRows)), more };
    } },
    { n: 2, kind: "sme", title: "중소기업 감면명세", files: "1, 2, 3…", async run() {
      await myPage("UTESFAAF80.xml");
      await visible(() => byId(LIST + "ntplInfpYn"), 20, "страница не открылась");
      await sleep(1000);
      const id = LIST + "ntplInfpYn_input_1";
      if (!byId(id).checked) (document.querySelector(`label[for="${id}"]`) || byId(id)).click();
      await results(smeRows, MY);
      const more = missing(MY, smeRows().length);
      await screenshot(2);
      return { ...(await documents(this, smeRows)), more };
    } },
    { n: 3, title: "환급금 за 5 лет", files: "скриншот", async run() {
      closeMyPage();
      await R.pace();
      (await until(() => topMenu("납부고지환급"), 5, "меню сайта не найдено")).click();
      const item = () => all(`[id^="${FRAME}gen_menu2ndCatalog_"][id$="_btn_menu3nd"]`).find((a) => ko(text(a)) === "환급금상세조회" && seen(a));
      const refund = await until(item, 15, "«환급금 상세조회» не найдена");
      await R.pace();
      refund.click();
      const from = await visible(() => byId(FRAME + "calStrtDt_input"), 20, "страница не открылась");
      await sleep(1200);
      const digits = (s) => s.replace(/\D/g, "");
      const end = digits(byId(FRAME + "calEndDt_input").value);         // сегодня — по часам сайта
      const now = new Date(), p = (v) => String(v).padStart(2, "0");
      const today = end.length === 8 ? end : `${now.getFullYear()}${p(now.getMonth() + 1)}${p(now.getDate())}`;
      const start = `${today.slice(0, 4) - 5}${today.slice(4) === "0229" ? "0301" : today.slice(4)}`;
      from.focus();
      from.value = start;
      for (const e of ["input", "change", "blur"]) from.dispatchEvent(new Event(e, { bubbles: true }));
      from.blur();
      await sleep(500);
      if (digits(from.value) !== start) throw new Error("дата не ввелась");
      await R.pace();
      byId(FRAME + "btnSearch").click();
      const list = await results(refundRows, "mf_txppWframe", true);
      window.scrollTo(0, 0);
      await screenshot(3);
      return { ok: 0, total: 0, more: list ? "" : " Записей не видно — проверьте Screenshot 3." };
    } },
    { n: 4, kind: "tax", title: "종합소득세 신고내역", files: "01, 02, 03…", async run() {
      closeMyPage();
      await R.pace();
      if (!seen(byId(FRAME + "btnRtnInqr"))) {
        (await until(() => topMenu("세금신고"), 5, "меню сайта не найдено")).click();
        const group = await until(() => all('[id^="menu_41_grp_"] a').find((a) => ko(text(a)) === "종합소득세신고"), 10, "«종합소득세 신고» не найдена");
        await R.pace();
        group.click();
        // пункт вида «○○○○○○○(○○○○∙○○∙○○∙○○○○∙…)» в этом разделе
        const box = group.closest("li") || document;
        const item = () => all('a[id^="menuAtag_"]', box).find((a) => /^[가-힣]{7}\([가-힣]{4}[^가-힣][가-힣]{2}[^가-힣][가-힣]{2}[^가-힣][가-힣]{4}/.test(text(a)));
        const tax = await until(item, 10, "пункт «종합소득세» не найден");
        await R.pace();
        tax.click();
      }
      (await until(() => byId(FRAME + "btnRtnInqr"), 25, "страница не открылась"));
      await sleep(1500);
      byId(FRAME + "btnRtnInqr").click();
      const five = await visible(() => byId(TAX + "_btnSch5Year_UTERNAAZ31"), 20, "«신고내역 조회» не открылась");
      await R.pace();
      five.click();
      const open = TAX + "_ntplInfpYn_UTERNAAZ31_input_0";              // 정보 공개여부: 여
      if (byId(open) && !byId(open).checked) (document.querySelector(`label[for="${open}"]`) || byId(open)).click();
      await R.pace();
      byId(TAX + "_trigger70_UTERNAAZ31").click();
      await results(taxRows, TAX);
      const more = missing(TAX, taxRows().length);
      await screenshot(4);
      const res = await documents(this, taxRows);
      const close = byId(TAX + "_trigger41_Z12");
      if (seen(close)) close.click();
      return { ...res, more };
    } },
  ];

  // ------------------------------------------------------------ панель
  const css = `
    @media print{:host{display:none!important}}
    .box{position:fixed;left:20px;bottom:20px;z-index:2147483000;width:320px;background:#181818;color:#fff;
      border:1px solid #3a3a3a;border-radius:12px;padding:14px;font:13px/1.45 "Segoe UI","Malgun Gothic",sans-serif;
      box-shadow:0 8px 28px rgba(0,0,0,.45)}
    b{font-size:14px} .list{max-height:calc(100vh - 210px);overflow:auto;margin:10px 0}
    label{display:flex;gap:8px;align-items:center;padding:4px 0} input{accent-color:#F5C518;width:16px;height:16px;margin:0;flex:none}
    .t{flex:1} .s{flex:none;color:#8c8c8c;max-width:150px;text-align:right}
    .d{display:flex;justify-content:space-between;gap:10px;padding:1px 0 1px 24px;color:#b8b8b8}
    .ok{color:#3DDC84} .bad{color:#FF6B6E} .warn{color:#F5C518}
    button{width:100%;border:0;border-radius:9px;padding:10px;background:#F5C518;color:#121212;font:inherit;font-weight:700;cursor:pointer}
    button.stop{background:transparent;color:#fff;border:1px solid #fff} .msg{margin-top:9px;color:#b8b8b8;white-space:pre-line}
    .msg:empty{display:none}
    .head{display:flex;align-items:center;cursor:move;user-select:none} .head b{flex:1}
    button.min{width:30px;height:26px;padding:0;background:transparent;color:#fff;border:1px solid #555;border-radius:7px;font-size:16px;line-height:1}
    button.min:hover{border-color:#F5C518;color:#F5C518}
    .pill{position:fixed;left:20px;bottom:20px;z-index:2147483000;width:auto;padding:9px 14px;background:#181818;color:#F5C518;
      border:1px solid #F5C518;border-radius:20px;font:700 13px "Segoe UI","Malgun Gothic",sans-serif;box-shadow:0 4px 14px rgba(0,0,0,.35)}
    [hidden]{display:none!important}
    .v{color:#8c8c8c;font-weight:400;font-size:12px}
    .done{position:fixed;left:50%;top:50%;transform:translate(-50%,-50%);z-index:2147483001;width:380px;background:#181818;color:#fff;
      border:2px solid #3DDC84;border-radius:16px;padding:26px 28px;text-align:center;font:15px/1.5 "Segoe UI","Malgun Gothic",sans-serif;
      box-shadow:0 0 0 100vmax rgba(0,0,0,.45)}
    .done.part{border-color:#F5C518} .done .h{font-size:26px;font-weight:700;color:#3DDC84;margin-bottom:8px} .done.part .h{color:#F5C518}
    .done p{margin:0 0 18px;color:#d0d0d0;white-space:pre-line}`;
  const make = (tag, cls, t) => Object.assign(document.createElement(tag), { className: cls || "", textContent: t || "" });

  function draw() {
    const host = make("div");
    host.id = "e9pay-hometax";
    const root = host.attachShadow({ mode: "open" });
    const box = make("div", "box"), list = make("div", "list"), btn = make("button", "go"), msg = make("div", "msg");
    const head = make("b", "", "E9pay: документы клиента ");
    head.append(make("span", "v", chrome.runtime.getManifest().version));
    const bar = make("div", "head"), min = make("button", "min", "–"), pill = make("button", "pill", "E9pay");
    min.title = "Скрыть панель"; pill.title = "Показать панель"; pill.hidden = true;
    const hide = (on) => { box.hidden = on; pill.hidden = !on; chrome.storage.local.set({ hometaxHidden: on }).catch(() => {}); };
    min.addEventListener("click", () => hide(true));
    pill.addEventListener("click", () => hide(false));
    chrome.storage.local.get("hometaxHidden").then((v) => { if (v.hometaxHidden) hide(true); }).catch(() => {});
    bar.addEventListener("pointerdown", (e) => {   // перетащить за заголовок
      if (e.target === min) return;
      const b = box.getBoundingClientRect(), dx = e.clientX - b.left, dy = e.clientY - b.top;
      bar.setPointerCapture(e.pointerId);
      const move = (m) => {
        box.style.bottom = "auto";
        box.style.left = Math.max(0, Math.min(innerWidth - 80, m.clientX - dx)) + "px";
        box.style.top = Math.max(0, Math.min(innerHeight - 40, m.clientY - dy)) + "px";
      };
      bar.addEventListener("pointermove", move);
      bar.addEventListener("pointerup", () => bar.removeEventListener("pointermove", move), { once: true });
    });
    bar.append(head, min);
    box.append(bar, list, btn, msg);
    root.append(make("style", "", css), box, pill);
    for (const s of STAGES) {
      const row = make("label");
      s.box = Object.assign(make("input"), { type: "checkbox", checked: true });
      s.state = make("span", "s", s.files);
      s.docs = make("div");
      row.append(s.box, make("span", "t", `${s.n}. ${s.title}`), s.state);
      list.append(row, s.docs);
    }
    btn.addEventListener("click", () => {
      if (running) { stop = true; say("Останавливаю после текущего документа…"); } else run();
    });
    document.documentElement.appendChild(host);
    panel = { host, btn, msg, root, pill };
    button();
  }
  // Отдельное окно в конце: видно издалека, что все закончилось
  function finished(title, body, part) {
    const old = panel.root.querySelector(".done");
    if (old) old.remove();
    const card = make("div", part ? "done part" : "done"), ok = make("button", "", "Понятно");
    ok.addEventListener("click", () => card.remove());
    card.append(make("div", "h", title), make("p", "", body), ok);
    panel.root.append(card);
    send({ t: "focus" });
  }
  const say = (t) => { panel.msg.textContent = t; };
  function button() {
    panel.btn.className = running ? "go stop" : "go";
    panel.pill.textContent = running ? "E9pay: идет…" : "E9pay";
    panel.btn.textContent = running ? "Остановить" : "Скачать все";
    STAGES.forEach((s) => { s.box.disabled = running; });
  }
  function status(s, t, cls = "") { s.state.textContent = t; s.state.className = "s " + cls; }
  function line(s, name, t, cls = "") {
    let d = [...s.docs.children].find((x) => x.dataset.name === name);
    if (!d) { d = make("div", "d"); d.dataset.name = name; d.append(make("span", "", name), make("span")); s.docs.append(d); }
    d.lastChild.textContent = t; d.lastChild.className = cls;
    d.scrollIntoView({ block: "nearest" });
  }

  async function run() {
    const say = (t) => { panel.msg.textContent = t; problem = t; };   // что помешало начать — для маршрута
    problem = "";
    const chosen = STAGES.filter((s) => s.box.checked);
    if (!chosen.length) return say("Отметьте хотя бы один раздел.");
    const f = await send({ t: "folder" });
    if (!f || f.offline) return say("Программа E9pay не запущена — откройте ее и нажмите еще раз.");
    if (!f.chrome) return say("Откройте Хомтакс из программы: Ещё → «Хомтакс → PDF». В обычном Chrome каждый документ спрашивал бы окно печати.");
    if (!f.folder) return say("В E9pay не выбрана общая папка документов: Ещё → Типы документов.");
    files = f.leftovers;
    const old = files.filter((n) => !done.has(n));
    if (old.length) {
      return say(`В общей папке уже лежат: ${old.join(", ")}.\nСначала заберите их к клиенту («Забрать») или уберите — иначе документы двух людей смешаются.`);
    }
    client = R.on("hometax") ? R.route.id : null;
    running = true; stop = false; button(); say("");
    const failed = [], notes = [];
    for (const s of chosen) { s.docs.textContent = ""; status(s, "ждет"); }
    for (const s of chosen) {
      if (moved()) stop = true;
      if (stop) { status(s, "не начато"); failed.push(s); continue; }
      status(s, "идет…", "warn");
      try {
        const r = await s.run();
        const all = r.ok === r.total;
        if (!all) failed.push(s);
        if (r.more) notes.push(`${s.n}.${r.more}`);
        status(s, s.kind ? (r.total ? `${r.ok} из ${r.total}` : "документов нет") : "готово", all ? "ok" : "bad");
      } catch (e) {
        failed.push(s);
        status(s, e.message, "bad");
      }
    }
    running = false; button();
    STAGES.forEach((s) => { if (failed.length) s.box.checked = failed.includes(s); });   // повторить только неудачное
    if (!failed.length) done.clear();
    panel.msg.textContent = notes.join("\n");
    result = { failed: failed.length, notes, stop };
    if (R.on("hometax")) return;               // дальше решает маршрут
    const lines = chosen.map((x) => `${x.n}. ${x.title}: ${x.state.textContent}`).join("\n");
    if (stop) finished("Остановлено", lines, true);
    else if (failed.length) finished("Готово не все", `${lines}\n\nОтмечены разделы, которые нужно повторить. Нажмите «Скачать все» еще раз.`, true);
    else finished("✓ Сделано", `${lines}\n\nТеперь в E9pay откройте клиента и нажмите «Забрать».`);
  }

  // Маршрут: дождаться входа, проверить, что вошел нужный человек, скачать все и перейти к страховке
  let problem = "", result = null, routing = false;

  // Страница «공동·금융인증서 등록» (первый вход клиента): номер ID-карты в раздел «개인» и «등록하기»
  let registered = null;                        // поле, которое уже заполняли: второй раз не трогаем
  async function registration() {
    if (!all("h2, h3, .w2textbox").some((e) => seen(e) && /인증서등록$/.test(ko(e.textContent)))) return;
    // самый маленький блок, где есть подпись «주민등록번호» и два видимых поля
    const inputs = (root) => all("input", root).filter((e) => seen(e) && /^(text|password|tel|number)$/.test(e.type));
    const label = all("label, dt, th, span, div, p").find((e) => seen(e) && ko(e.textContent) === "주민등록번호");
    let block = label;
    while (block && inputs(block).length < 2) block = block.parentElement;
    const pair = block ? inputs(block) : [];
    if (pair.length !== 2 || /사업자등록번호/.test(block.textContent) || registered === pair[0]) return;
    registered = pair[0];
    if (!(await R.idCard(pair[0], pair[1]))) return;
    const a = pair[0].getBoundingClientRect(), b = pair[1].getBoundingClientRect();
    const go = all("a, button, input[type=button]").find((e) => {   // кнопка под этими полями, а не под «사업자»
      const r = e.getBoundingClientRect(), x = r.left + r.width / 2;
      return seen(e) && ko(e.textContent || e.value) === "등록하기" && r.top > a.bottom && x > a.left - 80 && x < b.right + 80;
    });
    const text = "Номер ID-карты введен. Выберите сертификат клиента и введите пароль.";
    if (!go) return R.need(`${text} Сначала нажмите «등록하기».`);
    await R.pace();
    await R.gate();
    if (!R.on("hometax")) return;
    go.click();
    R.need(`${text} После регистрации войдите с этим сертификатом.`);
  }
  async function follow() {
    const name = R.route.name, words = name.toUpperCase().split(/[^A-Z]+/).filter((w) => w.length > 2);
    // кнопка входа «공동·금융인증»; сертификат в окне выберет hometax_cert.js, пароль — человек
    const entry = () => all('[id$="_loginboxFrame_anchor22"]').find(seen) || all("a").find((e) => seen(e) && ko(e.textContent) === "공동금융인증");
    await until(() => byId(HOME) || entry(), 12);
    if (!byId(HOME)) {
      let pressed = null;
      const ask = () => R.need(`Войдите в Хомтакс с сертификатом клиента: ${name}.`, ["Открыть окно входа еще раз"])
        .then((i) => { if (i === 0) { pressed = null; ask(); } });
      ask();
      while (!byId(HOME)) {
        if (!R.on("hometax")) return;
        await registration();
        const ok = all('input[id$="_btn_confirm"]').find(seen);             // «сертификат не зарегистрирован, зарегистрировать?»
        if (ok) {
          const m = text(byId(ok.id.replace(/btn_confirm$/, "tbx_message")));
          if (/인증서/.test(m) && /등록/.test(m)) { await R.pace(); ok.click(); await sleep(1500); }
        }
        const e = entry();
        if (e && e !== pressed) { pressed = e; await R.pace(); await R.gate(); if (seen(e)) e.click(); }
        await sleep(700);
      }
      await sleep(2500);                       // главная после входа дорисовывается
    }
    if (!panel) draw();
    await R.work();
    const header = document.body.innerText.toUpperCase();
    if (!words.length || !header.includes(words[0])) {
      if (await R.need(`Не вижу на странице имя «${name}». Проверьте, что вошли именно под этим клиентом.`, ["Да, это он", "Войду заново"]) === 1) {
        R.need(`Выйдите и войдите под клиентом: ${name}.`);
        while (byId(HOME) && R.on("hometax")) await sleep(700);
        return;
      }
    }
    while (R.on("hometax")) {
      await R.gate();
      result = null;
      await R.flag("began");
      await run();
      if (!R.on("hometax")) return;
      if (result && !result.failed) {
        if (result.notes.some((n) => /вручную/.test(n))) await R.flag("partial");   // на сайте есть еще: это не «Собрано»
        if (result.notes.length) await R.need(`${result.notes.join("\n")}`, ["Понятно, дальше"]);
        return R.next();
      }
      const text = problem || `Скачалось не все:\n${STAGES.filter((s) => s.box.checked).map((s) => `${s.n}. ${s.title}: ${s.state.textContent}`).join("\n")}`;
      if (await R.need(text, ["Повторить", "Дальше без них"]) === 1) return R.next(false, true);
      if (!byId(HOME) && !seen(byId(MY + "_trigger1"))) await R.need("Откройте главную страницу Хомтакса (логотип вверху).", ["Открыл"]);
    }
  }
  setInterval(() => {
    if (!panel && (byId(HOME) || seen(byId(MY + "_trigger1")))) draw();
    if (R.on("hometax") && !routing && !running) { routing = true; follow().finally(() => { routing = false; }); }
  }, 1000);
})();
