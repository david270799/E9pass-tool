// Отчет: шаги со скриншотами. Сохраняется одним HTML-файлом, внутри — и технические данные шагов.
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text) e.textContent = text; return e; };
const pad = (n) => String(n).padStart(2, "0");
let data = {}, stamp = "";

function describe(s) {
  if (s.do === "нажатие") return `Нажатие: ${s.on || s.path}`;
  if (s.do === "поле изменено") return `Поле изменено: ${s.path}` + (s.shape ? ` (вид: ${s.shape})` : "") + (s.option ? ` (вариант ${s.option})` : "") + ("checked" in s ? (s.checked ? " (включено)" : " (выключено)") : "");
  if (s.do === "заметка") return s.text;
  if (s.do === "появились кнопки и поля") return `Появились кнопки и поля: ${s.list.length}`;
  return s.do[0].toUpperCase() + s.do.slice(1) + (s.path ? `: ${s.path}` : "");
}

async function draw() {
  const all = await chrome.storage.local.get(null);
  const steps = all.steps || [], d = new Date(all.started || Date.now()), main = document.getElementById("main");
  stamp = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}_${pad(d.getHours())}-${pad(d.getMinutes())}`;
  data = { recorder: chrome.runtime.getManifest().version, steps };
  main.append(el("h1", "", "Отчет о действиях"), el("p", "sub", `${stamp.replace("_", " ").replace(/-(\d\d)$/, ":$1")}, шагов: ${steps.length}`));
  for (const s of steps) {
    const src = s.shot && all["shot:" + s.shot];
    const box = el("section", s.do === "заметка" ? "note" : s.do === "нажатие" || src ? "" : "small");
    const line = el("div");
    line.append(el("span", "n", `${s.n}`), el("span", "", describe(s)));
    box.append(line);
    if (s.url && (s.do === "нажатие" || s.do === "страница открылась")) box.append(el("div", "url", s.url));
    if (src) {
      const img = el("img"); img.src = src; img.alt = `Шаг ${s.n}`;
      const del = el("button", "del", "Удалить скриншот");
      del.onclick = async () => { img.remove(); del.remove(); await chrome.storage.local.remove("shot:" + s.shot); };
      box.append(img, del);
    }
    main.append(box);
  }
}

document.getElementById("save").onclick = () => {
  const main = document.getElementById("main").cloneNode(true);
  main.querySelectorAll(".del").forEach((b) => b.remove());
  const json = JSON.stringify(data, null, 1).replace(/</g, "\\u003c");
  const html = `<!doctype html>\n<html lang="ru"><head><meta charset="utf-8"><title>Отчет о действиях</title><style>${document.getElementById("css").textContent}</style></head><body>${main.outerHTML}\n<script type="application/json" id="steps">${json}</script></body></html>`;
  const a = el("a");
  a.href = URL.createObjectURL(new Blob([html], { type: "text/html" }));
  a.download = `otchet_${stamp}.html`;
  a.click();
  document.getElementById("info").textContent = `Сохранено в «Загрузки»: ${a.download}`;
};
draw();
