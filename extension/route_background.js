// Маршрут клиента: заявка → RA → выпуск → Хомтакс → страховка. Общий для всех вкладок, только в памяти Chrome.
const ROUTE_STEPS = ["apply", "ra", "issue", "hometax", "nhis"];
const ROUTE_URL = {
  apply: ["https://*.signra.com/*", "https://e9pay.signra.com:4433/web-signra/main.sg"],   // не сразу на заявку: сайт отвечает ошибкой
  issue: KICA_ISSUE,
  hometax: ["https://hometax.go.kr/*", "https://hometax.go.kr/"],
  nhis: ["https://www.nhis.or.kr/*", "https://www.nhis.or.kr/nhis/index.do"],
};
const routeLoad = async () => (await chrome.storage.session.get("route")).route || null;
const routeSave = (route) => chrome.storage.session.set({ route });

async function routeOpen(step) {
  if (step === "ra") return kicaHandle({ t: "ra" });
  const target = ROUTE_URL[step];
  if (target) await kicaOpen(target[0], target[1]);
}

// Без ожидания: если Windows ответит с задержкой, маршрут не должен стоять
const notify = (options) => { chrome.notifications.create("e9pay-route", options).catch(() => {}); };

async function routeAttention(route, tab, text) {   // уведомление Windows и значок: окно Chrome может быть не на виду
  await chrome.action.setBadgeBackgroundColor({ color: "#F5C518" });
  await chrome.action.setBadgeText({ text: "!" });
  notify({ type: "basic", iconUrl: "icon128.png", title: "E9pay: требуется ваше действие",
    message: `${route.name}: ${text}`.slice(0, 250), requireInteraction: true });
}
async function routeCalm() {
  await chrome.action.setBadgeText({ text: "" });
  chrome.notifications.clear("e9pay-route").catch(() => {});
}

async function routeStart(id) {
  const r = await kicaHandle({ t: "choose", id });
  if (r.error) return r;
  const { kica } = await chrome.storage.session.get("kica");
  await routeCalm();
  await routeSave({ id: Number(id), name: kica.data.full_name || kica.name, step: "apply", need: "", tab: null, paused: false, flags: {} });
  return { ok: true };
}

async function routeHandle(msg, tab) {
  if (msg.t === "start") return routeStart(msg.id);
  const route = await routeLoad();
  if (msg.t === "state") {
    if (!route || msg.fresh) {                  // «Открыть Chrome» в программе: клиент передается один раз
      const p = await ask("/route/take");
      if (p && p.id) { await routeStart(p.id); return { route: await routeLoad(), me: tab }; }
    }
    return { route, me: tab };
  }
  if (!route) return {};
  if (msg.t === "need") {
    const again = route.need === msg.text;
    route.need = msg.text; route.tab = tab;
    await routeSave(route);
    if (!again) await routeAttention(route, tab, msg.text);
  }
  if (msg.t === "work" && (route.need || route.tab !== tab)) { route.need = ""; route.tab = tab; await routeSave(route); await routeCalm(); }
  if (msg.t === "flag") {
    if (msg.name === "began") delete route.flags.partial;   // выгрузка начата заново
    route.flags[msg.name] = true;
    await routeSave(route);
  }
  if (msg.t === "pause") { route.paused = msg.on; await routeSave(route); }
  if (msg.t === "goto") {                       // следующий этап, пропуск или нажатие на этап в полоске
    const i = ROUTE_STEPS.indexOf(route.step);
    const step = msg.step || ROUTE_STEPS[i + 1] || "done";
    route.skipped = (route.skipped || []).filter((s) => ROUTE_STEPS.indexOf(s) < ROUTE_STEPS.indexOf(step) || step === "done");
    if (msg.skip) for (const s of ROUTE_STEPS.slice(i, step === "done" ? undefined : ROUTE_STEPS.indexOf(step))) if (!route.skipped.includes(s)) route.skipped.push(s);
    if (route.step === "hometax") {             // ушли посреди выгрузки — собрано не все
      if (msg.skip && route.flags.began) route.flags.partial = true;
      delete route.flags.began;
    }
    route.step = step; route.need = ""; route.tab = null; route.paused = false;
    delete route.flags[step];
    if (step === "nhis" && msg.step) delete route.flags.nhisLogin;
    if (step === "done") {                      // кто следующий; старая программа не ответит — тогда «Забрать» вручную
      const { routeSeen = [] } = await chrome.storage.session.get("routeSeen");
      const n = await ask(`/route/next?client=${route.id}&seen=${routeSeen.join(",")}`);
      route.auto = !!n; route.result = null; route.fail = "";
      if (route.flags.noContract) route.flags.partial = true;
      route.next = n && n.id ? { id: n.id, name: n.name, left: n.left } : null;
    }
    await routeSave(route);
    await routeCalm();
    if (step === "done") {
      notify({ type: "basic", iconUrl: "icon128.png", title: "E9pay: клиент закончен",
        message: `${route.name}: проверьте и нажмите «Понятно» вверху страницы.`, requireInteraction: true });
    } else if (!msg.stay) await routeOpen(step);
  }
  if (msg.t === "show" && route.tab) {
    const t = await chrome.tabs.update(route.tab, { active: true }).catch(() => null);
    if (t) await chrome.windows.update(t.windowId, { focused: true });
  }
  if (msg.t === "logout") {                     // «Понятно»: документы — к клиенту, выход с сайтов, следующий клиент
    if (route.auto && !route.result) {
      route.result = await ask(`/route/finish?client=${route.id}&partial=${route.flags.partial ? 1 : 0}`);
      route.fail = route.result ? "" : "Программа E9pay не ответила, документы пока не забраны. Откройте ее и нажмите еще раз.";
      await routeSave(route);
      if (!route.result || route.result.problems.length) return { ok: true };   // сначала пусть человек прочитает
    }
    const { routeSeen = [] } = await chrome.storage.session.get("routeSeen");
    await chrome.storage.session.set({ routeSeen: [...routeSeen, route.id] });
    await chrome.storage.session.remove(["route", "kica"]);
    await routeCalm();
    if (route.result) notify({ type: "basic", iconUrl: "icon128.png", title: `E9pay: ${route.name}`,
      message: `Забрано документов: ${route.result.taken}. Статус: «${route.result.collected ? "Собрано" : "В процессе"}».` });
    await routeLogout();
    const next = msg.next && route.next ? await routeStart(route.next.id) : null;
    await kicaOpen("https://*.signra.com/*", next && next.ok ? ROUTE_URL.apply[1] : "https://e9pay.signra.com:4433/web-signra/main.sg");
  }
  if (msg.t === "finish") {
    await routeCalm();
    const r = await ask(`/route/finish?client=${route.id}&partial=1`);   // что успело скачаться — тоже к клиенту
    if (r && r.taken) notify({ type: "basic", iconUrl: "icon128.png", title: "E9pay: маршрут закончен",
      message: `${route.name}: забрано документов — ${r.taken}, статус «В процессе». Не нужны — «Отменить» в карточке клиента.` });
    await chrome.storage.session.remove(["route", "kica"]);
  }
  return { ok: true };
}

