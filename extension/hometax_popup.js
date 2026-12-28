// Окно «지급명세서 미리보기»: показать данные работодателя («공개») и дать знать просмотрщику, что можно печатать.
(async () => {
  if (window.top !== window || !location.pathname.endsWith("/popup.html")) return;
  const send = (m) => chrome.runtime.sendMessage({ app: "hometax", ...m }).catch(() => ({}));
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const visible = (el) => el && el.offsetParent !== null;

  let radio = null;
  for (let i = 0; i < 60 && !radio; i++) {      // до 30 с: окно Хомтакса грузится не сразу
    radio = document.getElementById("mf_mskApplcYn_input_1");
    if (!visible(radio && radio.closest(".w2radio"))) radio = null;
    if (!radio) await sleep(500);
  }
  if (!radio) return;                           // другое окно Хомтакса — не наше
  const job = await send({ t: "popup" });
  if (!job || !job.name) return;                // открыто человеком, а не выгрузкой

  chrome.runtime.onMessage.addListener((msg) => {
    if (msg.t === "title") document.title = msg.name;       // имя PDF = заголовок окна
    if (msg.t === "clickName") {
      const a = document.querySelector('[id*="group8_"] table a, .left table a, .left td a');
      if (a) a.click();
    }
  });
  if (radio.checked) { await send({ t: "public", at: 0 }); return; }
  const at = Date.now();
  (document.querySelector('label[for="mf_mskApplcYn_input_1"]') || radio).click();
  await sleep(300);
  if (!radio.checked) radio.click();
  await send({ t: "public", at });
})();
