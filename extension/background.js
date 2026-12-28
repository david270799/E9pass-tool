// Выгрузка с Хомтакса: посредник между страницей сайта, окнами документов, просмотрщиком ClipReport
// и программой E9pay на этом компьютере. Кнопки нажимают hometax_list.js, hometax_popup.js и hometax_report.js.
//
// Виды документов (job.kind):
//   pay — 지급명세서: окно «미리보기» с «공개», просмотрщик внутри него;
//   sme — 중소기업 취업자 감면명세: сразу окно просмотрщика;
//   tax — 종합소득세 신고서: окно со списком форм, отдельное окно «개인정보 공개», затем «일괄출력».

const PORTS = [47821, 47822, 47823];
const HDR = { "X-E9pay": "1" };

async function ask(path, body) {
  for (const p of PORTS) {
    try {
      const r = await fetch(`http://127.0.0.1:${p}${path}`, { cache: "no-store", headers: HDR, method: body ? "POST" : "GET", body });
      if (r.ok) return await r.json();
    } catch (_e) { /* порт не наш — следующий */ }
  }
  return null;
}

// Состояние в storage.session: service worker Chrome может выгрузить в любой момент
const load = async () => (await chrome.storage.session.get("job")).job || null;
const save = (job) => chrome.storage.session.set({ job });
let queue = Promise.resolve();                  // по одному: иначе одновременные сообщения затрут состояние
const inOrder = (fn) => {
  const p = queue.then(fn);
  queue = Promise.race([p.catch(() => {}), queue.then(() => new Promise((r) => setTimeout(r, 30000)))]);   // зависшее не держит остальных
  return p;
};

// Идет маршрут — документы складываются в личную папку его клиента, а не в общую на весь офис
async function routeClient(step) {
  const { route } = await chrome.storage.session.get("route");
  return route && route.step === step ? "client=" + route.id : "";
}

async function screenshot(tab, msg) {
  await chrome.windows.update(tab.windowId, { focused: true });
  await chrome.tabs.update(tab.id, { active: true });
  await new Promise((r) => setTimeout(r, 400));
  const url = await chrome.tabs.captureVisibleTab(tab.windowId, { format: "png" });
  const r = await ask(`/hometax/screenshot?n=${msg.n}&replace=${msg.replace ? 1 : 0}&${await routeClient("hometax")}`, await (await fetch(url)).blob());
  return { ok: !!(r && r.ok) };
}

// Выполняется в самой странице: confirm() иначе ждет человека. Отвечаем только на вопрос о «일괄출력».
function acceptBatchQuestion() {
  if (window.__e9payConfirm) return;
  window.__e9payConfirm = true;
  const original = window.confirm;
  window.confirm = function (text) {
    if (/소요/.test(text) && /진행하시겠습니까/.test(text)) {
      document.documentElement.dataset.e9payBatch = "1";
      return true;
    }
    return original.call(window, text);
  };
}

