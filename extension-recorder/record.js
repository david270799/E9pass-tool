// Записывает шаги человека на странице: на что нажал, какое поле заполнил, какие кнопки появились.
// Личное не записывается: значения полей — никогда; текст — только у кнопок, подписей и заголовков таблиц,
// остальной заменяется на «XXX / 999» той же длины.
(() => {
  if (window.__e9payRecorder) return;
  window.__e9payRecorder = true;

  let on = false;
  const seen = new Set();
  chrome.storage.local.get("recording").then((s) => { on = !!s.recording; if (on) appeared(1500); }).catch(() => {});
  chrome.storage.onChanged.addListener((c) => {
    if (c.recording) { on = !!c.recording.newValue; seen.clear(); if (on) appeared(300); }
  });
  const send = (step) => { try { chrome.runtime.sendMessage({ t: "step", step }).catch(() => {}); } catch (_e) { /* расширение обновлено */ } };

  const NAMED = "button,label,th,legend,[role=button],[role=tab],[role=menuitem],input[type=button],input[type=submit]";
  const CONTROLS = "button,a,input,select,textarea,iframe,[role=button],[role=tab],[onclick]";
  const digits = (s) => s.replace(/\d{3,}/g, (d) => (/^20\d\d$/.test(d) ? d : "9".repeat(d.length)));
  const hide = (s) => s.replace(/\d/g, (d, i) => (/^20[0-4]\d$/.test(s.trim()) ? d : "9")).replace(/[가-힣]/g, "가").replace(/[^\d가\W_]|[а-яё]/gi, "X");
  // подпись кнопки; внутри ячейки таблицы ссылкой бывает ФИО — такие не раскрываем
  const isNamed = (el) => !!(el && el.closest && el.closest(NAMED));
  const text = (s, open) => { s = (s || "").replace(/\s+/g, " ").trim().slice(0, 80); return open ? digits(s) : hide(s); };

  const KEEP = ["id", "class", "name", "type", "role", "for", "src", "href", "target", "disabled", "readonly", "checked", "onclick"];
  const LABEL = ["title", "placeholder", "alt", "aria-label"];
  function attrs(el) {
    let out = "";
    for (const a of KEEP) {
      if (!el.hasAttribute(a)) continue;
      let v = el.getAttribute(a);
      if (a === "src" || a === "href") v = /^javascript:/i.test(v) ? "javascript:…" : v.split(/[?#]/)[0].slice(0, 120);
      if (a === "onclick") v = v.replace(/(['"]).*?\1/g, "'…'");
      out += ` ${a}="${v.replace(/\d{6,}/g, (d) => "9".repeat(d.length)).slice(0, 160)}"`;
    }
    for (const a of LABEL) if (el.hasAttribute(a)) out += ` ${a}="${text(el.getAttribute(a), isNamed(el))}"`;
    return out;
  }
  function html(el, depth) {
    const tag = el.tagName.toLowerCase();
    if (["script", "style", "svg", "noscript"].includes(tag)) return "";
    let inner = "";
    for (const c of el.childNodes) {
      if (inner.length > 1500) { inner += "…"; break; }
      if (c.nodeType === 3 && c.textContent.trim()) inner += tag === "textarea" ? "" : text(c.textContent, isNamed(el));
      else if (c.nodeType === 1) inner += depth > 0 ? html(c, depth - 1) : "…";
    }
    return `<${tag}${attrs(el)}>${inner}</${tag}>`;
  }

  // Путь к элементу: от ближайшего id вниз
  function path(el) {
    const parts = [];
    for (let e = el; e && e.nodeType === 1 && parts.length < 8; e = e.parentElement) {
      if (e.id) { parts.unshift("#" + e.id.replace(/\d{6,}/g, (d) => "9".repeat(d.length))); break; }
      const same = e.parentElement ? [...e.parentElement.children].filter((x) => x.tagName === e.tagName) : [e];
      parts.unshift(e.tagName.toLowerCase() + (same.length > 1 ? `:nth-of-type(${same.indexOf(e) + 1})` : ""));
    }
    return parts.join(" > ");
  }
  const caption = (el) => text(el.innerText || (/^(button|submit)$/.test(el.type) ? el.value : "") || el.title, isNamed(el));

  function appeared(ms) {                       // какие кнопки и поля появились на странице
    setTimeout(() => {
      if (!on || !document.body) return;
      const list = [];
      for (const el of document.querySelectorAll(CONTROLS)) {
        if (list.length >= 80) break;
        if (!el.getClientRects().length) continue;
        const p = path(el);
        if (seen.has(p)) continue;
        seen.add(p);
        list.push(`${p} <${el.tagName.toLowerCase()}${el.type ? " " + el.type : ""}> ${caption(el)}`.trim());
      }
      if (list.length) send({ do: "появились кнопки и поля", title: text(document.title, false), list });
    }, ms);
  }

  document.addEventListener("click", (e) => {
    if (!on || !e.isTrusted) return;            // только человек, не скрипты сайта
    const hit = e.composedPath()[0];
    if (!hit || hit.nodeType !== 1) return;
    const el = hit.closest(CONTROLS + ",label,td,li") || hit;
    let around = el;
    for (let i = 0; i < 2 && around.parentElement && around.parentElement !== document.body; i++) around = around.parentElement;
    send({ do: "нажатие", on: caption(el), path: path(el), html: html(el, 2).slice(0, 1500), around: html(around, 4).slice(0, 3000) });
    appeared(1500);
  }, true);

  document.addEventListener("change", (e) => {
    const el = e.target;
    if (!on || !el || !el.tagName) return;
    const step = { do: "поле изменено", path: path(el), html: html(el, 0).slice(0, 600) };
    if (/^(checkbox|radio)$/.test(el.type)) step.checked = el.checked;
    else if (el.tagName === "SELECT") step.option = el.selectedIndex + 1;
    else step.shape = el.type === "password" ? "пароль (не записан)" : hide(String(el.value || "")).slice(0, 40);
    send(step);
  }, true);

  document.addEventListener("keydown", (e) => {
    if (on && e.isTrusted && /^(Enter|Tab|Escape|F\d+)$/.test(e.key) && e.target.tagName) send({ do: "клавиша " + e.key, path: path(e.target) });
  }, true);
  window.addEventListener("beforeprint", () => { if (on) send({ do: "печать" }); });
})();
