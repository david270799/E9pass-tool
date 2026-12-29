// Панель E9pay на сайтах KICA: выбор клиента прямо на странице и весь путь
//   заявка (signra) → поиск в RA (webra.signgate) → выпуск (signra).
// Согласие с условиями, отправку заявки, подтверждение в RA и пароли делает человек.
(() => {
  if (window.top !== window || document.getElementById("e9pay-kica")) return;
  const send = (m) => chrome.runtime.sendMessage({ app: "kica", ...m }).catch(() => null);
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const seen = (el) => !!el && el.getClientRects().length > 0 && getComputedStyle(el).visibility !== "hidden";
  const click = (el) => el.dispatchEvent(new CustomEvent("e9pay-click", { bubbles: true }));   // см. page_click.js
  const same = (t) => (t || "").replace(/[^a-z가-힣]/gi, "").toLowerCase();
  async function until(get, sec) {
    for (let i = 0; i < sec * 4; i++) { const v = get(); if (v) return v; await sleep(250); }
    return null;
  }
  const R = window.__e9payRoute;                // общая полоска этапов
  const page = location.pathname;
  const PAGES = { apply: /\/apply\/applyIndvdlIssue\.sg$/, main: /\/main\.sg$/, applied: /\/searchIndvdlApplyCompletion\.sg$/,
    // выпуск: www.signgate.com (stepIndvdlIsue…) или e9pay.signra.com (stepIsue…)
    code: /\/issue\/step(Indvdl)?Isue\.sg$/, issue: /\/issue\/step(Indvdl)?IsueCert\w+\.sg$/, issued: /\/issue\/step(Indvdl)?IsueCmplt\.sg$/,
    list: /\/usrsch\/usrSchList\.sg$/, detail: /\/usrsch\/usrSchDetailView\.sg$/ };
  const at = Object.keys(PAGES).find((k) => PAGES[k].test(page));
  if (!at) { lost(); return; }

  const host = document.createElement("div");
  host.id = "e9pay-kica";
  const root = host.attachShadow({ mode: "open" });
  root.innerHTML = `<style>
    @media print{:host{display:none!important}}
    .box{position:fixed;left:20px;bottom:20px;z-index:2147483000;width:310px;background:#181818;color:#fff;border:1px solid #3a3a3a;
      border-radius:12px;padding:14px;font:13px/1.45 "Segoe UI","Malgun Gothic",sans-serif;box-shadow:0 8px 28px rgba(0,0,0,.45);text-align:left}
    .head{display:flex;align-items:center;margin-bottom:8px} b{flex:1;font-size:14px}
    .min{width:30px;height:26px;background:transparent;color:#fff;border:1px solid #555;border-radius:7px;font-size:16px;line-height:1;cursor:pointer}
    input{width:100%;box-sizing:border-box;height:34px;padding:0 10px;margin-bottom:8px;background:#121212;color:#fff;border:1px solid #444;border-radius:8px;font:inherit}
    .list{max-height:230px;overflow:auto} .c{display:block;width:100%;text-align:left;background:#242424;color:#fff;border:1px solid #333;
      border-radius:8px;padding:7px 10px;margin-bottom:5px;font:inherit;cursor:pointer} .c:hover,.c.now{border-color:#F5C518} .c small{color:#9a9a9a;display:block}
    .go{width:100%;border:0;border-radius:9px;padding:10px;margin-top:8px;background:#F5C518;color:#121212;font:inherit;font-weight:700;cursor:pointer}
    .link{display:block;background:none;border:0;color:#F5C518;padding:6px 0 0;font:inherit;cursor:pointer}
    .msg{color:#d0d0d0;white-space:pre-line} .r{display:flex;gap:10px;padding:2px 0} .r span:first-child{width:96px;flex:none;color:#9a9a9a}
    .ok{color:#3DDC84} .bad{color:#F5C518}
    .pill{position:fixed;left:20px;bottom:20px;z-index:2147483000;padding:9px 14px;background:#181818;color:#F5C518;border:1px solid #F5C518;
      border-radius:20px;font:700 13px "Segoe UI",sans-serif;cursor:pointer} [hidden]{display:none!important}</style>
    <div class="box"><div class="head"><b>E9pay: KICA</b><button class="min" title="Скрыть панель">–</button></div><div class="body"></div></div>
    <button class="pill" title="Показать панель" hidden>E9pay</button>`;
  document.documentElement.appendChild(host);
  const $ = (c) => root.querySelector(c), body = $(".body");
  $(".min").onclick = () => { $(".box").hidden = true; $(".pill").hidden = false; };
  $(".pill").onclick = () => { $(".box").hidden = false; $(".pill").hidden = true; };
  const make = (tag, cls, text) => Object.assign(document.createElement(tag), { className: cls || "", textContent: text || "" });
  const button = (text, fn, cls = "go") => { const b = make("button", cls, text); b.onclick = fn; return b; };
  const say = (text, ...more) => body.replaceChildren(make("div", "msg", text), ...more);
  const other = () => button("Выбрать другого клиента", choose, "link");

  // Сначала неготовые: «Получен» и «В процессе», потом «Собрано», в конце «Готово»
  const STAGE = { received: ["Получен", 0], progress: ["В процессе", 0], collected: ["Собрано", 1], done: ["Готово", 2] };
  const rank = (c) => (STAGE[c.stage] || ["", 0])[1];

  async function choose() {
    const r = await send({ t: "clients" });
    if (!r || r.error) return say((r && r.error) || "Обновите страницу (F5).", button("Еще раз", choose));
    const input = Object.assign(make("input"), { placeholder: "Имя или номер" }), list = make("div", "list");
    const draw = () => {
      const q = input.value.trim().toLowerCase();
      const found = r.clients.filter((c) => !q || (c.name || "").toLowerCase().includes(q) || (c.arc || "").includes(q))
        .sort((a, b) => rank(a) - rank(b) || (b.id === r.current) - (a.id === r.current));   // среди равных открытый в E9pay — первым
      list.replaceChildren(...found.slice(0, 60).map((c) => {
        const b = button("", async () => {
          const res = await chrome.runtime.sendMessage({ app: "route", t: "start", id: c.id }).catch(() => null);
          if (!res || res.error) return say((res && res.error) || "Не получилось.", other());
          start();
        }, c.id === r.current ? "c now" : "c");
        b.append(make("span", "", c.name || "без имени"), make("small", "", [STAGE[c.stage] && STAGE[c.stage][0], c.arc || "нет номера", c.id === r.current && "открыт в E9pay"].filter(Boolean).join(" · ")));
        if (rank(c)) b.style.opacity = "0.6";
        return b;
      }));
    };
    input.oninput = draw;
    body.replaceChildren(input, list);
    draw();
  }

  const FIXED = ["Исправил в E9pay — заполнить заново", "Исправил на сайте — дальше"];
  const rows = (res) => res.map(([k, v]) => { const d = make("div", "r"); d.append(make("span", "", k), make("span", v === "готово" ? "ok" : "bad", v)); return d; });

  // Главная страница → «신청하기», не торопясь: если открыть заявку сразу, сайт отвечает ошибкой
  async function openApply(job) {
    say(`${job.name}\nОткрываю заявку…`, other());
    await until(() => document.readyState === "complete", 30);
    const link = await until(() => [...document.querySelectorAll('a[href*="/apply/applyIndvdlIssue.sg"]')].find(seen), 10);
    await calm();
    await calm();
    await R.gate();
    if (!R.on("apply")) return;
    if (link) { click(link); await sleep(12000); }
    R.need("Заявка не открылась. Нажмите «신청하기» сами — дальше продолжу.");
  }
  // Вместо заявки — ошибка: один раз начать с главной самому, потом спросить
  async function retryApply() {
    if (R.route.flags.applyRetry && await R.need("Сайт KICA не открыл заявку. Подождите немного и начните еще раз.", ["Начать еще раз"]) !== 0) return;
    await R.flag("applyRetry");
    await R.work();
    await R.gate();
    if (R.on("apply")) location.assign("/web-signra/main.sg");
  }
  async function lost() {                       // незнакомая страница KICA посреди открытия заявки
    if (!/\.signra\.com$/.test(location.hostname) || window.opener || /print|popup/i.test(page)) return;
    await R.ready;
    const job = (await send({ t: "job" })) || {};
    if (!R.on("apply") || job.step !== "fill") return;
    await sleep(4000);
    return retryApply();
  }

  async function fillForm(job, again) {
    const form = () => seen(document.getElementById("devOrdrrNm"));
    const consent = () => ["prodIAgreeAll", "initActsAgreFrm"].some((id) => seen(document.getElementById(id)));
    if (R.on("apply") && !(await until(() => form() || consent(), 15))) return retryApply();
    if (!form()) {
      say(`${job.name}\n\nОтметьте согласие (모두동의) и нажмите «확인» — дальше заполню сам.`, other());
      R.need("Отметьте согласие с условиями (모두동의) и нажмите «확인».");
      while (!form()) await sleep(400);         // сколько нужно
    }
    await R.work();
    await R.gate();
    say(`${job.name}\nЗаполняю…`);
    const res = await window.__e9payRun(job.data, (t) => say(`${job.name}\n${t}`), again);
    await send({ t: "set", set: { site: location.origin } });
    const bad = res.filter((x) => x[1] !== "готово");
    say(`${job.name}\n${bad.length ? "Проверьте отмеченное желтым:" : "Все заполнено."}`, ...rows(res), other());
    if (bad.length) {
      const i = await R.need(bad.map(([k, v]) => `${k}: ${v}`).join("\n"), FIXED);
      if (i === 0) return refill();
      if (i !== 1) return;                      // маршрут закончен — ничего не отправляем
      if (!seen(document.querySelector('input[name="ordPw"]'))) return fillForm(job);
    }
    return submit(job);
  }
  async function refill() {                     // данные в программе изменились — взять их заново
    const old = (await send({ t: "job" })) || {};
    const res = await send({ t: "choose", id: R.route ? R.route.id : old.data.id });
    if (!res || res.error) { await R.need((res && res.error) || "Данные из E9pay не получены.", ["Еще раз"]); return refill(); }
    return fillForm((await send({ t: "job" })) || {}, true);
  }

  // Отправка: «확인» → «확인» → «신청». Сначала пять секунд, чтобы успеть нажать «Пауза»
  async function submit(job) {
    for (let i = 5; i > 0; i--) { say(`${job.name}\nВсе заполнено. Отправлю через ${i} с.\nЧтобы проверить — «Пауза» вверху.`, other()); await sleep(1000); await R.gate(); }
    if (!R.on("apply")) return say(`${job.name}\nМаршрут остановлен. Отправьте заявку сами.`, other());
    const second = () => { const b = document.querySelector("#pprsPrsntnSection .js-btn-step-confirm"); return seen(b) && b; };
    const apply = () => { const b = document.getElementById("apply"); return seen(b) && b; };
    const stuck = async (what) => {
      const err = window.__e9paySiteError();
      const i = await R.need(`${what}${err ? `\nСайт пишет: ${err}` : ""}\nИсправьте данные, спешить не нужно.`, FIXED);
      return i === 0 ? refill() : i === 1 ? submit(job) : undefined;
    };
    say(`${job.name}\nОтправляю…`);
    await window.__e9payCloseSiteError();      // прошлое сообщение сайта — чтобы не принять его за новое
    if (!second() && !apply()) {
      click(document.getElementById("aplyInfFormSubmit"));
      if (!(await until(() => second() || apply() || window.__e9paySiteError(), 12)) || (!second() && !apply())) return stuck("Сайт не принял форму.");
    }
    if (!apply()) {
      await R.pace();
      click(second());
      if (!(await until(apply, 12))) return stuck("Сайт не пропустил этап после формы.");
    }
    await R.pace();
    const total = document.querySelector("#payInfForm .total-price dd");
    if (!total || total.textContent.replace(/\D/g, "") !== "0") {
      say(`${job.name}\nПроверьте сумму и отправьте заявку сами.`, other());
      return R.need(`Сумма к оплате: ${total ? total.textContent.trim() : "не видна"}. Проверьте и нажмите «신청» сами.`);
    }
    await R.gate();
    if (!R.on("apply")) return;
    await send({ t: "set", set: { step: "filled" } });
    click(apply());
    await sleep(12000);                         // обычно открывается следующая страница
    return stuck("Заявка не отправилась.");
  }

  // ---------------------------------------------------------------- RA
  async function find(job) {
    say(`${job.name}\nИщу в RA…`);
    const type = document.getElementById("searchType"), q = document.getElementById("searchCont");
    const sub = document.getElementById("searchContSub"), go = document.getElementById("btnSearch");
    if (!type || !q || !sub || !go) return say("Сначала войдите в RA.", other());   // дальше — ra_login.js
    await R.pace();
    const birth = [...type.options].find((o) => /생년월일/.test(o.textContent)) || type.options[1];
    type.value = birth.value;
    type.dispatchEvent(new Event("change", { bubbles: true }));
    q.value = job.birth;
    sub.value = job.name;
    await send({ t: "set", set: { step: "found" } });
    await R.pace();
    click(go);
  }
  async function found(job) {
    await R.pace();
    // В списке RA имя закрыто звездочками («m****h»); полностью оно — в подсказке флажка строки.
    // Нет подсказки — сверяем первую и последнюю буквы: полное имя еще раз проверит страница заявки.
    const isHis = (tr) => {
      const box = tr.querySelector('input[type="checkbox"][title]');
      if (box && same(box.title) && !box.title.includes("*")) return same(box.title) === same(job.name);
      const names = [...tr.querySelectorAll("td")].map((td) => td.textContent.replace(/\s+/g, "").toLowerCase());
      const his = same(job.name);
      return names.some((n) => same(n) === his || (/^[a-z가-힣]\*{2,}[a-z가-힣]$/.test(n) && n[0] === his[0] && n.at(-1) === his.at(-1)));
    };
    let rows = [...new Set([...document.querySelectorAll('a[onclick*="goDetail"]')].map((a) => a.closest("tr")))]
      .filter((tr) => tr && tr.innerText.includes(job.birth) && isHis(tr));
    const waiting = rows.filter((tr) => /인가\s*대기/.test(tr.innerText));     // старые заявки уже подтверждены
    if (rows.length > 1 && waiting.length === 1) rows = waiting;
    if (rows.length === 1) {
      await send({ t: "set", set: { step: "detail" } });
      return click(rows[0].querySelector('a[onclick*="goDetail"]'));
    }
    await send({ t: "set", set: { step: "detail" } });   // дальше человек откроет нужную сам
    R.need(rows.length ? `В RA заявок этого клиента: ${rows.length}. Откройте нужную.` : "Заявка в RA не найдена. Проверьте даты поиска или откройте ее сами.");
    say(rows.length ? `${job.name}\nНайдено заявок: ${rows.length}. Откройте нужную сами.` : `${job.name}\nЗаявка не найдена. Проверьте даты поиска.`,
      button("Искать еще раз", () => find(job)), other());
  }
  async function detail(job) {
    const cell = document.getElementById("regCertNo");
    const nameCell = [...document.querySelectorAll("th")].find((th) => th.textContent.trim() === "이름");
    const shown = nameCell && nameCell.nextElementSibling;
    if (!cell || !shown) return say("Страница заявки не распознана.", other());
    if (same(shown.textContent) !== same(job.name)) R.need(`Открыта заявка другого человека. Нужен: ${job.name}`);
    if (same(shown.textContent) !== same(job.name)) return say(`Открыта заявка другого человека.\nВыбран: ${job.name}`, other());
    say(`${job.name}\n\nПроверьте данные клиента и подтвердите заявку сами. Как только появится 등록번호, перенесу его на страницу выпуска.`);
    const has = () => /^(\w{10,})-(\d{6,})$/.exec((document.getElementById("regCertNo") || cell).textContent.trim());
    if (!has()) R.need("Проверьте данные клиента и подтвердите заявку в RA. Дальше продолжу сам.");
    let m;
    while (!(m = has())) await sleep(500);
    await R.work();
    await R.gate();
    if (seen(document.getElementById("validationMessage"))) await until(() => !seen(document.getElementById("validationMessage")), 20);
    say(`${job.name}\n등록번호 получен, открываю выпуск…`);
    if (R.on("ra")) await R.next(true);
    await send({ t: "issue", code: m[1], ref: m[2] });
  }

  // ---------------------------------------------------------------- выпуск
  // Эта часть сайта выдает ошибку, если открыть ее не через меню «발급» или ввести и нажать все сразу.
  // Поэтому по шагам, как человек: меню → первое поле → второе поле → «확인», перед каждым действием 1–1,7 с
  const calm = () => sleep(1000 + Math.random() * 700);
  async function typeInto(el, value) {          // по одному знаку: сайт следит за нажатиями клавиш
    click(el);
    el.focus();
    const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
    for (let i = 0; i <= value.length; i++) {
      const key = { key: value[i - 1] || "Backspace", bubbles: true };
      el.dispatchEvent(new KeyboardEvent("keydown", key));
      set.call(el, value.slice(0, i));
      el.dispatchEvent(new Event("input", { bubbles: true }));
      el.dispatchEvent(new KeyboardEvent("keyup", key));
      await sleep(60 + Math.random() * 90);
    }
    el.dispatchEvent(new Event("change", { bubbles: true }));
    el.blur();
  }
  async function openIssue(job) {               // меню «발급»: страница откроется заново, и начнется code()
    say(`${job.name}\nОткрываю «발급»…`);
    const menu = await until(() => [...document.querySelectorAll('a[href*="/issue/stepIsue.sg"], a[href*="/issue/stepIndvdlIsue.sg"]')].find(seen), 10);
    await calm();
    await R.gate();
    await send({ t: "set", set: { step: "codes" } });
    if (menu) { click(menu); await sleep(8000); }
    return code(job);                           // меню не нашлось или не сработало
  }
  async function code(job) {
    const a = document.getElementById("authCode"), b = document.getElementById("authReference"), go = document.getElementById("issueAction");
    if (!a || !b || !go) return say("Поля 등록번호 не найдены.", other());
    await until(() => document.readyState === "complete", 30);
    say(`${job.name}\nВвожу 등록번호…`);
    await calm();                               // после загрузки сайт еще запускает свою программу защиты
    await calm();
    await typeInto(a, job.code);
    await calm();
    await typeInto(b, job.ref);
    await calm();
    await R.gate();
    if (a.value !== job.code || b.value !== job.ref) return again(job, "Сайт изменил введенный 등록번호.");
    await send({ t: "set", set: { step: "sent" } });
    say(`${job.name}\n등록번호 введен, нажимаю «확인»…`);
    click(go);
    await until(() => window.__e9paySiteError(), 20);   // обычно за это время открывается следующая страница
    return again(job, "Сайт не принял 등록번호.");
  }
  async function again(job, what) {             // номер не потерян: можно ввести еще раз
    const err = window.__e9paySiteError();
    say(`${job.name}\n${what}`, other());
    if (await R.need(`${what}${err ? `\nСайт пишет: ${err}` : ""}`, ["Ввести еще раз"]) !== 0) return;
    await window.__e9payCloseSiteError();
    return openIssue(job);
  }
  async function disk(job) {
    say(`${job.name}\nВыбираю 하드디스크…`);
    const hdd = () => [...document.querySelectorAll("#MediaSet_2 button")].find((x) => x.textContent.trim() === "하드디스크" && seen(x));
    const b = await until(hdd, 40);
    if (b) {
      await calm();
      click(b);
      await calm();
      const ok = document.querySelector("#nx-targetMedia-select .btn-ok");
      if (seen(ok)) click(ok);
    }
    say(`${job.name}\n\n${b ? "" : "Выберите 하드디스크. "}Введите пароль сертификата два раза и нажмите «확인».`);
    // кнопка — на случай, если страницу «готово» узнать не удалось
    R.need(`${b ? "" : "Выберите 하드디스크. "}Введите пароль сертификата два раза и нажмите «확인».`, ["Сертификат уже выпущен — дальше"])
      .then((i) => { if (i === 0) issued(job); });
    const pw = await until(() => { const p = document.getElementById("nx_issue_cert_pw"); return seen(p) && p; }, 20);
    if (pw) pw.focus();
  }

  // Договор: кнопка печати на странице «заявка принята». В отдельном Chrome печать сразу уходит в PDF
  async function contract(job) {
    while (R.on("apply")) {
      const link = document.getElementById("printOutApply"), r = await send({ t: "contract", begin: true });
      if (!r || !("saved" in r)) return;        // программа старой версии
      say(`${job.name}\nЗаявка отправлена. Сохраняю договор…`);
      await R.pace();
      await R.gate();
      if (seen(link)) click(link);
      for (let i = 0; i < 45 && R.on("apply"); i++) {
        await sleep(1000);
        const s = await send({ t: "contract" });
        if (s && s.saved) return R.work();
      }
      if (!R.on("apply")) return;
      const i = await R.need("Договор не сохранился. Если открылось окно печати — сохраните его сами или нажмите «Еще раз».", ["Еще раз", "Дальше без договора"]);
      if (i !== 0) return R.flag("noContract");
    }
  }

  async function issued(job) {
    say(`✓ Сертификат выпущен: ${job.name}\n\n${R.on("issue") ? "Открываю Хомтакс…" : "Теперь войдите с ним в Хомтакс."}`);
    await R.work();
    await sleep(3000);
    if (R.on("issue")) await R.next();
    await send({ t: "clear" });
  }

  async function start() {
    await R.ready;
    const job = (await send({ t: "job" })) || {};
    if (at === "apply") {
      if (job.step === "fill") return fillForm(job);
      if (R.on("apply") && job.step === "filled") {
        say(`${job.name}\nСтраница открыта заново.`, other());
        if (await R.need("Заявка не дошла до конца. Заполнить ее заново?", ["Да, заполнить"]) === 0) return refill();
      }
      return choose();
    }
    if (at === "main") {
      if (job.step !== "fill") return choose();
      return R.on("apply") ? openApply(job) : say(job.name, other());
    }
    if (!job.name) return at === "list" || at === "applied" ? choose() : host.remove();
    if (at === "applied") {
      say(`${job.name}\nЗаявка отправлена.`, button("Найти в RA", () => send({ t: "ra" })), other());
      if (!R.on("apply")) return;
      await contract(job);
      for (let i = 3; i > 0; i--) { say(`${job.name}\nЗаявка отправлена. Перехожу в RA через ${i} с.`); await sleep(1000); await R.gate(); }
      return R.on("apply") ? R.next() : undefined;
    }
    if (at === "list") return job.step === "found" ? found(job) : job.step === "find" ? find(job)
      : say(job.name, button("Найти этого клиента", () => find(job)), other());
    if (at === "detail") return detail(job);
    if (at === "code") {
      if (job.code && job.step === "issue") return openIssue(job);
      if (job.code && job.step === "codes") return code(job);
      if (job.code && job.step === "sent") return again(job, "Сайт вернул на ввод 등록번호.");
      if (R.on("issue")) R.need("Сайт вернул на ввод 등록번호. Введите его вручную или нажмите этап «RA» вверху, чтобы взять заново.");
      return say(`${job.name}\n등록번호 появится здесь после подтверждения в RA.`, other());
    }
    if (at === "issue") {                       // номер принят — больше он не нужен
      if (job.step === "sent") await send({ t: "set", set: { step: "disk", code: "", ref: "" } });
      return job.step === "sent" || job.step === "disk" ? disk(job) : undefined;
    }
    if (at === "issued") return issued(job);
  }
  start();
})();
