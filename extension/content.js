// E9pay: заполнение формы заявки KICA (signra) данными клиента.
// Поля ищутся по подписям рядом с ними (이름, 주민등록번호, …), а не по внутренним id страницы,
// поэтому заполнение работает и на шаге 1, и на шаге 2 (после «확인»).
(() => {
  if (window.__e9payFill) return;

  const norm = (s) => (s || "").replace(/[\s✓✔*:·()\-]/g, "").toLowerCase();
  const LABELS = {
    name: ["이름", "성명"],
    rrn: ["주민등록번호", "외국인등록번호"],
    temp: ["발급용임시번호", "임시번호"],
    mobile: ["휴대폰번호", "휴대전화", "휴대폰"],
    tel: ["전화번호"],
    country: ["출신국가", "국적"],
    address: ["주소"],
    email: ["email", "이메일"],
  };
  const ALL_LABELS = Object.values(LABELS).flat().concat(["전화번호"]);
  const isLabelText = (t) => ALL_LABELS.some((l) => t.startsWith(norm(l)));

  function usable(el) {
    if (!el || el.disabled) return false;
    if (el.tagName === "SELECT" || el.tagName === "TEXTAREA") return true;
    const t = (el.type || "text").toLowerCase();
    return !["hidden", "button", "submit", "checkbox", "radio", "image", "reset", "file"].includes(t);
  }

  function labelCells(names) {
    const wanted = names.map(norm);
    const out = [];
    for (const el of document.querySelectorAll("th, td, dt, label")) {
      const t = norm(el.textContent);
      if (!t || t.length > 24) continue;
      if (wanted.some((w) => t === w || (t.startsWith(w) && t.length <= w.length + 3))) out.push(el);
    }
    return out;
  }

  // Поля, относящиеся к подписи: ячейки справа до следующей подписи (+ строки ниже при rowspan).
  function fieldsFor(names) {
    for (const cell of labelCells(names)) {
      if (cell.tagName === "LABEL" && cell.htmlFor) {
        const el = document.getElementById(cell.htmlFor);
        if (usable(el)) return [el];
      }
      const fields = [];
      let sib = cell.nextElementSibling;
      while (sib) {
        if (sib.tagName === "TH" || (sib.tagName === "TD" && isLabelText(norm(sib.textContent)) &&
            !sib.querySelector("input,select,textarea"))) break;
        fields.push(...sib.querySelectorAll("input, select, textarea"));
        sib = sib.nextElementSibling;
      }
      const span = cell.rowSpan || 1;
      let row = cell.closest("tr");
      for (let i = 1; i < span && row; i++) {
        row = row.nextElementSibling;
        if (row) fields.push(...row.querySelectorAll("input, select, textarea"));
      }
      const good = fields.filter(usable);
      if (good.length) return good;
    }
    return [];
  }

  function setValue(el, value, onlyIfEmpty) {
    if (!el || value === undefined || value === null || value === "") return false;
    if (onlyIfEmpty && el.tagName !== "SELECT" && el.value) return false;
    if (el.tagName === "SELECT") {
      const opt = [...el.options].find((o) => o.value === value || o.text.trim() === value);
      if (!opt) return false;
      if (el.value === opt.value) return true;   // уже выбрано: лишнее событие сбросит соседние поля
      el.value = opt.value;
    } else {
      const proto = el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
      Object.getOwnPropertyDescriptor(proto, "value").set.call(el, value);
    }
    for (const type of ["input", "change", "keyup", "blur"]) el.dispatchEvent(new Event(type, { bubbles: true }));
    el.style.outline = "2px solid #F5C518";
    el.style.backgroundColor = "#FFF8D6";
    return true;
  }

  const texts = (fields) => fields.filter((f) => f.tagName !== "SELECT");
  const selects = (fields) => fields.filter((f) => f.tagName === "SELECT");

  function fill(d, onlyIfEmpty) {
    const done = [], missing = [];
    const mark = (label, ok) => (ok ? done : missing).push(label);
    let f;

    f = texts(fieldsFor(LABELS.name));
    if (f.length) mark("이름", setValue(f[0], d.name, onlyIfEmpty));

    f = texts(fieldsFor(LABELS.rrn));
    if (f.length >= 2) {
      mark("주민등록번호", setValue(f[0], d.rrn1, onlyIfEmpty) | setValue(f[1], d.rrn2, onlyIfEmpty));
    } else if (f.length === 1) {
      mark("주민등록번호", setValue(f[0], d.rrn1 + d.rrn2, onlyIfEmpty));
    }

    f = texts(fieldsFor(LABELS.temp));
    if (f.length) mark("발급용 임시번호", setValue(f[0], d.temp_number, onlyIfEmpty));

    f = fieldsFor(LABELS.mobile);
    if (f.length) {
      const [s] = selects(f), t = texts(f);
      let ok = false;
      if (d.phone && d.phone[1]) {
        if (s) ok = setValue(s, d.phone[0], false) || ok;
        if (t.length >= 2) ok = setValue(t[0], d.phone[1], onlyIfEmpty) | setValue(t[1], d.phone[2], onlyIfEmpty) || ok;
        else if (t.length === 1) ok = setValue(t[0], d.phone.join("-"), onlyIfEmpty) || ok;
      }
      mark("휴대폰 번호", ok);
    }

    // «전화번호» — тот же номер: сайт требует и его. Кода 010 в списке может не быть — тогда остается первый
    f = fieldsFor(LABELS.tel);
    if (f.length && d.phone && d.phone[1]) {
      const [s] = selects(f), t = texts(f);
      if (s) setValue(s, d.phone[0], false);
      if (t.length >= 2) { setValue(t[0], d.phone[1], onlyIfEmpty); setValue(t[1], d.phone[2], onlyIfEmpty); }
    }

    // Страна и адрес на сайте выбираются только в окнах поиска — их заполняем отдельно (pickers).
    if (texts(fieldsFor(LABELS.country)).length) mark("출신 국가", !!(d.country_ko || d.country_en));
    if (texts(fieldsFor(LABELS.address)).length) mark("주소", !!d.address);

    f = fieldsFor(LABELS.email);
    if (f.length) {
      const t = texts(f), [s] = selects(f);
      let ok = false;
      if (d.email_local) {
        if (t.length >= 2) {
          if (s) setValue(s, "직접입력", false) || setValue(s, "direct", false);
          ok = setValue(t[0], d.email_local, onlyIfEmpty) | setValue(t[1], d.email_domain, onlyIfEmpty);
        } else if (t.length === 1) ok = setValue(t[0], `${d.email_local}@${d.email_domain}`, onlyIfEmpty);
      }
      mark("E-mail", !!ok);
    }
    return { done, missing };
  }

  // ---------------------------------------------------------------- окна поиска сайта
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  // Пауза между действиями, 0,5–3 с: не торопить сайт и дать странице спокойно отработать прошлое нажатие
  const pace = () => sleep(500 + Math.random() * 2500);
  // offsetParent у окон с position:fixed всегда null — смотрим на реальные размеры и стили
  const visible = (el) => {
    if (!el || !el.getClientRects().length) return false;
    const st = getComputedStyle(el);
    return st.display !== "none" && st.visibility !== "hidden";
  };

  async function waitFor(fn, timeout = 6000, step = 150) {
    const end = Date.now() + timeout;
    while (Date.now() < end) {
      const v = fn();
      if (v) return v;
      await sleep(step);
    }
    return null;
  }

  function clickEl(el) {
    if (document.documentElement.dataset.e9payClick) {   // нажимает сама страница: иначе «javascript:…» не срабатывает
      el.dispatchEvent(new CustomEvent("e9pay-click", { bubbles: true }));
      return;
    }
    for (const type of ["mousedown", "mouseup", "click"]) {
      el.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, view: window }));
    }
  }

  // кнопка «국가 찾기» / «우편번호 찾기» в строке поля
  function findButton(labelNames, text) {
    for (const cell of labelCells(labelNames)) {
      const rows = [cell.closest("tr")];
      for (let i = 1, r = rows[0]; i < (cell.rowSpan || 1) && r; i++) { r = r.nextElementSibling; rows.push(r); }
      for (const row of rows.filter(Boolean)) {
        const b = [...row.querySelectorAll("button, a, span, input[type=button]")]
          .find((e) => norm(e.textContent || e.value).includes(norm(text)));
        if (b) return b;
      }
    }
    return [...document.querySelectorAll("button, a, span, input[type=button]")]
      .find((e) => norm(e.textContent || e.value) === norm(text)) || null;
  }

  // Поиск в окне сайта: слово → «검색» → ссылки из таблицы результатов (без номеров страниц)
  async function searchInLayer(layer, inputSel, btnSel, keyword) {
    const input = layer.querySelector(inputSel);
    if (!input) return [];
    const links = () => [...layer.querySelectorAll('[id*="TabContent"] tbody a, .find-zip-result tbody a')]
      .filter((a) => visible(a) && /[가-힣]/.test(a.innerText) && !/^(처음|이전|다음|마지막|끝|첫|맨)/.test(a.innerText.trim()));
    const state = () => links().map((a) => a.innerText).join("|");
    const before = state();
    input.focus();
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, keyword);
    for (const type of ["input", "change"]) input.dispatchEvent(new Event(type, { bubbles: true }));
    const btn = layer.querySelector(btnSel);
    await pace();
    if (btn) clickEl(btn);
    if (!(await waitFor(() => state() !== before, 4000)) && !links().length) {
      for (const t of ["keydown", "keypress", "keyup"]) {
        input.dispatchEvent(new KeyboardEvent(t, { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true }));
      }
      await waitFor(() => state() !== before, 3000);
    }
    await sleep(300);                           // список дорисовывается
    return links();
  }

  const plain = (t) => (t || "").replace(/[\s.,'’-]/g, "").toLowerCase();

  async function pickCountry(d) {
    const field = document.getElementById("ordrrNation") || texts(fieldsFor(LABELS.country))[0];
    if (!field) return "";
    if (field.value) return "готово";
    if (!d.country_ko && !d.country_en) return "в E9pay не указано гражданство";
    const btn = document.getElementById("nationBtn") || findButton(LABELS.country, "국가 찾기");
    if (!btn) return "кнопка «국가 찾기» не найдена";
    clickEl(btn);
    const layer = await waitFor(() => { const l = document.getElementById("findNationLayer"); return visible(l) && l; });
    if (!layer) return "окно страны не открылось";
    const ko = plain(d.country_ko), en = plain(d.country_en);
    // «우즈베키스탄(Uzbekistan)»: целиком корейское название или целиком английское в скобках
    const parts = (a) => /^(.*?)\((.*)\)$/.exec(a.innerText.trim()) || [null, a.innerText.trim(), ""];
    const words = [d.country_ko, d.country_en, (d.country_ko || "").slice(0, 3), (d.country_en || "").slice(0, 4)];
    for (const word of [...new Set(words)].filter((w) => w && w.length > 1)) {
      const links = await searchInLayer(layer, "#nationKeyWord, input[type=text]", "#btnSearchNation", word);
      const hit = links.find((a) => ko && plain(parts(a)[1]) === ko) || links.find((a) => en && plain(parts(a)[2]) === en)
        || links.find((a) => en.length > 4 && plain(parts(a)[2]).startsWith(en));
      if (!hit) continue;
      await pace();
      clickEl(hit);
      if (await waitFor(() => field.value, 4000)) return "готово";
    }
    return "не нашлась — выберите в окне сами";
  }

  // Запросы для «우편번호 찾기», если программа их не прислала (старая версия E9pay):
  // «улица + номер дома», «동/리 + 번지», полный адрес; «101동 202호» — в детальный адрес.
  function addressSearch(address) {
    const [main, ...rest] = (address || "").split(",");
    let detail = rest.join(",").trim();
    const kws = [];
    const road = main.match(/([가-힣0-9]+(?:로|길))\s*(\d+(?:-\d+)?)/);
    if (road) kws.push(`${road[1]} ${road[2]}`);
    const lot = main.match(/(?:^|[^가-힣0-9])([가-힣][가-힣0-9]*(?:동|리|가))\s*(\d+(?:-\d+)?)(?!\s*호)/);
    if (lot) kws.push(`${lot[1]} ${lot[2]}`);
    if (main.trim()) kws.push(main.trim());
    if (!detail) {
      const m = main.match(/(\d+\s*동\s*\d+\s*호|\d+\s*호)\s*$/);
      if (m && (!road || m.index > road.index + road[0].length)) detail = m[1];
    }
    return { keywords: [...new Set(kws)], detail };
  }

  // Точное ли это место: совпали улица с номером дома (или 동/리 с участком) и все 시/군/구 клиента
  function sameAddress(text, address) {
    const t = text.replace(/\s+/g, " "), main = address.split(",")[0];
    const has = (name, num) => new RegExp(`${name}\\s*${num}(?![\\d-])`).test(t);
    const road = /([가-힣0-9]+(?:로|길))\s*(\d+(?:-\d+)?)/.exec(main);
    const lot = /(?:^|[^가-힣0-9])([가-힣][가-힣0-9]*(?:동|리|가))\s*(\d+(?:-\d+)?)(?!\s*호)/.exec(main);
    if (!(road && has(road[1], road[2])) && !(lot && has(lot[1], lot[2]))) return false;
    const areas = main.split(" ").filter((w) => /^[가-힣]{2,}(시|군|구)$/.test(w) && !/(특별|광역|자치)시$/.test(w));
    return areas.every((w) => t.includes(w));
  }

  async function pickAddress(d) {
    const fields = texts(fieldsFor(LABELS.address));
    const zip = document.getElementById("ordrrZip") || fields[0];
    if (!zip) return "";
    if (zip.value) return "готово";
    if (!d.address) return "в E9pay нет адреса";
    if (!(d.address_keywords || []).length) {
      const a = addressSearch(d.address);
      d.address_keywords = a.keywords;
      d.address_detail = d.address_detail || a.detail;
    }
    const btn = document.querySelector('a[name="zipPop"]') || findButton(LABELS.address, "우편번호 찾기");
    if (!btn) return "кнопка «우편번호 찾기» не найдена";
    clickEl(btn);
    const layer = await waitFor(() => { const l = document.getElementById("findZipLayer"); return visible(l) && l; });
    if (!layer) return "окно адреса не открылось";
    // поле сайта не принимает спецсимволы: «산성동 334-11» ищем и как «산성동 334», и просто «산성동»
    const words = d.address_keywords.flatMap((k) => [k, k.replace(/-\d+$/, ""), k.replace(/\s*\d+(-\d+)?$/, "")]);
    let shown = "";
    for (const word of [...new Set(words)].filter((w) => w.length > 1)) {
      const links = await searchInLayer(layer, "#addrKeyWord, input[type=text]", "#btnSearchAddr", word);
      if (!links.length) continue;
      shown = shown || word;
      const row = links.map((a) => a.closest("tr")).find((tr) => sameAddress(tr.innerText, d.address));
      if (!row) continue;
      const inRow = links.filter((a) => a.closest("tr") === row);
      await pace();
      clickEl(inRow.find((a) => /신주소|도로명/.test(a.innerText)) || inRow[0]);
      if (!(await waitFor(() => zip.value, 4000))) continue;
      const detail = texts(fieldsFor(LABELS.address)).pop();
      if (d.address_detail && detail && detail !== zip) setValue(detail, d.address_detail, true);
      return "готово";
    }
    // точного совпадения нет — не угадываем: оставляем окно с лучшим списком
    if (shown) await searchInLayer(layer, "#addrKeyWord, input[type=text]", "#btnSearchAddr", shown);
    return shown ? "точного совпадения нет — выберите строку в окне" : "сайт не нашел адрес — поищите в окне сами";
  }

  let picking = false;
  const picked = { country: false, address: false };
  const status = {};          // для диагностики: window.__e9payStatus
  window.__e9payStatus = status;
  async function runPickers(d) {
    if (picking) return;
    picking = true;
    try {
      // только когда поля уже видны (шаг 2 после «확인»), иначе подождем следующего изменения страницы
      const ctry = texts(fieldsFor(LABELS.country))[0];
      if (!picked.country && visible(ctry)) { picked.country = true; status.country = await pickCountry(d); }
      const addr = texts(fieldsFor(LABELS.address))[0];
      if (!picked.address && visible(addr)) { picked.address = true; status.address = await pickAddress(d); }
    } finally { picking = false; }
  }

  // После выбора клиента следим за страницей: на шаге 2 появятся новые поля — заполним пустые.
  let current = null, observer = null, until = 0;
  function watch() {
    if (observer) observer.disconnect();
    let timer = null;
    observer = new MutationObserver(() => {
      if (!current || Date.now() > until) { observer.disconnect(); return; }
      clearTimeout(timer);
      timer = setTimeout(() => { fill(current, true); runPickers(current); }, 300);
    });
    observer.observe(document.body, { childList: true, subtree: true, attributes: true,
                                      attributeFilter: ["style", "class"] });
  }

  window.__e9payFill = (data) => {
    current = data;
    picked.country = picked.address = false;
    delete status.country;
    delete status.address;
    until = Date.now() + 15 * 60 * 1000;
    const res = fill(data, false);
    watch();
    runPickers(data);
    return res;
  };

  // Весь путь формы для панели на странице (kica.js): шаг 1 → «확인» → шаг 2 со страной и адресом
  // Сообщение сайта в его окне («…를 입력하십시오»), если открыто
  window.__e9paySiteError = () => {
    const box = document.getElementById("validationMessage");
    if (!visible(box)) return "";
    return box.innerText.replace(/\s+/g, " ").replace(/^(\s*(레이어닫기|팝업닫기|닫기))+/, "")
      .replace(/(\s+(확인|취소|닫기))+\s*$/, "").trim().slice(0, 200);
  };
  window.__e9payCloseSiteError = async () => {
    const box = document.getElementById("validationMessage");
    if (!visible(box)) return;
    const b = [...box.querySelectorAll("a, button")].find((x) => x.textContent.trim() === "확인" && visible(x));
    if (b) { clickEl(b); await sleep(500); }
  };
  window.__e9payRun = async (data, say, again) => {
    await window.__e9payCloseSiteError();
    if (again) {                                // данные исправили в E9pay: страну и адрес выбрать заново
      for (const f of [...texts(fieldsFor(LABELS.country)), ...texts(fieldsFor(LABELS.address))]) f.value = "";
    }
    const second = () => { const e = document.querySelector('input[name="ordPw"]'); return visible(e) && e; };
    window.__e9payFill(data);
    if (!second()) {
      say("Проверяю номер…");
      await pace();
      const check = document.querySelector('input[type=button][title="주민등록번호유효성체크"]');
      if (!visible(check)) return [["Кнопка «확인» после номера", "не найдена"]];
      clickEl(check);
      if (!(await waitFor(second, 20000))) return [["Имя и номер", "сайт не пустил дальше" + (window.__e9paySiteError() ? ": " + window.__e9paySiteError() : " — проверьте имя и номер")]];
      await sleep(500);
      window.__e9payFill(data);
    }
    say("Выбираю страну и адрес…");
    await waitFor(() => status.country !== undefined && status.address !== undefined, 90000);
    fill(data, true);
    const empty = (names) => { const t = texts(fieldsFor(names)); return !t.length || t.some((x) => !x.value); };
    return [["Имя и номер", "готово"],
      ["임시번호", empty(LABELS.temp) ? "проверьте" : "готово"],
      ["Телефон", empty(LABELS.mobile) || empty(LABELS.tel) ? "проверьте" : "готово"],
      ["Страна", status.country || "не выбрана"],
      ["Адрес", status.address || "не выбран"],
      ["E-mail", empty(LABELS.email) ? "проверьте" : "готово"]];
  };

  if (typeof chrome !== "undefined" && chrome.runtime && chrome.runtime.onMessage) {
    chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
      if (msg && msg.type === "e9pay-fill") {
        reply(window.__e9payFill(msg.data));
      }
    });
  }
})();