async function handle(msg, sender) {
  const tab = sender.tab && sender.tab.id;
  if (msg.t === "folder") return (await ask("/hometax/folder?" + (await routeClient("hometax")))) || { offline: true };
  if (msg.t === "focus") {                      // закончили — показать страницу с результатом
    await chrome.windows.update(sender.tab.windowId, { focused: true }).catch(() => {});
    return { ok: true };
  }
  if (msg.t === "screen") return screenshot(sender.tab, msg);
  if (msg.t === "start") {                      // сейчас будет открыт документ name
    await ask("/hometax/begin" + (msg.first ? "?first=1" : ""));
    await save({ client: await routeClient("hometax"), kind: msg.kind, name: msg.name, list: tab, tabs: [], main: null, stage: "open", pick: msg.pick || 0, count: null, revealAt: null, publicAt: null, batchAt: null, batchLoaded: false, shown: false, check: false, step: "жду окно" });
    return { ok: true };
  }
  const job = await load();
  if (!job) return {};

  if (tab === job.list) {
    if (msg.t === "poll") {
      if (job.stage === "printed" && ((await ask(`/hometax/saved?name=${job.name}&${job.client || ""}`)) || {}).saved) return { stage: "saved", check: job.check, count: job.count };
      return { stage: job.stage, step: job.step, count: job.count };
    }
    if (msg.t === "end") {
      await chrome.storage.session.remove("job");
      for (const id of job.tabs) await chrome.tabs.remove(id).catch(() => {});
    }
    return { ok: true };
  }
  if (!job.tabs.includes(tab)) return {};       // окно открыто человеком, а не выгрузкой

  if (msg.t === "popup" && sender.frameId === 0) {
    if (msg.what === "privacy") return { ok: job.kind === "tax" };
    if (msg.what !== job.kind || job.main) return {};
    job.main = tab; job.stage = "popup"; job.step = "загружаю…";
    if (msg.count) job.count = msg.count;
    await save(job);
    return { ok: true, pick: job.pick };
  }
  if (msg.t === "reveal") { job.revealAt = msg.at; job.step = "공개…"; await save(job); return { ok: true }; }
  if (msg.t === "public") { job.publicAt = msg.at; job.step = "공개…"; await save(job); return { ok: true }; }
  if (msg.t === "state") return { public: job.publicAt !== null, shown: job.shown, batchLoaded: job.batchLoaded };
  if (msg.t === "front") {                      // окно позади других Chrome не отрисовывает — вывести вперед
    await chrome.windows.update(sender.tab.windowId, { focused: true }).catch(() => {});
    return { ok: true };
  }
  if (msg.t === "confirm") {                    // «займет 2~3 минуты, продолжить?» — ответить «OK»
    await chrome.scripting.executeScript({ target: { tabId: tab, frameIds: [0] }, world: "MAIN", func: acceptBatchQuestion });
    return { ok: true };
  }
  if (msg.t === "batch") { job.batchAt = job.batchAt || msg.at; job.step = "готовится…"; job.check = job.check || msg.check; await save(job); return { ok: true }; }

  // просмотрщик готов к печати — можно ли уже печатать этот вид?
  if (msg.t === "report") {
    if (job.stage === "printed") return { stop: true };
    if (msg.early && job.kind !== "tax") return {};
    if (job.kind === "sme") {
      if (sender.frameId !== 0 || (job.main && job.main !== tab)) return { stop: true };
      if (!job.main) { job.main = tab; job.stage = "popup"; await save(job); }
      return { go: true };
    }
    if (job.kind === "tax" && job.main && tab !== job.main && sender.frameId === 0) {
      await chrome.tabs.remove(tab).catch(() => {});   // лишнее окно просмотра поверх нужного: человек его тоже закрывает
      return { stop: true };
    }
    if (tab !== job.main || sender.frameId === 0) return {};
    if (job.kind === "pay") {
      if (!job.shown && job.revealAt !== null && msg.loadedAt >= job.revealAt) { job.shown = true; await save(job); }
      if (job.publicAt === null) return {};
      if (msg.loadedAt >= job.publicAt) return { go: true };
      return job.count > 1 ? {} : { old: true };       // в окне несколько документов: старый вид — это другой документ
    }
    if (job.batchAt !== null) {
      if (msg.loadedAt < job.batchAt) return {};
      if (!job.batchLoaded) { job.batchLoaded = true; await save(job); }
      return msg.early ? {} : { go: true };
    }
    if (msg.early) return {};
    if (!job.shown && job.publicAt !== null && msg.loadedAt >= job.publicAt) { job.shown = true; await save(job); }
    return {};
  }
  if (msg.t === "name") {                       // просмотрщик не обновился сам — нажать на ФИО слева
    await chrome.tabs.sendMessage(job.main, { t: "clickName" }, { frameId: 0 }).catch(() => {});
    return { ok: true };
  }
  if (msg.t === "print" && job.stage === "popup") {   // только один раз на документ
    job.stage = "printed"; job.step = "печать…"; job.check = job.check || !!msg.check;
    await save(job);
    return { go: true };
  }
  return {};
}

chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (!msg || msg.app !== "hometax") return false;
  inOrder(() => handle(msg, sender)).then(reply, (e) => reply({ error: String(e) }));
  return true;
});

// Окна, открытые сайтом во время выгрузки: только с ними и работаем, их же потом закрываем
chrome.tabs.onCreated.addListener((t) => inOrder(async () => {
  const job = await load();
  if (!job || !(t.openerTabId === job.list || job.tabs.includes(t.openerTabId))) return;
  job.tabs.push(t.id);
  await save(job);
}));

importScripts("nhis_background.js", "kica_background.js", "route_background.js");
