// Просмотрщик ClipReport (sesw.hometax.go.kr): дождаться готового документа и нажать «인쇄».
(async () => {
  const send = (m) => chrome.runtime.sendMessage({ app: "hometax", ...m }).catch(() => ({}));
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const loadedAt = performance.timeOrigin;      // просмотрщик перезагружается после «공개»
  const printButton = () => {
    const b = document.querySelector("button.report_menu_print_button");
    return b && !b.disabled && b.offsetParent !== null ? b : null;
  };
  const pages = () => {
    const el = document.querySelector('[id^="re_totalCountNumber"]');
    return el ? parseInt((el.value || el.textContent || "").replace(/\D/g, ""), 10) || 0 : 0;
  };

  let ready = 0, waited = 0, asked = false;
  for (let i = 0; i < 180; i++) {               // до 90 с
    await sleep(500);
    if (!printButton() || !pages()) { ready = 0; continue; }
    ready++;
    if (ready < 2) continue;                    // страницы посчитаны и кнопка держится
    const job = await send({ t: "report" });
    if (!job || !job.name || job.stage !== "popup" || job.publicAt === null || job.publicAt === undefined) continue;
    let check = false;
    if (loadedAt < job.publicAt) {              // это еще прежний вид, со скрытыми данными
      waited++;
      if (waited > 10 && !asked) { asked = true; await send({ t: "name" }); }
      if (waited < 26) continue;
      check = true;                             // так и не обновился: напечатать, но отметить «проверьте»
    }
    const ok = await send({ t: "print", check });
    if (!ok || !ok.go) return;
    document.title = job.name;
    await sleep(100);
    printButton().click();
    // просмотрщик открывает свое окно «PDF / страницы» с еще одной кнопкой «인쇄»
    for (let k = 0; k < 40; k++) {
      await sleep(250);
      const b = [...document.querySelectorAll('.report_popup_view button.report_view_button[title="인쇄"]')].find((x) => x.offsetParent !== null);
      if (b) { b.click(); return; }
    }
    return;
  }
})();
