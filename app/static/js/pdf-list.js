// Кнопка «Просмотр документа», когда в архиве ответа несколько PDF: вместо
// сразу файла открывается окно со списком PDF, левый верхний угол которого
// совпадает с левым верхним углом нажатой кнопки. Не помещается вниз —
// окно раскрывается вверх от кнопки (нижний край на уровне её верхнего края).
// Строки окна — обычные ссылки в новую вкладку (тот же маршрут
// /files/archive-pdf): их копирует скрипт из скрытого списка рядом с таблицей
// (его id — в data-pdf-list кнопки). Один PDF — атрибута нет, ссылка открывает
// документ сама, как раньше.
(function () {
  "use strict";

  var dialog = document.getElementById("pdf-list-dialog");
  var items = dialog ? dialog.querySelector("[data-pdf-list-items]") : null;

  // Браузер без <dialog>: окно не открывается, кнопка работает как без скрипта
  if (!dialog || !items || typeof dialog.showModal !== "function") {
    return;
  }

  var button = null;

  // Ближайший элемент с data-pdf-list: клик может прийти по иконке внутри
  // ссылки, а не по самой ссылке
  function listButton(clicked) {
    var node = clicked;
    while (node && node !== document) {
      if (node.nodeType === 1 && node.hasAttribute("data-pdf-list")) {
        return node;
      }
      node = node.parentNode;
    }
    return null;
  }

  // Левый верхний угол окна — в левом верхнем углу кнопки. Если окно не
  // помещается под кнопкой, оно раскрывается вверх от неё: нижний край — на
  // уровне верхнего края кнопки, но не выше начала экрана
  function place(target) {
    var rect = target.getBoundingClientRect();
    var margin = 8;
    dialog.style.left = rect.left + "px";
    dialog.style.top = rect.top + "px";
    dialog.showModal();
    if (rect.top + dialog.offsetHeight > window.innerHeight - margin) {
      var above = rect.top - dialog.offsetHeight;
      dialog.style.top = Math.max(margin, above) + "px";
    }
  }

  document.addEventListener("click", function (event) {
    var target = listButton(event.target);
    if (!target) {
      return;
    }
    // Ctrl/Cmd/Shift/Alt — открытие в новой вкладке: не мешаем ссылке
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
      return;
    }
    var source = document.getElementById(target.getAttribute("data-pdf-list"));
    if (!source) {
      return;
    }
    event.preventDefault();
    while (items.firstChild) {
      items.removeChild(items.firstChild);
    }
    // Список строк — копия скрытого: ссылки и их адреса те же
    var rows = source.cloneNode(true);
    while (rows.firstChild) {
      items.appendChild(rows.firstChild);
    }
    button = target;
    place(target);
  });

  // Клик по подложке (само окно, не строка) закрывает окно
  dialog.addEventListener("click", function (event) {
    if (event.target === dialog) {
      dialog.close();
    }
  });

  // Клик по строке: ссылка открывает выбранный PDF в новой вкладке, окно
  // закрывается (Esc закрывает его само, без скрипта)
  items.addEventListener("click", function (event) {
    var node = event.target;
    while (node && node !== items) {
      if (node.nodeType === 1 && node.tagName === "A") {
        dialog.close();
        return;
      }
      node = node.parentNode;
    }
  });

  // После закрытия фокус возвращается на кнопку, с которой окно открыли
  dialog.addEventListener("close", function () {
    if (button) {
      button.focus();
      button = null;
    }
  });
})();
