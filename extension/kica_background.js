// KICA: хранит выбранного клиента между страницами заявки, RA и выпуска. Только в памяти Chrome, не на диске,
// не дольше 3 часов; после выпуска сертификата стирается. Паролей здесь нет.
const kicaLoad = async () => {
  const { kica } = await chrome.storage.session.get("kica");
  return kica && Date.now() - kica.at < 180 * 60000 ? kica : null;
};
// Выпуск — на основном сайте KICA: на e9pay.signra.com та же страница часто выдает ошибку
const KICA_ISSUE = ["https://www.signgate.com/issue/*", "https://www.signgate.com/issue/stepIndvdlIsue.sg"];
const KICA_RA = "https://webra.signgate.com/certmng/certmng/usrsch/usrSchList.sg";

async function kicaOpen(match, url) {          // уже открытая вкладка этого сайта или новая
  const tab = (await chrome.tabs.query({ url: match })).find((t) => !/popup|print/i.test(t.url));   // не окно документа
  if (!tab) return chrome.tabs.create({ url });
  await chrome.tabs.update(tab.id, { url, active: true });
  return chrome.windows.update(tab.windowId, { focused: true });
}

async function kicaHandle(msg) {
  if (msg.t === "clients") {
    const list = await ask("/clients");
    if (!list) return { error: "Программа E9pay не запущена — откройте ее." };
    const cur = await ask("/current");
    return { clients: list.clients, current: cur ? cur.id : null };
  }
  if (msg.t === "choose") {
    const data = await ask("/client/" + Number(msg.id));
    if (!data) return { error: "Клиент не найден в E9pay." };
    await chrome.storage.session.set({ kica: { at: Date.now(), data, name: data.name, birth: data.rrn1, step: "fill" } });
    return { ok: true };
  }
  const job = await kicaLoad();
  if (msg.t === "job") return job || {};
  if (!job) return {};
  if (msg.t === "set") await chrome.storage.session.set({ kica: { ...job, ...msg.set, at: Date.now() } });
  if (msg.t === "ra") {
    await chrome.storage.session.set({ kica: { ...job, step: "find" } });
    await kicaOpen("https://webra.signgate.com/*", KICA_RA);
  }
  if (msg.t === "issue") {
    await chrome.storage.session.set({ kica: { ...job, step: "issue", code: msg.code, ref: msg.ref } });
    await kicaOpen(...KICA_ISSUE);
  }
  if (msg.t === "contract") {                   // договор: печать в PDF → программа кладет его клиенту
    const { route } = await chrome.storage.session.get("route");
    if (!route) return {};
    if (msg.begin) await chrome.contentSettings.popups.set({ primaryPattern: "https://e9pay.signra.com:4433/*", setting: "allow" }).catch(() => {});
    const r = await ask(`/route/contract?client=${route.id}&begin=${msg.begin ? 1 : 0}`);
    if (r && r.saved) {                         // окна печати больше не нужны
      const tabs = await chrome.tabs.query({ url: ["https://*.signra.com/web-signra/common/print*", "https://www.signgate.com/statics/html/notice/*"] });
      for (const t of tabs) await chrome.tabs.remove(t.id).catch(() => {});
    }
    return r || {};
  }
  if (msg.t === "clear") await chrome.storage.session.remove("kica");
  return { ok: true };
}

chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (!msg || msg.app !== "kica" || !sender.tab) return false;
  inOrder(() => kicaHandle(msg)).then(reply, (e) => reply({ error: String(e) }));
  return true;
});
