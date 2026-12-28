const $ = (id) => document.getElementById(id);
const send = (m) => chrome.runtime.sendMessage(m);
const report = () => chrome.tabs.create({ url: "report.html" });

async function show(message) {
  const { recording, steps = [], hideData = true } = await chrome.storage.local.get(["recording", "steps", "hideData"]);
  $("hide").checked = hideData;
  $("start").hidden = $("hideRow").hidden = recording;
  $("stop").hidden = $("noteRow").hidden = !recording;
  $("again").hidden = recording || !steps.length;
  $("state").textContent = message || (recording
    ? `Идет запись, шагов: ${steps.length}. Делайте работу как обычно.`
    : "Нажмите «Начать» и сделайте свою работу на сайте один раз. На каждое нажатие сохранится скриншот.");
}

$("hide").onchange = () => chrome.storage.local.set({ hideData: $("hide").checked });
$("start").onclick = async () => { await send({ t: "start" }); show(); };
$("stop").onclick = async () => { $("stop").disabled = true; await send({ t: "stop" }); report(); };
$("again").onclick = report;
$("add").onclick = async () => {
  const text = $("note").value.trim();
  if (text) { $("note").value = ""; await send({ t: "note", text }); show("Пояснение добавлено."); }
};
$("note").onkeydown = (e) => { if (e.key === "Enter") $("add").click(); };
show();
