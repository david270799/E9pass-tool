// Хомтакс, окно сертификатов (NTSMagicLine4Web, отдельный фрейм): выбрать сертификат клиента маршрута.
// Пароль вводит и подтверждает человек.
(() => {
  if (window.top === window) return;
  const send = (m) => chrome.runtime.sendMessage({ app: "route", ...m }).catch(() => null);
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const pace = () => sleep(500 + Math.random() * 2500);   // не торопить сайт
  const seen = (el) => !!el && el.getClientRects().length > 0;
  const letters = (t) => (t || "").replace(/[^a-z가-힣]/gi, "").toLowerCase();
  const rows = () => [...document.querySelectorAll('tr[id^="row"][id$="dataTable"]')].filter((tr) => seen(tr) && tr.querySelector("a"));
  const date = (tr) => (/20\d\d[-./]\d\d[-./]\d\d/.exec(tr.textContent) || [""])[0];
  async function wait(get, sec) {
    for (let i = 0; i < sec * 4; i++) { const v = get(); if (v) return v; await sleep(250); }
    return null;
  }

  let handled = false;                          // одно открытие окна — один выбор
  setInterval(async () => {
    const pw = document.getElementById("input_cert_pw");
    if (!seen(pw)) { handled = false; return; }
    if (handled) return;
    handled = true;
    const st = await send({ t: "state" }), route = st && st.route;
    if (!route || route.step !== "hometax" || route.paused) return;
    const mine = () => rows().filter((tr) => letters(tr.querySelector("td").textContent).includes(letters(route.name)))
      .sort((a, b) => date(b).localeCompare(date(a)))[0];                   // несколько — с самым поздним сроком
    let row = await wait(mine, 6);
    const hdd = document.getElementById("stg_hdd");
    if (!row && seen(hdd)) { await pace(); hdd.click(); row = await wait(mine, 10); }
    if (row) {
      await pace();
      (row.querySelector("a span") || row.querySelector("a")).click();
    }
    pw.focus();
    await send({ t: "need", text: row ? `Выбран сертификат: ${route.name}. Введите пароль и нажмите «확인».`
      : `Сертификат клиента не нашелся в списке. Выберите его сами: ${route.name}, введите пароль и нажмите «확인».` });
  }, 700);
})();
