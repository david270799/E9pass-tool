// Записывает шаги человека на странице: на что нажал, какое поле заполнил, какие кнопки появились.
// Личное не записывается: значения полей — никогда; текст — только у кнопок, подписей и заголовков таблиц,
// остальной заменяется на «XXX / 999» той же длины.
(() => {
  if (window.__actionRecorder) return;
  window.__actionRecorder = true;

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

  // ---- скриншоты: снимок делает background.js, здесь — где на экране личные данные
  const CONTROL_TEXT = NAMED + ",option";
  function roots(root, out = [root]) {          // документ и все shadow root
    for (const el of root.querySelectorAll("*")) {
      const sh = chrome.dom && chrome.dom.openOrClosedShadowRoot ? chrome.dom.openOrClosedShadowRoot(el) : el.shadowRoot;
      if (sh) { out.push(sh); roots(sh, out); }
    }
    return out;
  }
  const hasData = (s) => digits(s) !== s;       // длинные номера закрываем и на кнопках
  function privateRects() {
    const out = [];
    const put = (b) => { if (b.width > 1 && b.height > 1 && b.bottom > 0 && b.right > 0 && b.top < innerHeight && b.left < innerWidth) out.push([b.left, b.top, b.right, b.bottom]); };
    for (const root of roots(document)) {
      const walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
      const range = document.createRange();
      while (walk.nextNode()) {
        const n = walk.currentNode, t = n.textContent.trim(), p = n.parentElement;
        if (!t || (p && /^(SCRIPT|STYLE|NOSCRIPT)$/.test(p.tagName)) || (p && p.closest(CONTROL_TEXT) && !hasData(t))) continue;
        range.selectNodeContents(n);
        for (const b of range.getClientRects()) put(b);
      }
      for (const el of root.querySelectorAll("input,textarea,select")) {
        if (!/^(checkbox|radio|button|submit|image|range|color)$/.test(el.type) && el.value) put(el.getBoundingClientRect());
      }
      for (const el of root.querySelectorAll("img,canvas,video,embed,object,svg image")) {
        const b = el.getBoundingClientRect();
        if (b.width > 48 && b.height > 48) put(b);   // фото и сканы; мелкие значки остаются
      }
      for (const el of root.querySelectorAll("*")) {  // фото, вставленное фоном
        const b = el.getBoundingClientRect();
        if (b.width > 48 && b.height > 48 && el !== document.body && /url\(/.test(getComputedStyle(el).backgroundImage)) put(b);
      }
    }
    return out;
  }
  // Где этот фрейм на экране: спрашиваем у родителя (сайты разные, напрямую не узнать)
  const asked = new Map();                      // iframe, ответивший нам сейчас
  addEventListener("message", (e) => {
    const d = e.data;
    if (!d || d.recorder !== "where" || !e.source) return;
    for (const f of roots(document).flatMap((x) => [...x.querySelectorAll("iframe,frame")])) {
      if (f.contentWindow !== e.source) continue;
      asked.set(f, Date.now());
      const b = f.getBoundingClientRect(), k = f.offsetWidth ? b.width / f.offsetWidth : 1;
      place().then((p) => { if (p) e.source.postMessage({ recorder: "here", id: d.id, x: p.x + (b.left + f.clientLeft * k) * p.k, y: p.y + (b.top + f.clientTop * k) * p.k, k: k * p.k }, "*"); });
    }
  });
  function place() {
    if (window.top === window) return Promise.resolve({ x: 0, y: 0, k: 1 });
    return new Promise((done) => {
      const id = Math.random();
      const got = (e) => { if (e.source === parent && e.data && e.data.recorder === "here" && e.data.id === id) { removeEventListener("message", got); done(e.data); } };
      addEventListener("message", got);
      parent.postMessage({ recorder: "where", id }, "*");
      setTimeout(() => { removeEventListener("message", got); done(null); }, 400);
    });
  }
  // Вызывает background.js во всех фреймах сразу
  window.__recorderAreas = async () => {
    const now = Date.now(), rects = privateRects(), p = await place();
    await new Promise((r) => setTimeout(r, 60));
    for (const f of roots(document).flatMap((x) => [...x.querySelectorAll("iframe,frame")])) {
      const b = f.getBoundingClientRect();      // фрейм не ответил — закрываем его целиком
      if (b.width > 1 && b.height > 1 && !(asked.get(f) >= now - 50)) rects.push([b.left, b.top, b.right, b.bottom]);
    }
    if (!p || (window.top === window && window.visualViewport && Math.abs(visualViewport.scale - 1) > 0.01)) return null;  // страница увеличена жестом — координаты не совпадут
    const cut = (v, max) => Math.max(0, Math.min(v, max));
    return { x: p.x, y: p.y, k: p.k, width: innerWidth, height: innerHeight,
      rects: rects.map((q) => [p.x + cut(q[0], innerWidth) * p.k, p.y + cut(q[1], innerHeight) * p.k, p.x + cut(q[2], innerWidth) * p.k, p.y + cut(q[3], innerHeight) * p.k]) };
  };
  let shot = null, lastHit = null, lastTime = 0;
  function takeShot(x, y) {
    shot = `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
    try { chrome.runtime.sendMessage({ t: "shot", id: shot, x, y }).catch(() => {}); } catch (_e) { /* расширение обновлено */ }
  }
  // при нажатии, до того как страница изменится
  document.addEventListener("pointerdown", (e) => { if (on && e.isTrusted) takeShot(e.clientX, e.clientY); }, true);

  document.addEventListener("click", (e) => {
    if (!on || !e.isTrusted) return;            // только человек, не скрипты сайта
    const hit = e.composedPath()[0];
    if (!hit || hit.nodeType !== 1) return;
    const el = hit.closest(CONTROLS + ",label,td,li") || hit;
    const echo = hit.labels && [...hit.labels].some((l) => l.contains(lastHit)) && e.timeStamp - lastTime < 50;
    lastHit = hit; lastTime = e.timeStamp;
    if (echo) return;                           // нажатие на подпись сайт повторяет на самом поле
    if (shot === null) { const b = el.getBoundingClientRect(); takeShot(b.left + b.width / 2, b.top + b.height / 2); }  // нажато клавишей
    const picture = shot;
    shot = null;
    let around = el;
    for (let i = 0; i < 2 && around.parentElement && around.parentElement !== document.body; i++) around = around.parentElement;
    send({ do: "нажатие", shot: picture, on: caption(el), path: path(el), html: html(el, 2).slice(0, 1500), around: html(around, 4).slice(0, 3000) });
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
