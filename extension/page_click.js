// Выполняется в самой странице (world: MAIN). Ссылки вида «javascript:…» Chrome не дает нажимать из расширения —
// нажатие молча пропадает. Поэтому расширение посылает элементу событие, а нажимает уже сама страница.
document.addEventListener("e9pay-click", (e) => { if (e.target instanceof HTMLElement) e.target.click(); }, true);
// строки таблиц (список сертификатов) слушают и нажатие кнопки мыши
document.addEventListener("e9pay-press", (e) => {
  for (const t of ["mousedown", "mouseup"]) e.target.dispatchEvent(new MouseEvent(t, { bubbles: true, cancelable: true, view: window }));
  if (e.target instanceof HTMLElement) e.target.click();
}, true);
document.documentElement.dataset.e9payClick = "1";