// Выход клиента: кнопка сайта «로그아웃», затем cookie этих сайтов и новые вкладки. RA — вход сотрудника, его не трогаем
const CLIENT_SITES = [["https://hometax.go.kr/*", "https://hometax.go.kr/"], ["https://www.nhis.or.kr/*", "https://www.nhis.or.kr/nhis/index.do"]];
async function routeLogout() {
  const press = () => {
    const b = [...document.querySelectorAll("a, button, input[type=button]")].find((e) => /^(로그아웃|logout)$/i.test((e.textContent || e.value || "").trim()));
    if (b) {                                    // «выйти?» — да: человек уже нажал «Понятно»
      window.confirm = () => true;
      b.click();
      setTimeout(() => {
        const ok = [...document.querySelectorAll('input[id$="_btn_confirm"], #modal-confirm')].find((e) => e.getClientRects().length);
        if (ok) ok.click();
      }, 1200);
    }
    return !!b;
  };
  for (const [match, home] of CLIENT_SITES) {
    const tabs = await chrome.tabs.query({ url: match });
    for (const t of tabs.slice(0, 1)) await chrome.scripting.executeScript({ target: { tabId: t.id }, world: "MAIN", func: press }).catch(() => {});
    if (tabs.length) await new Promise((r) => setTimeout(r, 2500));
    const fresh = await chrome.tabs.create({ url: "about:blank", active: false });   // раньше закрытия старых: иначе Chrome может закрыться
    for (const t of tabs) await chrome.tabs.remove(t.id).catch(() => {});
    await chrome.browsingData.remove({ origins: [new URL(home).origin] }, { cookies: true });
    await chrome.tabs.update(fresh.id, { url: home });
  }
}

async function routeIdCard(sender) {
  const route = await routeLoad(), host = new URL(sender.url).hostname;
  const place = { hometax: /^(www\.)?hometax\.go\.kr$/, nhis: /^www\.nhis\.or\.kr$/ }[route && route.step];
  if (!place || !place.test(host) || sender.frameId !== 0) return {};
  const d = await ask("/client/" + Number(route.id));
  return d && /^\d{6}$/.test(d.rrn1) && /^\d{7}$/.test(d.rrn2) ? { a: d.rrn1, b: d.rrn2 } : { missing: true };
}

chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (!msg || msg.app !== "route" || !sender.tab) return false;
  inOrder(() => (msg.t === "idcard" ? routeIdCard(sender) : routeHandle(msg, sender.tab.id))).then(reply, (e) => reply({ error: String(e) }));
  return true;
});
chrome.notifications.onClicked.addListener(() => inOrder(() => routeHandle({ t: "show" }, null)));
