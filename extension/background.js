// Выгрузка с Хомтакса: посредник между страницей списка, окном «미리보기» и просмотрщиком ClipReport
// (это три разных окна/сайта) и программой E9pay на этом компьютере (проверка, что файл сохранен).
// Шаги нажимают hometax_list.js, hometax_popup.js и hometax_report.js.

const PORTS = [47821, 47822, 47823];
const HDR = { "X-E9pay": "1" };

async function ask(path) {
  for (const p of PORTS) {
    try {
      const r = await fetch(`http://127.0.0.1:${p}${path}`, { cache: "no-store", headers: HDR });
      if (r.ok) return await r.json();
    } catch (_e) { /* порт не наш — следующий */ }
  }
  return null;
}

// Состояние в storage.session: service worker Chrome может выгрузить в любой момент
const load = async () => (await chrome.storage.session.get("job")).job || null;
const save = (job) => chrome.storage.session.set({ job });

async function handle(msg, sender) {
  const tab = sender.tab && sender.tab.id;
  if (msg.t === "folder") return (await ask("/hometax/folder")) || { offline: true };
  let job = await load();

  if (msg.t === "start") {             // список: сейчас будет нажата «보기» для документа name
    await ask("/hometax/begin");
    await save({ name: msg.name, list: tab, popup: null, stage: "open", publicAt: null });
    return { ok: true };
  }
  if (!job) return {};

  if (msg.t === "poll" && tab === job.list) {
    if (job.stage === "printed" && (await ask("/hometax/saved?name=" + job.name) || {}).saved) return { stage: "saved", check: job.check };
    return { stage: job.stage };
  }
  if (msg.t === "end" && tab === job.list) {
    await chrome.storage.session.remove("job");
    if (job.popup) await chrome.tabs.remove(job.popup).catch(() => {});
    return { ok: true };
  }
  // окно, открытое этой кнопкой: первое всплывающее окно Хомтакса после «start»
  if (msg.t === "popup" && tab !== job.list && !job.popup && sender.frameId === 0) {
    job.popup = tab; job.stage = "popup";
    await save(job);
    return { name: job.name };
  }
  if (tab !== job.popup) return {};
  if (msg.t === "public") { job.publicAt = msg.at; await save(job); return { ok: true }; }
  if (msg.t === "report") return { name: job.name, publicAt: job.publicAt, stage: job.stage };
  if (msg.t === "name") {              // просмотрщик не обновился сам — нажать на ФИО слева
    await chrome.tabs.sendMessage(job.popup, { t: "clickName" }, { frameId: 0 }).catch(() => {});
    return { ok: true };
  }
  if (msg.t === "print" && job.stage === "popup") {   // только один раз на документ
    job.stage = "printed"; job.check = !!msg.check;
    await save(job);
    await chrome.tabs.sendMessage(job.popup, { t: "title", name: job.name }, { frameId: 0 }).catch(() => {});
    return { go: true };
  }
  return {};
}

chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (!msg || msg.app !== "hometax") return false;
  handle(msg, sender).then(reply, (e) => reply({ error: String(e) }));
  return true;
});
