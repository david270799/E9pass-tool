const $ = (id) => document.getElementById(id);
const send = (m) => chrome.runtime.sendMessage(m);

async function show(message) {
  const { recording, steps = [] } = await chrome.storage.local.get(["recording", "steps"]);
  $("start").hidden = recording; $("stop").hidden = $("noteRow").hidden = !recording;
  $("again").hidden = recording || !steps.length;
  $("state").textContent = message || (recording
    ? `Идет запись, шагов: ${steps.length}. Делайте работу как обычно, потом остановите.`
    : "Нажмите «Начать», сделайте свою работу на сайте один раз и остановите. Имена, номера и пароли не записываются.");
}

async function save() {
  const { steps = [], started } = await chrome.storage.local.get(["steps", "started"]);
  const d = new Date(started), p = (n) => String(n).padStart(2, "0");
  const name = `E9pay-zapis_${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}_${p(d.getHours())}-${p(d.getMinutes())}.json`;
  const body = JSON.stringify({ recorder: chrome.runtime.getManifest().version, steps }, null, 1);
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([body], { type: "application/json" }));
  a.download = name;
  a.click();
  show(`Сохранено в «Загрузки»: ${name}. Отправьте этот файл в чат.`);
}

$("start").onclick = async () => { await send({ t: "start" }); show(); };
$("stop").onclick = async () => { await send({ t: "stop" }); await save(); };
$("again").onclick = save;
$("add").onclick = async () => {
  const text = $("note").value.trim();
  if (text) { await send({ t: "note", text }); $("note").value = ""; show("Пояснение добавлено."); }
};
$("note").onkeydown = (e) => { if (e.key === "Enter") $("add").click(); };
show();
