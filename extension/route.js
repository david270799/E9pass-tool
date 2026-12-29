// Полоска маршрута вверху страницы: на каком этапе клиент и что требуется от человека.
// Другие скрипты расширения на этой же странице пользуются ею через window.__e9payRoute.
(() => {
  if (window.top !== window || window.__e9payRoute || location.pathname.endsWith("/popup.html")) return;
  const send = (m) => chrome.runtime.sendMessage({ app: "route", ...m }).catch(() => null);
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  // Пауза между действиями, 0,5–3 с: не торопить сайт и дать странице спокойно отработать прошлое нажатие
  const pace = () => sleep(500 + Math.random() * 2500);
  const STEPS = [["apply", "Заявка"], ["ra", "RA"], ["issue", "Выпуск"], ["hometax", "Хомтакс"], ["nhis", "Страховка"]];
  let route = null, me = null, asked = null, panel = null, drawn = "", hidden = false;

  const R = window.__e9payRoute = {
    get route() { return route; },
    on: (step) => !!route && route.step === step,
    pace,
    ready: null,                                // первое состояние получено
    // «Требуется ваше действие». buttons: ["Надпись", …] — вернется номер нажатой; без кнопок просто показать
    async need(text, buttons) {
      if (!route) return null;
      await send({ t: "need", text });
      const mine = asked = { text, buttons: buttons || [] };
      const answer = buttons ? new Promise((done) => { mine.done = (i) => { asked = null; done(i); }; }) : null;
      hidden = false;                           // свернутая полоска раскрывается, когда нужен человек
      drawn = "";
      await refresh();
      return answer;
    },
    async work() { if (!route) return; asked = null; await send({ t: "work" }); await refresh(); },
    async gate() { while (route && route.paused) await sleep(500); },   // здесь можно остановиться на паузу
    flag: (name) => { if (route) route.flags[name] = true; return send({ t: "flag", name }); },
    async next(stay, skip) { asked = null; await R.gate(); await send({ t: "goto", stay, skip }); await refresh(); },
    // Регистрация сертификата: вписать номер ID-карты клиента маршрута в два пустых поля. true — вписан
    async idCard(first, second) {
      if (!route || first.value || second.value) return false;
      const d = await send({ t: "idcard" });
      if (!d || !d.a) {
        if (d && d.missing) R.need("Сайт просит номер ID-карты, а в E9pay он не заполнен. Впишите его сами.");
        return false;
      }
      for (const [el, value] of [[first, d.a], [second, d.b]]) {
        await pace();
        el.focus();
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(el, value);
        for (const t of ["input", "keyup", "change"]) el.dispatchEvent(new Event(t, { bubbles: true }));
        el.blur();
      }
      await sleep(300);
      return first.value.replace(/\D/g, "") === d.a && second.value.length >= 7;
    },
    hide(on) { if (panel) panel.host.style.display = on ? "none" : ""; },  // на время скриншота
  };

  async function refresh(fresh) {
    const r = await send({ t: "state", fresh });
    if (r && "route" in r) { route = r.route; me = r.me; draw(); }
  }
  const make = (tag, cls, text) => Object.assign(document.createElement(tag), { className: cls || "", textContent: text || "" });
  const button = (text, fn, cls = "") => { const b = make("button", cls, text); b.onclick = fn; return b; };

  function draw() {
    const sig = JSON.stringify([route, asked && asked.text, me, hidden]);
    if (sig === drawn) return;
    drawn = sig;
    if (!route) { if (panel) { panel.host.remove(); panel = null; } return; }
    if (!panel) {
      const host = make("div");
      host.id = "e9pay-route";
      const root = host.attachShadow({ mode: "open" });
      // печать в PDF: панель не должна попасть в документ клиента
      root.append(make("style", "", `
        @media print{:host{display:none!important}}
        .bar{position:fixed;left:50%;top:10px;transform:translateX(-50%);z-index:2147483000;width:600px;max-width:94vw;box-sizing:border-box;background:#181818;color:#fff;
          border:1px solid #3a3a3a;border-radius:12px;padding:10px 14px;font:13px/1.45 "Segoe UI","Malgun Gothic",sans-serif;box-shadow:0 8px 28px rgba(0,0,0,.45);text-align:left}
        .bar.need{border:2px solid #F5C518} .bar.done{border:2px solid #3DDC84}
        .top{display:flex;align-items:center;gap:10px} .name{font-weight:700;flex:1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
        .steps{display:flex;gap:5px;margin-top:8px} button{font:inherit;cursor:pointer;border-radius:8px}
        .st{flex:1;border:0;padding:5px 4px;background:#2a2a2a;color:#9a9a9a} .st:hover{color:#fff} .st.was{color:#3DDC84} .st.now{background:#F5C518;color:#121212;font-weight:700}
        .small{background:transparent;color:#cfcfcf;border:1px solid #555;padding:4px 10px} .small:hover{border-color:#F5C518;color:#F5C518}
        .ask{margin-top:9px;font-size:14px;white-space:pre-line} .ask b{display:block;color:#F5C518} .done .ask b{color:#3DDC84;font-size:17px} .done .ask.warn b{color:#F5C518} button:disabled{opacity:.55;cursor:default}
        .pill{position:fixed;right:20px;top:10px;z-index:2147483000;padding:8px 14px;background:#181818;color:#F5C518;border:1px solid #F5C518;
          border-radius:20px;font:700 13px "Segoe UI","Malgun Gothic",sans-serif;box-shadow:0 4px 14px rgba(0,0,0,.35)} [hidden]{display:none!important}
        .name{cursor:move;user-select:none} .btns{display:flex;gap:8px;margin-top:8px;flex-wrap:wrap} .go{border:0;background:#F5C518;color:#121212;font-weight:700;padding:8px 14px}`));
      const bar = make("div", "bar"), pill = button("E9pay", () => { hidden = false; draw(); }, "pill");
      pill.title = "Показать этапы";
      bar.addEventListener("pointerdown", (e) => {   // перетащить за имя клиента
        if (!e.target.classList.contains("name")) return;
        const b = bar.getBoundingClientRect(), dx = e.clientX - b.left, dy = e.clientY - b.top;
        bar.setPointerCapture(e.pointerId);
        const move = (m) => {
          bar.style.transform = "none";
          bar.style.left = Math.max(0, Math.min(innerWidth - 120, m.clientX - dx)) + "px";
          bar.style.top = Math.max(0, Math.min(innerHeight - 40, m.clientY - dy)) + "px";
        };
        bar.addEventListener("pointermove", move);
        bar.addEventListener("pointerup", () => bar.removeEventListener("pointermove", move), { once: true });
      });
      root.append(bar, pill);
      document.documentElement.appendChild(host);
      panel = { host, bar, pill };
    }
    const done = route.step === "done", at = STEPS.findIndex((s) => s[0] === route.step);
    const top = make("div", "top");
    top.append(make("span", "name", `E9pay · ${route.name}`));
    if (!done) top.append(button(route.paused ? "▶ Продолжить" : "❚❚ Пауза", () => send({ t: "pause", on: !route.paused }).then(() => refresh()), "small"),
      button("Пропустить этап", () => send({ t: "goto", skip: true }).then(() => refresh()), "small"));
    if (!done) top.append(button("Закончить", () => send({ t: "finish" }).then(() => refresh()), "small"));
    const min = button("–", () => { hidden = true; draw(); }, "small");
    min.title = "Скрыть полоску";
    top.append(min);
    const skipped = (key) => (route.skipped || []).includes(key);
    const steps = make("div", "steps");
    STEPS.forEach(([key, title], i) => steps.append(button((skipped(key) ? "— " : done || i < at ? "✓ " : "") + title,
      () => send({ t: "goto", step: key, skip: true }).then(() => refresh()), "st" + (key === route.step ? " now" : skipped(key) ? "" : done || i < at ? " was" : ""))));
    const kids = [top, steps];
    if (done) {
      const a = make("div", "ask");
      const left = STEPS.filter((s) => skipped(s[0])).map((s) => s[1]), res = route.result;
      const b = make("div", "btns");
      const go = (text, next, cls) => button(text, (e) => {
        b.querySelectorAll("button").forEach((x) => { x.disabled = true; });
        e.target.textContent = "Минуту…";
        send({ t: "logout", next }).then(() => { drawn = ""; refresh(); });
      }, cls);
      if (route.fail || (res && res.problems.length)) {
        a.className = "ask warn";
        a.append(make("b", "", "⚠ Проверьте"), route.fail || `Документов забрано: ${res.taken}.\n• ${res.problems.join("\n• ")}`);
      } else {
        a.append(make("b", "", route.flags.partial ? "Скачалось не все" : left.length ? "✓ Готово, кроме пропущенного" : "✓ Все готово"),
          left.length ? `Пропущено: ${left.join(", ")}.\n` : "",
          route.auto ? `Нажмите «Понятно»: документы сами уйдут в карточку клиента, а я выйду из Хомтакса и nhis.or.kr. Вход сотрудника в RA останется.${
            route.flags.partial ? "\nСтатус останется «В процессе»." : ""}`
            : "Документы в общей папке. В E9pay откройте клиента и нажмите «Забрать». По кнопке «Понятно» выйду из Хомтакса и nhis.or.kr.");
      }
      if (route.next) b.append(go(`Понятно, дальше: ${route.next.name || "следующий клиент"}`, true, "go"), go("Понятно, остановиться", false, "small"));
      else b.append(go("Понятно", false, "go"));
      if (route.next) a.append(`\nНеготовых клиентов осталось: ${route.next.left}.`);
      else if (route.auto) a.append("\nНеготовых клиентов в этом месяце больше нет.");
      kids.push(a, b);
    } else if (route.paused) {
      const a = make("div", "ask");
      a.append(make("b", "", "Пауза"), "Исправьте что нужно, время не ограничено. Потом нажмите «Продолжить».");
      kids.push(a);
    } else if (route.need) {
      const a = make("div", "ask"), b = make("div", "btns");
      a.append(make("b", "", "⚠ Требуется ваше действие"), route.need);
      if (route.tab !== me) b.append(button("Показать эту вкладку", () => send({ t: "show" }), "go"));
      else if (asked && asked.done) asked.buttons.forEach((t, i) => b.append(button(t, () => { const d = asked && asked.done; if (d) { R.work(); d(i); } }, i ? "small" : "go")));
      kids.push(a, b);
    }
    panel.bar.className = "bar" + (done ? " done" : route.need || route.paused ? " need" : "");
    panel.bar.replaceChildren(...kids);
    panel.bar.hidden = hidden;
    panel.pill.hidden = !hidden;
    panel.pill.textContent = done ? "E9pay ✓" : route.need ? "E9pay ⚠" : route.paused ? "E9pay ❚❚" : "E9pay";
  }

  R.ready = refresh(true);
  setInterval(() => refresh(), 1500);
})();
