// Страница «지급명세서(원천징수 내역)등 조회»: панель E9pay и выгрузка всех 근로소득지급명세서 по очереди.
(() => {
  if (window.top !== window) return;
  const send = (m) => chrome.runtime.sendMessage({ app: "hometax", ...m }).catch(() => null);
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const KIND = "근로소득지급명세서";
  let running = false, stop = false, panel = null, signature = "";

  // Строки таблицы: год, фирма, кнопка «보기» и имя файла — 25, второй за год 25-1
  function rows() {
    const seen = {}, out = [];
    for (const y of document.querySelectorAll('[id*="_grdList_"][id$="_tbx_txnrmYm"]')) {
      if (y.offsetParent === null) continue;
      const cell = (s) => document.getElementById(y.id.replace(/_tbx_txnrmYm$/, s));
      const text = (el) => (el ? el.textContent.trim() : "");
      const year = (text(y).match(/20\d\d/) || [])[0];
      const btn = cell("_tbx_pymnSpcfRpt") && cell("_tbx_pymnSpcfRpt").querySelector("button");
      if (!year || !btn || text(cell("_tbx_mateKndNm")) !== KIND) continue;
      const n = seen[year] = (seen[year] || 0) + 1;
      out.push({ id: y.id, name: year.slice(2) + (n > 1 ? `-${n - 1}` : ""), firm: text(cell("_tbx_sbmtNm")), btn });
    }
    return out;
  }

  const css = `
    .box{position:fixed;left:20px;bottom:20px;z-index:2147483000;width:300px;background:#181818;color:#fff;
      border:1px solid #3a3a3a;border-radius:12px;padding:14px;font:13px/1.45 "Segoe UI","Malgun Gothic",sans-serif;
      box-shadow:0 8px 28px rgba(0,0,0,.45)}
    b{font-size:14px} .list{max-height:260px;overflow:auto;margin:10px 0}
    label{display:flex;gap:8px;align-items:center;padding:4px 0} input{accent-color:#F5C518;width:16px;height:16px;flex:none}
    .n{font-weight:700;width:38px;flex:none} .f{flex:1;color:#b8b8b8;overflow-wrap:anywhere}
    .s{flex:none;color:#8c8c8c} .s.ok{color:#3DDC84} .s.bad{color:#E5484D} .s.warn{color:#F5C518}
    button{width:100%;border:0;border-radius:9px;padding:10px;background:#F5C518;color:#121212;font-weight:700;cursor:pointer}
    button.stop{background:transparent;color:#fff;border:1px solid #fff} .msg{margin-top:9px;color:#b8b8b8;white-space:pre-line}`;

  function draw(list) {
    if (!panel) {
      const host = document.createElement("div");
      host.id = "e9pay-hometax";
      const root = host.attachShadow({ mode: "open" });
      root.innerHTML = `<style>${css}</style><div class="box"><b>E9pay: скачать в PDF</b><div class="list"></div>
        <button></button><div class="msg"></div></div>`;
      document.documentElement.appendChild(host);
      panel = { host, list: root.querySelector(".list"), btn: root.querySelector("button"), msg: root.querySelector(".msg") };
      panel.btn.addEventListener("click", () => {
        if (running) { stop = true; say("Останавливаю после текущего документа…"); } else run();
      });
    }
    panel.list.textContent = "";
    for (const r of list) {
      const line = document.createElement("label");
      const box = Object.assign(document.createElement("input"), { type: "checkbox", checked: true });
      box.dataset.name = r.name;
      const span = (cls, t) => Object.assign(document.createElement("span"), { className: cls, textContent: t });
      line.append(box, span("n", r.name), span("f", r.firm), span("s", ""));
      line.dataset.name = r.name;
      panel.list.append(line);
    }
    say("");
    button();
  }
  const say = (t) => { panel.msg.textContent = t; };
  const boxes = () => [...panel.list.querySelectorAll("input")];
  function button() {
    panel.btn.className = running ? "stop" : "";
    panel.btn.textContent = running ? "Остановить" : "Скачать отмеченные";
    boxes().forEach((b) => { b.disabled = running; });
  }
  function mark(name, text, cls = "") {
    const s = panel.list.querySelector(`label[data-name="${name}"] .s`);
    if (s) { s.textContent = text; s.className = "s " + cls; }
  }

  // Один документ: «보기» → окно само печатает → ждем файл в папке → окно закрывается
  async function one(row) {
    await send({ t: "start", name: row.name });
    row.btn.click();
    const limit = { open: 45, popup: 100, printed: 120 };
    let stage = "open", since = Date.now(), res = null;
    while (true) {
      await sleep(600);
      const st = await send({ t: "poll" });
      if (!st) { res = { error: "расширение обновилось — перезагрузите страницу" }; break; }
      if (st.stage === "saved") { res = { ok: true, check: st.check }; break; }
      if (st.stage && st.stage !== stage) { stage = st.stage; since = Date.now(); }
      mark(row.name, stage === "printed" ? "сохраняю…" : "открываю…");
      if (Date.now() - since > limit[stage] * 1000) {
        res = { error: { open: "окно не открылось", popup: "документ не загрузился", printed: "файл не сохранился" }[stage] };
        break;
      }
    }
    await send({ t: "end" });
    await sleep(700);
    return res;
  }

  async function run() {
    const chosen = new Set(boxes().filter((b) => b.checked).map((b) => b.dataset.name));
    if (!chosen.size) return say("Отметьте хотя бы один документ.");
    const f = await send({ t: "folder" });
    if (!f || f.offline) return say("Программа E9pay не запущена — откройте ее и нажмите еще раз.");
    if (!f.folder) return say("В E9pay не выбрана общая папка документов: Ещё → Типы документов.");
    const done = new Set([...panel.list.querySelectorAll(".s.ok, .s.warn")].map((s) => s.parentElement.dataset.name + ".pdf"));
    const old = f.leftovers.filter((n) => !done.has(n));
    if (old.length) {
      return say(`В общей папке уже лежат: ${old.join(", ")}.\nСначала заберите их к клиенту («Забрать») или уберите — иначе документы двух людей смешаются.`);
    }
    running = true; stop = false; button(); say("");
    let ok = 0; const bad = [], check = [];
    for (const name of chosen) {
      if (stop) break;
      const row = rows().find((r) => r.name === name);   // таблица могла перерисоваться
      if (f.leftovers.includes(name + ".pdf")) { ok++; continue; }  // уже сохранен в этот раз
      const res = row ? await one(row) : { error: "строка пропала" };
      if (res.ok) {
        ok++;
        if (res.check) check.push(name);
        mark(name, res.check ? "проверьте" : "готово", res.check ? "warn" : "ok");
      } else { bad.push(name); mark(name, res.error, "bad"); }
    }
    running = false; button();
    // не вышло — оставить отмеченными только их, чтобы повторить одним нажатием
    boxes().forEach((b) => { if (bad.length) b.checked = bad.includes(b.dataset.name); });
    say((stop ? "Остановлено. " : "") + `Сохранено: ${ok} из ${chosen.size}.`
      + (bad.length ? `\nНе вышло: ${bad.join(", ")} — нажмите еще раз.` : "\nТеперь в E9pay откройте клиента и нажмите «Забрать».")
      + (check.length ? `\nОткройте и проверьте, видно ли фирму: ${check.join(", ")}.` : ""));
  }

  setInterval(() => {
    if (running) return;
    const list = rows();
    const sig = list.map((r) => r.id + r.name + r.firm).join("|");
    if (sig !== signature) { signature = sig; if (list.length) draw(list); }
    if (panel) panel.host.style.display = list.length ? "" : "none";
  }, 1000);
})();
