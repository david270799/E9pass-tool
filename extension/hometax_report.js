// Просмотрщик ClipReport (sesw.hometax.go.kr): дождаться готового документа и нажать «인쇄».
(async () => {
  const send = (m) => chrome.runtime.sendMessage({ app: "hometax", ...m }).catch(() => ({}));
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  // Пауза между действиями, 0,5–3 с: не торопить сайт и дать странице спокойно отработать прошлое нажатие
  const pace = () => sleep(500 + Math.random() * 2500);
  const loadedAt = performance.timeOrigin;      // просмотрщик перезагружается после «공개» и «일괄출력»
  const shown = (el) => el && !el.disabled && el.getClientRects().length > 0;
  const printButton = () => [...document.querySelectorAll("button.report_menu_print_button")].find(shown);
  const pages = () => {
    const el = document.querySelector('[id^="re_totalCountNumber"]');
    return el ? parseInt((el.value || el.textContent || "").replace(/\D/g, ""), 10) || 0 : 0;
  };

  let ready = 0, old = 0, asked = false;
  send({ t: "report", loadedAt, early: true });   // новый документ начал грузиться
  for (let i = 0; i < 720; i++) {               // до 6 минут: большой документ
    await sleep(500);
    if (!printButton() || !pages()) { ready = 0; continue; }
    if (++ready < 2) continue;                  // страницы посчитаны и кнопка держится
    const st = (await send({ t: "report", loadedAt })) || {};
    if (st.stop) return;
    if (st.old) {                               // прежний вид, со скрытыми данными
      old++;
      if (old > 10 && !asked) { asked = true; await send({ t: "name" }); }
      if (old < 26) continue;                   // так и не обновился — напечатать, но отметить «проверьте»
    } else if (!st.go) continue;
    const ok = await send({ t: "print", check: !!st.old });
    if (!ok || !ok.go) return;
    await pace();
    // просмотрщик открывает свое окно «PDF / страницы» с еще одной кнопкой «인쇄»;
    // пока большой документ догружается, первое нажатие может не сработать — повторяем
    for (let k = 0; k < 160; k++) {
      if (k % 16 === 0 && printButton()) printButton().click();
      await sleep(250);
      const b = [...document.querySelectorAll('.report_popup_view button.report_view_button[title="인쇄"]')].find(shown);
      if (b) { await pace(); b.click(); return; }
    }
    return;
  }
})();
