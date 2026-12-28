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
  const page = location.pathname;
  const PAGES = { apply: /\/apply\/applyIndvdlIssue\.sg$/, main: /\/main\.sg$/, applied: /\/searchIndvdlApplyCompletion\.sg$/,
    code: /\/issue\/stepIsue\.sg$/, issue: /\/issue\/stepIsueCertIsue\.sg$/, issued: /\/issue\/stepIsueCmplt\.sg$/,
    list: /\/usrsch\/usrSchList\.sg$/, detail: /\/usrsch\/usrSchDetailView\.sg$/ };
  const at = Object.keys(PAGES).find((k) => PAGES[k].test(page));
  if (!at) return;

  const host = document.createElement("div");
  host.id = "e9pay-kica";
  const root = host.attachShadow({ mode: "open" });
  root.innerHTML = `<style>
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

  async function choose() {
    const r = await send({ t: "clients" });
    if (!r || r.error) return say((r && r.error) || "Обновите страницу (F5).", button("Еще раз", choose));
    const input = Object.assign(make("input"), { placeholder: "Имя или номер" }), list = make("div", "list");
    const draw = () => {
      const q = input.value.trim().toLowerCase();
      const found = r.clients.filter((c) => !q || (c.name || "").toLowerCase().includes(q) || (c.arc || "").includes(q))
        .sort((a, b) => (b.id === r.current) - (a.id === r.current));     // открытый сейчас в E9pay — первым
      list.replaceChildren(...found.slice(0, 60).map((c) => {
        const b = button("", async () => {
          const res = await send({ t: "choose", id: c.id });
          if (!res || res.error) return say((res && res.error) || "Не получилось.", other());
          start();
        }, c.id === r.current ? "c now" : "c");
        b.append(make("span", "", c.name || "без имени"), make("small", "", `${c.arc || "нет номера"}${c.id === r.current ? " · открыт в E9pay" : ""}`));
        return b;
      }));
    };
    input.oninput = draw;
    body.replaceChildren(input, list);
    draw();
  }

  async function fillForm(job) {
    if (!seen(document.getElementById("devOrdrrNm"))) {
      say(`${job.name}\n\nОтметьте согласие (모두동의) и нажмите «확인» — дальше заполню сам.`, other());
      if (!(await until(() => seen(document.getElementById("devOrdrrNm")), 900))) return;
    }
    say(`${job.name}\nЗаполняю…`);
    const res = await window.__e9payRun(job.data, (t) => say(`${job.name}\n${t}`));
    await send({ t: "set", set: { step: "filled", site: location.origin } });
    const good = res.every((x) => x[1] === "готово");
    say(`${job.name}\n${good ? "Все заполнено. Проверьте и нажмите «확인»." : "Проверьте отмеченное желтым:"}`,
      ...res.map(([k, v]) => { const d = make("div", "r"); d.append(make("span", "", k), make("span", v === "готово" ? "ok" : "bad", v)); return d; }),
      button("Заполнить еще раз", async () => { await send({ t: "set", set: { step: "fill" } }); start(); }, "link"), other());
  }

  // ---------------------------------------------------------------- RA
  async function find(job) {
    say(`${job.name}\nИщу в RA…`);
    const type = document.getElementById("searchType"), q = document.getElementById("searchCont");
    const sub = document.getElementById("searchContSub"), go = document.getElementById("btnSearch");
    if (!type || !q || !sub || !go) return say("Поля поиска не найдены.", other());
    const birth = [...type.options].find((o) => /생년월일/.test(o.textContent)) || type.options[1];
    type.value = birth.value;
    type.dispatchEvent(new Event("change", { bubbles: true }));
    q.value = job.birth;
    sub.value = job.name;
    await send({ t: "set", set: { step: "found" } });
    click(go);
  }
  async function found(job) {
    await sleep(500);
    const rows = [...new Set([...document.querySelectorAll('a[onclick*="goDetail"]')].map((a) => a.closest("tr")))]
      .filter((tr) => tr && same(tr.innerText).includes(same(job.name)) && tr.innerText.includes(job.birth));
    if (rows.length === 1) {
      await send({ t: "set", set: { step: "detail" } });
      return click(rows[0].querySelector('a[onclick*="goDetail"]'));
    }
    await send({ t: "set", set: { step: "detail" } });   // дальше человек откроет нужную сам
    say(rows.length ? `${job.name}\nНайдено заявок: ${rows.length}. Откройте нужную сами.` : `${job.name}\nЗаявка не найдена. Проверьте даты поиска.`,
      button("Искать еще раз", () => find(job)), other());
  }
  async function detail(job) {
    const cell = document.getElementById("regCertNo");
    const nameCell = [...document.querySelectorAll("th")].find((th) => th.textContent.trim() === "이름");
    const shown = nameCell && nameCell.nextElementSibling;
    if (!cell || !shown) return say("Страница заявки не распознана.", other());
    if (same(shown.textContent) !== same(job.name)) return say(`Открыта заявка другого человека.\nВыбран: ${job.name}`, other());
    say(`${job.name}\n\nПроверьте данные клиента и подтвердите заявку сами. Как только появится 등록번호, перенесу его на страницу выпуска.`);
    const m = await until(() => /^(\w{10,})-(\d{6,})$/.exec((document.getElementById("regCertNo") || cell).textContent.trim()), 1800);
    if (!m) return;
    if (seen(document.getElementById("validationMessage"))) await until(() => !seen(document.getElementById("validationMessage")), 20);
    say(`${job.name}\n등록번호 получен, открываю выпуск…`);
    await send({ t: "issue", code: m[1], ref: m[2] });
  }

  // ---------------------------------------------------------------- выпуск
  async function code(job) {
    const a = document.getElementById("authCode"), b = document.getElementById("authReference"), go = document.getElementById("issueAction");
    if (!a || !b || !go) return say("Поля 등록번호 не найдены.", other());
    a.value = job.code;
    b.value = job.ref;
    for (const e of [a, b]) for (const t of ["input", "change"]) e.dispatchEvent(new Event(t, { bubbles: true }));
    await send({ t: "set", set: { step: "disk", code: "", ref: "" } });
    say(`${job.name}\n등록번호 введен.`);
    click(go);
  }
  async function disk(job) {
    say(`${job.name}\nВыбираю 하드디스크…`);
    const hdd = () => [...document.querySelectorAll("#MediaSet_2 button")].find((x) => x.textContent.trim() === "하드디스크" && seen(x));
    const b = await until(hdd, 40);
    if (b) {
      await sleep(700);
      click(b);
      await sleep(900);
      const ok = document.querySelector("#nx-targetMedia-select .btn-ok");
      if (seen(ok)) click(ok);
    }
    say(`${job.name}\n\n${b ? "" : "Выберите 하드디스크. "}Введите пароль сертификата два раза и нажмите «확인».`);
    const pw = await until(() => { const p = document.getElementById("nx_issue_cert_pw"); return seen(p) && p; }, 20);
    if (pw) pw.focus();
  }

  async function start() {
    const job = (await send({ t: "job" })) || {};
    if (at === "apply") return job.step === "fill" ? fillForm(job) : choose();
    if (at === "main") return job.step === "fill" ? say(`${job.name}\n\nНажмите «신청하기» — форма заполнится сама.`, other()) : choose();
    if (!job.name) {
      return at === "list" || at === "applied" ? choose() : host.remove();
    }
    if (at === "applied") return say(`${job.name}\nЗаявка отправлена.`, button("Найти в RA", () => send({ t: "ra" })), other());
    if (at === "list") return job.step === "found" ? found(job) : job.step === "find" ? find(job)
      : say(job.name, button("Найти этого клиента", () => find(job)), other());
    if (at === "detail") return detail(job);
    if (at === "code") return job.step === "issue" && job.code ? code(job) : say(`${job.name}\n등록번호 появится здесь после подтверждения в RA.`, other());
    if (at === "issue") return job.step === "disk" ? disk(job) : undefined;
    if (at === "issued") { await send({ t: "clear" }); say(`✓ Сертификат выпущен: ${job.name}\n\nТеперь войдите с ним в Хомтакс.`); }
  }
  start();
})();
