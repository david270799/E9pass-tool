// www.nhis.or.kr: одна кнопка «Скачать страховку» (건강보험 자격득실확인서).
// После входа: страница справки → «주민등록번호 표시하여 출력» → 검색 → 프린트 발급 → 확인 → PDF.
// Страница перезагружается посреди работы, поэтому шаг хранит nhis_background.js.
(() => {
  if (window.top !== window || document.getElementById("e9pay-nhis")) return;
  const R = window.__e9payRoute;                // общая полоска этапов
  const PAGE = "/nhis/minwon/jpAea00401.do";
  const SIGN = /^\/nhis\/etc\/(personalSignLoginNew|regPersonalSignNew)\.do$/;   // регистрация сертификата
  if (location.pathname !== PAGE && !SIGN.test(location.pathname) && !/^\/nhis\/(index\.do|etc\/personalLoginPage\.do)?$/.test(location.pathname)) return;
  const send = (m) => chrome.runtime.sendMessage({ app: "nhis", ...m }).catch(() => null);
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const seen = (el) => !!el && el.getClientRects().length > 0;
  async function visible(get, sec, error) {
    for (let i = 0; i < sec * 4; i++) { const e = get(); if (seen(e)) return e; await sleep(250); }
    throw new Error(error);
  }
  const button = (fn) => document.querySelector(`button[onclick*="${fn}("]`);

  const host = document.createElement("div");
  host.id = "e9pay-nhis";
  const root = host.attachShadow({ mode: "open" });
  root.innerHTML = `<style>
    @media print{:host{display:none!important}}
    .box{position:fixed;left:20px;bottom:20px;z-index:2147483000;width:280px;background:#181818;color:#fff;border:1px solid #3a3a3a;
      border-radius:12px;padding:14px;font:13px/1.45 "Segoe UI","Malgun Gothic",sans-serif;box-shadow:0 8px 28px rgba(0,0,0,.45)}
    .box.ok{border:2px solid #3DDC84} .head{display:flex;align-items:center;margin-bottom:10px} b{flex:1;font-size:14px}
    .min{width:30px;height:26px;background:transparent;color:#fff;border:1px solid #555;border-radius:7px;font-size:16px;line-height:1;cursor:pointer}
    .go{width:100%;border:0;border-radius:9px;padding:10px;background:#F5C518;color:#121212;font:inherit;font-weight:700;cursor:pointer}
    .go:disabled{opacity:.5;cursor:default} .msg{margin-top:9px;color:#b8b8b8} .msg:empty{display:none}
    .msg.ok{color:#3DDC84;font-size:15px;font-weight:700} .msg.bad{color:#FF6B6E}
    .pill{position:fixed;left:20px;bottom:20px;z-index:2147483000;padding:9px 14px;background:#181818;color:#F5C518;border:1px solid #F5C518;
      border-radius:20px;font:700 13px "Segoe UI",sans-serif;cursor:pointer} [hidden]{display:none!important}</style>
    <div class="box"><div class="head"><b>E9pay: страховка</b><button class="min" title="Скрыть панель">–</button></div>
      <button class="go">Скачать страховку</button><div class="msg"></div></div><button class="pill" title="Показать панель" hidden>E9pay</button>`;
  document.documentElement.appendChild(host);
  if (SIGN.test(location.pathname)) host.style.display = "none";   // здесь скачивать нечего
  const $ = (c) => root.querySelector(c);
  $(".min").onclick = () => { $(".box").hidden = true; $(".pill").hidden = false; };
  $(".pill").onclick = () => { $(".box").hidden = false; $(".pill").hidden = true; };
  function say(text, cls = "", busy = false) {
    $(".msg").textContent = text;
    $(".msg").className = "msg " + cls;
    $(".box").classList.toggle("ok", cls === "ok");
    $(".go").disabled = busy;
  }
  async function fail(e) {
    await send({ t: "stop" });
    say(e.message, "bad");
    if (!R.on("nhis")) return;
    if (await R.need(`Страховка: ${e.message}`, ["Повторить", "Закончить без нее"]) === 1) return R.next(false, true);
    $(".go").click();
  }

  $(".go").onclick = async () => {
    say("Начинаю…", "", true);
    const r = await send({ t: "start" });
    if (!r || r.error) return fail(new Error((r && r.error) || "Перезагрузите страницу (F5)."));
    location.assign(PAGE);
  };

  async function checkbox() {                   // с полным номером: иначе в справке будут звездочки
    const box = document.getElementById("juminYn");
    if (box && !box.checked) { (box.closest("label") || box).click(); await sleep(300); }
    if (!box || !box.checked) throw new Error("Не отметилась галочка «주민등록번호 표시하여 출력».");
  }

  async function step(job) {
    if (location.pathname !== PAGE) throw new Error("Сначала войдите на сайт под клиентом и нажмите еще раз.");
    if (job.step === "search") {
      say("Открываю список…", "", true);
      const b = await visible(() => button("fn_search"), 20, "Кнопка «검색» не найдена.");
      await R.pace();
      await checkbox();
      await R.pace();
      await send({ t: "step", step: "print" });
      b.click();
      await sleep(15000);                       // обычно страница за это время перезагружается
      if ((await send({ t: "state" }) || {}).step === "print") await print();
      return;
    }
    if (job.step === "print") await print();
  }

  async function print() {
    say("Заказываю справку…", "", true);
    const b = await visible(() => button("fn_print_local"), 25, "Кнопка «프린트 발급» не найдена: возможно, у клиента нет записей.");
    await R.pace();
    await checkbox();
    await R.gate();
    b.click();
    const ok = await visible(() => document.getElementById("modal-confirm"), 15, "Сайт не спросил подтверждение.");
    await R.pace();
    await send({ t: "step", step: "download" });
    ok.click();
    say("Жду PDF…", "", true);
    for (let i = 0; i < 180; i++) {
      await sleep(500);
      const st = await send({ t: "state" });
      if (st && st.done) {
        await send({ t: "stop" });
        if (!st.saved) return fail(new Error(`PDF скачан в «Загрузки», но в общую папку не попал: ${st.why}`));
        say(R.on("nhis") ? "✓ Сделано: страховка скачана." : "✓ Сделано: nhis.pdf в общей папке. В E9pay нажмите «Забрать».", "ok");
        return R.on("nhis") ? R.next() : undefined;
      }
    }
    throw new Error("PDF не скачался за 90 секунд.");
  }

  // Первый вход клиента: сайт просит зарегистрировать сертификат. Номер ID-карты впишу сам, сертификат и пароль — человек
  const press = (el, how = "click") => el.dispatchEvent(new CustomEvent("e9pay-" + how, { bubbles: true }));   // см. page_click.js
  const letters = (t) => (t || "").replace(/[^a-z가-힣]/gi, "").toLowerCase();
  async function wait(get, sec) {
    for (let i = 0; i < sec * 4; i++) { const v = get(); if (v) return v; await sleep(250); }
    return null;
  }
  // Окно сертификата: открыть → 하드디스크 → строка клиента. Пароль и «확인» — человек
  async function certificate(open) {
    await R.work();                             // дальше сам, пока не дойдет до пароля
    await R.pace();
    await R.gate();
    if (!R.on("nhis")) return;
    press(open);
    const name = R.route.name, hdd = await wait(() => { const b = document.getElementById("xwup_media_hdd"); return seen(b) && b; }, 25);
    let row = null;
    if (hdd) {
      await R.pace();
      press(hdd);
      const until = (tr) => (/20\d\d-\d\d-\d\d/.exec(tr.textContent) || [""])[0];
      const mine = () => [...document.querySelectorAll("#xwup_cert_table tbody tr")].filter((tr) => seen(tr) && letters(tr.textContent).includes(letters(name)))
        .sort((a, b) => until(b).localeCompare(until(a)))[0];               // несколько — с самым поздним сроком
      row = await wait(mine, 10);
      if (row) {
        await R.pace();
        press(row.querySelector("td:nth-of-type(2) div") || row.querySelector("td") || row, "press");
        await sleep(400);
        row = /selected/.test((mine() || row).className) ? row : null;
      }
      const pw = [...document.querySelectorAll('#xwup_certselect_tek_input1, #xwup_certselect_lite_input1')].find(seen);
      if (pw) pw.focus();
    }
    const text = row ? `Выбран сертификат: ${name}. Введите пароль и нажмите «확인».`
      : `${hdd ? "" : "Окно сертификата не открылось. "}Выберите сертификат клиента: ${name}, введите пароль и нажмите «확인».`;
    R.need(text, ["Открыть окно сертификата еще раз"]).then((i) => { if (i === 0) certificate(open); });
  }
  // Кнопка входа: на главной «로그인», на странице входа — «공동·금융 인증서»
  let entered = false;
  async function login() {
    if (entered) return;
    const onLogin = location.pathname === "/nhis/etc/personalLoginPage.do";
    const link = await wait(() => (onLogin ? [...document.querySelectorAll("a.login-link")].find((a) => seen(a) && /^공동금융인증서/.test(a.textContent.replace(/[^가-힣]/g, "")))
      : [...document.querySelectorAll('a[href*="personalLoginPage.do"]')].find(seen)), 8);
    if (!link || entered) return;
    entered = true;
    if (onLogin) return certificate(link);
    await R.work();
    await R.pace();
    await R.gate();
    if (R.on("nhis")) press(link);
  }

  let registered = null;
  async function registration() {
    const text = document.getElementById("modal-message"), ok = document.getElementById("modal-confirm");
    if (/personalSignLoginNew/.test(location.pathname) && seen(ok) && text && /인증서/.test(text.textContent) && /등록/.test(text.textContent)) {
      await R.work();
      await R.pace();
      ok.click();                               // «сертификат не зарегистрирован, зарегистрировать?»
      return;
    }
    if (/regPersonalSignNew/.test(location.pathname)) {
      const login = document.querySelector('#cms-content a[href*="personalLoginPage.do"]');
      if (seen(login) && registered !== login) { registered = login; await R.work(); await R.pace(); login.click(); }
      return;
    }
    const a = document.getElementById("juminNo1"), b = document.getElementById("juminNo2");
    if (!seen(a) || !seen(b) || registered === a) return;
    registered = a;
    await R.work();
    if (!(await R.idCard(a, b))) return;
    const go = [...document.querySelectorAll('#Register-Certificate button[onclick*="regSign"]')].find(seen);
    if (!go) { R.need("Номер ID-карты введен. Нажмите «인증서선택», выберите сертификат клиента и введите пароль."); return; }
    return certificate(go);
  }

  // Маршрут: дождаться входа и начать самому
  async function follow() {
    await R.ready;
    let last = "";
    while (true) {
      await sleep(1000);
      if (!R.on("nhis")) continue;
      await registration();
      const inside = !SIGN.test(location.pathname) && location.pathname !== "/nhis/etc/personalLoginPage.do" && location.pathname !== "/nhis/"
        && ![...document.querySelectorAll("button, a")].some((e) => e.textContent.trim() === "회원가입" && seen(e));
      if (!inside) {
        if (!R.route.flags.nhisLogin) await R.flag("nhisLogin");       // вход на глазах у маршрута — значит, свежий
        const text = `Войдите на nhis.or.kr с сертификатом клиента: ${R.route.name}. Если сайт попросит зарегистрировать сертификат — зарегистрируйте.`;
        if (last !== text && !registered && !entered) { last = text; R.need(text); }
        if (!SIGN.test(location.pathname)) await login();
        continue;
      }
      if (!R.route.flags.nhisLogin) {           // уже был вход: возможно, прошлого клиента
        if (await R.need(`На nhis.or.kr уже выполнен вход. Это точно ${R.route.name}?`, ["Да, это он", "Нет, войду заново"]) === 1) {
          await R.flag("nhisLogin");
          return R.need(`Выйдите из nhis.or.kr и войдите под клиентом: ${R.route.name}.`);
        }
        await R.flag("nhisLogin");
      }
      await R.work();
      await R.gate();
      return $(".go").click();
    }
  }
  send({ t: "state" }).then((job) => {
    if (job && job.mine && !job.done && job.step !== "download") step(job).catch(fail);
    else follow();
  });
})();
