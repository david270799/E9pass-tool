// Складывает шаги записи по порядку в chrome.storage.local. В интернет ничего не отправляет.
const cleanUrl = (u) => {                       // без параметров: в них бывают номера и ключи сессии
  try { const x = new URL(u); return x.origin + x.pathname.replace(/\d{6,}/g, (d) => "9".repeat(d.length)); } catch (_e) { return ""; }
};

let queue = Promise.resolve();                  // по одному, иначе одновременные шаги потеряются
// Только вкладки, с которыми человек работает: активная в начале, те, где он что-то нажал, и открытые из них.
// Остальные открытые вкладки (почта, мессенджеры) в запись не попадают.
function add(step, touch) {
  queue = queue.then(async () => {
    const { recording, steps = [], started, tabs = [] } = await chrome.storage.local.get(["recording", "steps", "started", "tabs"]);
    if (!recording) return;
    if (step.tab !== undefined && !tabs.includes(step.tab)) {
      if (!touch && !tabs.includes(step.from)) return;
      tabs.push(step.tab);
      await chrome.storage.local.set({ tabs });
    }
    steps.push({ n: steps.length + 1, sec: Math.round((Date.now() - started) / 100) / 10, ...step });
    await chrome.storage.local.set({ steps });
  }).catch(() => {});
  return queue;
}

// ---- скриншоты
const pending = new Set();
const areas = (tabId) => chrome.scripting.executeScript({ target: { tabId, allFrames: true }, func: () => (window.__recorderAreas ? window.__recorderAreas() : null) })
  .then((r) => (r.some((x) => x.frameId === 0 && x.result) ? r : null), () => null);

async function shoot(tab, id, frameId, x, y) {
  const { recording, hideData = true } = await chrome.storage.local.get(["recording", "hideData"]);
  if (!recording) return;
  const before = areas(tab.id);                 // до и после снимка: страница могла сдвинуться
  const url = await chrome.tabs.captureVisibleTab(tab.windowId, { format: "jpeg", quality: 90 });
  const all = [await before, await areas(tab.id)];
  const first = all[0] || all[1];
  if (!first) return;                           // не знаем, где личные данные, — снимок не сохраняем
  const image = await createImageBitmap(await (await fetch(url)).blob());
  const top = first.find((r) => r.frameId === 0).result;
  // размеры снимка и страницы не сходятся — закрасить точно нельзя, снимок не сохраняем
  if (Math.abs((image.width / top.width) / (image.height / top.height) - 1) > 0.02) return;
  const scale = Math.min(1, 1400 / image.width), k = (image.width / top.width) * scale;
  const canvas = new OffscreenCanvas(Math.round(image.width * scale), Math.round(image.height * scale));
  const g = canvas.getContext("2d");
  g.drawImage(image, 0, 0, canvas.width, canvas.height);
  if (hideData) {
    g.fillStyle = "#c4c8ce";
    if (!all[0] || !all[1]) g.fillRect(0, 0, canvas.width, canvas.height);   // страница сменилась посреди снимка
    for (const frames of all) for (const f of frames || []) for (const [a, b, c, d] of (f.result && f.result.rects) || []) g.fillRect(a * k - 1, b * k - 1, (c - a) * k + 2, (d - b) * k + 2);
  }
  const f = frameId !== null && first.find((r) => r.frameId === frameId);
  if (f && f.result) {                          // красный круг — куда нажал
    const r = f.result;
    g.beginPath(); g.arc((r.x + x * r.k) * k, (r.y + y * r.k) * k, 20, 0, 7);
    g.lineWidth = 7; g.strokeStyle = "#fff"; g.stroke(); g.lineWidth = 4; g.strokeStyle = "#E5484D"; g.stroke();
  }
  const bytes = new Uint8Array(await (await canvas.convertToBlob({ type: "image/jpeg", quality: 0.72 })).arrayBuffer());
  let bin = "";
  for (let i = 0; i < bytes.length; i += 8192) bin += String.fromCharCode(...bytes.subarray(i, i + 8192));
  await chrome.storage.local.set({ ["shot:" + id]: "data:image/jpeg;base64," + btoa(bin) });
}
function picture(...args) {
  const p = shoot(...args).catch(() => {});     // Chrome дает не больше 2 снимков в секунду — лишний пропускаем
  pending.add(p); p.finally(() => pending.delete(p));
  return p;
}
async function pictureNow() {                   // без нажатия: пояснение и конец записи
  const [tab] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  if (!tab || !/^https?:/.test(tab.url || "")) return null;
  const id = `${Date.now()}-now`;
  await picture(tab, id, null);
  return id;
}

async function start() {
  const old = Object.keys(await chrome.storage.local.get(null)).filter((k) => k.startsWith("shot:"));
  await chrome.storage.local.remove(old);
  const [active] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  await chrome.storage.local.set({ recording: true, steps: [], started: Date.now(), tabs: active ? [active.id] : [] });
  await chrome.action.setBadgeBackgroundColor({ color: "#E5484D" });
  await chrome.action.setBadgeText({ text: "REC" });
  for (const t of await chrome.tabs.query({ url: ["http://*/*", "https://*/*"] })) {   // уже открытые вкладки
    chrome.scripting.executeScript({ target: { tabId: t.id, allFrames: true }, files: ["record.js"] }).catch(() => {});
  }
}

async function stop() {
  await add({ do: "конец записи", shot: await pictureNow() });
  await Promise.all(pending);
  await chrome.storage.local.set({ recording: false });
  await chrome.action.setBadgeText({ text: "" });
}

chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  const run = msg.t === "start" ? start() : msg.t === "stop" ? stop()
    : msg.t === "note" ? pictureNow().then((shot) => add({ do: "заметка", text: msg.text, shot }))
    : msg.t === "shot" && sender.tab && sender.tab.active ? picture(sender.tab, msg.id, sender.frameId, msg.x, msg.y)
    : msg.t === "step" && sender.tab ? add({ tab: sender.tab.id, frame: sender.frameId, url: cleanUrl(sender.url), ...msg.step }, msg.step.do !== "появились кнопки и поля") : null;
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
