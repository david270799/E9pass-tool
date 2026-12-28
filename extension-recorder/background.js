// Складывает шаги записи по порядку в chrome.storage.local. В интернет ничего не отправляет.
const cleanUrl = (u) => {                       // без параметров: в них бывают номера и ключи сессии
  try { const x = new URL(u); return x.origin + x.pathname.replace(/\d{6,}/g, (d) => "9".repeat(d.length)); } catch (_e) { return ""; }
};

let queue = Promise.resolve();                  // по одному, иначе одновременные шаги потеряются
function add(step) {
  queue = queue.then(async () => {
    const { recording, steps = [], started } = await chrome.storage.local.get(["recording", "steps", "started"]);
    if (!recording) return;
    steps.push({ n: steps.length + 1, sec: Math.round((Date.now() - started) / 100) / 10, ...step });
    await chrome.storage.local.set({ steps });
  }).catch(() => {});
  return queue;
}

async function start() {
  await chrome.storage.local.set({ recording: true, steps: [], started: Date.now() });
  await chrome.action.setBadgeBackgroundColor({ color: "#E5484D" });
  await chrome.action.setBadgeText({ text: "REC" });
  for (const t of await chrome.tabs.query({ url: ["http://*/*", "https://*/*"] })) {   // уже открытые вкладки
    chrome.scripting.executeScript({ target: { tabId: t.id, allFrames: true }, files: ["record.js"] }).catch(() => {});
  }
}

async function stop() {
  await queue;
  await chrome.storage.local.set({ recording: false });
  await chrome.action.setBadgeText({ text: "" });
}

chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  const run = msg.t === "start" ? start() : msg.t === "stop" ? stop()
    : msg.t === "note" ? add({ do: "заметка", text: msg.text })
    : msg.t === "step" && sender.tab ? add({ tab: sender.tab.id, frame: sender.frameId, url: cleanUrl(sender.url), ...msg.step }) : null;
  if (!run) return false;
  run.then(() => reply({ ok: true }), (e) => reply({ error: String(e) }));
  return true;
});

chrome.tabs.onCreated.addListener((t) => { add({ do: "новое окно", tab: t.id, from: t.openerTabId }); });
chrome.tabs.onRemoved.addListener((id) => { add({ do: "окно закрыто", tab: id }); });
chrome.tabs.onUpdated.addListener((id, info, t) => {
  if (info.status === "complete") add({ do: "страница открылась", tab: id, url: cleanUrl(t.url) });
});
chrome.downloads.onCreated.addListener((d) => {
  add({ do: "скачивание файла", url: cleanUrl(d.url), mime: d.mime, ext: (/\.(\w{1,5})$/.exec(d.filename) || [])[1] });
});
