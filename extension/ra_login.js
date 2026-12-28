// RA (webra.signgate.com): вход сотрудника нужен один раз. Маршрут ждет его и сам открывает поиск заявок.
(async () => {
  const R = window.__e9payRoute;
  if (!R || window.top !== window) return;
  await R.ready;
  if (!R.on("ra") || document.getElementById("searchType") || document.getElementById("regCertNo")) return;
  const inside = [...document.querySelectorAll("a, button, input[type=button]")].some((e) => /로그아웃|logout/i.test(e.textContent + (e.value || "")));
  if (!inside) await R.need("Войдите в RA как сотрудник. Это нужно один раз, для следующих клиентов вход сохранится.", ["Я вошел — дальше"]);
  await R.pace();
  location.assign("/certmng/certmng/usrsch/usrSchList.sg");
})();
