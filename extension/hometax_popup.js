// Окна документов Хомтакса: «공개» в 지급명세서, выбор «개인정보 공개» и «일괄출력» в 종합소득세 신고서.
(async () => {
  if (window.top !== window || !location.pathname.endsWith("/popup.html")) return;
  const send = (m) => chrome.runtime.sendMessage({ app: "hometax", ...m }).catch(() => ({}));
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const $ = (id) => { const e = document.getElementById(id); return e && e.getClientRects().length ? e : null; };
  async function choose(id) {                   // переключатель: через подпись, как человек
    const radio = document.getElementById(id);
    if (radio.checked) return false;
    (document.querySelector(`label[for="${id}"]`) || radio).click();
    await sleep(300);
    if (!radio.checked) radio.click();
    return true;
  }

  let what = null;
  for (let i = 0; i < 80 && !what; i++) {       // до 40 с: окна Хомтакса грузятся не сразу
    what = $("mf_mskApplcYn_input_1") || $("mf_mskApplcYn") ? "pay" : $("mf_triMatePrint") ? "tax"
      : $("mf_trigger1") && document.getElementById("mf_ntplInfpYn_input_0") ? "privacy" : null;
    if (!what) await sleep(500);
  }
  if (!what) return;
  const mine = await send({ t: "popup", what });
  if (!mine || !mine.ok) return;

  if (what === "pay") {
    chrome.runtime.onMessage.addListener((msg) => {
      if (msg.t !== "clickName") return;
      const a = document.querySelector('[id*="group8_"] table a, .left table a, .left td a');
      if (a) a.click();
    });
    const at = Date.now();
    await send({ t: "public", at: (await choose("mf_mskApplcYn_input_1")) ? at : 0 });
  }

  if (what === "privacy") {
    await sleep(500);
    await choose("mf_ntplInfpYn_input_0");
    await sleep(300);
    await send({ t: "public", at: Date.now() });
    $("mf_trigger1").click();                   // «적용» — окно закроется само
  }

  if (what === "tax") {
    let st = {};
    for (let i = 0; i < 50 && !st.public; i++) { await sleep(500); st = await send({ t: "state" }); }
    const check = !st.public;                   // окно «개인정보 공개» не появилось — отметить «проверьте»
    for (let i = 0; i < 40 && !st.shown && !check; i++) {
      if (i === 6) await send({ t: "front" });
      await sleep(500); st = await send({ t: "state" }); }
    const forms = () => [...document.querySelectorAll('input[type=checkbox][id^="mf_gen_FrmlList_"]')];
    if (forms().some((f) => !f.checked) && $("mf_trigger_FrmlChec")) { $("mf_trigger_FrmlChec").click(); await sleep(500); }
    await send({ t: "front" });
    await sleep(500);
    const unchecked = check || forms().some((f) => !f.checked);
    await send({ t: "confirm" });
    const accepted = () => document.documentElement.dataset.e9payBatch === "1";
    for (let k = 0; k < 3 && !accepted() && !st.batchLoaded; k++) {   // «일괄출력»: все формы одним документом
      const b = $("mf_triMatePrint");
      if (!b) return;
      await send({ t: "batch", at: Date.now(), check: unchecked });
      b.click();
      // сайт готовит документ до 3 минут; повторяем, только если он вообще не отозвался
      for (let i = 0; i < 40 && !accepted() && !st.batchLoaded; i++) { await sleep(500); st = (await send({ t: "state" })) || {}; }
    }
  }
})();
