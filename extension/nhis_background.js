// Страховка (nhis.or.kr): хранит шаг между перезагрузками страницы и отдает скачанный PDF программе E9pay.
const nhisLoad = async () => (await chrome.storage.session.get("nhis")).nhis || null;
const nhisSave = (nhis) => chrome.storage.session.set({ nhis });
const NHIS = "https://www.nhis.or.kr/*";

async function nhisHandle(msg, tab) {
  const job = await nhisLoad();
  if (msg.t === "start") {
    const client = await routeClient("nhis");
    const f = await ask("/nhis/folder?" + client);
    if (!f) return { error: (await ask("/ping")) ? "Эта версия E9pay еще не умеет страховку — обновите программу." : "Программа E9pay не запущена — откройте ее и нажмите еще раз." };
    if (!f.folder) return { error: "В E9pay не выбрана общая папка документов: Ещё → Типы документов." };
    if (f.leftovers.length) return { error: `В общей папке уже лежит ${f.leftovers.join(", ")}. Сначала заберите его к клиенту («Забрать»).` };
    // справка открывается в новом окне и скачивается сама: разрешаем это только для nhis.or.kr
    await chrome.contentSettings.popups.set({ primaryPattern: NHIS, setting: "allow" });
    await chrome.contentSettings.automaticDownloads.set({ primaryPattern: NHIS, setting: "allow" });
    await nhisSave({ client, tab, step: "search", windows: [], download: null, done: false, at: Date.now() });
    return { ok: true };
  }
  if (!job || job.tab !== tab) return {};
  if (msg.t === "state") return Date.now() - job.at > 300000 ? {} : { mine: true, step: job.step, done: job.done, saved: job.saved, why: job.why };
  if (msg.t === "step") { job.step = msg.step; await nhisSave(job); return { ok: true }; }
  if (msg.t === "stop") {
    await chrome.storage.session.remove("nhis");
    for (const id of job.windows) await chrome.tabs.remove(id).catch(() => {});
    return { ok: true };
  }
  return {};
}

chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (!msg || msg.app !== "nhis" || !sender.tab) return false;
  inOrder(() => nhisHandle(msg, sender.tab.id)).then(reply, (e) => reply({ error: String(e) }));
  return true;
});

chrome.tabs.onCreated.addListener((t) => inOrder(async () => {
  const job = await nhisLoad();
  if (!job || job.step !== "download" || t.openerTabId !== job.tab) return;
  job.windows.push(t.id);
  await nhisSave(job);
}));

chrome.downloads.onCreated.addListener((d) => inOrder(async () => {
  const job = await nhisLoad();
  if (!job || job.step !== "download" || job.download !== null || !/^https:\/\/www\.nhis\.or\.kr\//.test(d.url)) return;
  job.download = d.id;
  await nhisSave(job);
}).then(() => nhisFinish(d.id)));
chrome.downloads.onChanged.addListener((c) => { if (c.state) nhisFinish(c.id); });

const nhisFinish = (id) => inOrder(async () => {
  const job = await nhisLoad();
  if (!job || job.done || job.download !== id) return;
  const [d] = await chrome.downloads.search({ id });
  if (!d || d.state === "in_progress") return;
  const r = d.state === "complete" ? await ask(`/nhis/collect?path=${encodeURIComponent(d.filename)}&${job.client || ""}`) : null;
  job.done = true;
  job.saved = !!(r && r.ok);
  job.why = d.state !== "complete" ? "загрузка прервана" : "файл не удалось переложить — перетащите его в клиента вручную";
  await nhisSave(job);
});
