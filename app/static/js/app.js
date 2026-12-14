// Клиентские скрипты портала.
//
// data-autosubmit — форма с фильтрами перезагружается сама, без «Найти»:
// поле с этим атрибутом шлёт submit через 500 мс после последнего нажатия
// (набор текста не дёргает страницу на каждой букве), а select и чекбокс —
// сразу. Enter отправляет форму немедленно, минуя задержку.
(function () {
  "use strict";

  var DEBOUNCE_MS = 500;

  document.querySelectorAll("form").forEach(function (form) {
    var fields = form.querySelectorAll("[data-autosubmit]");
    if (!fields.length) {
      return;
    }

    var timer = null;

    function submitNow() {
      if (timer !== null) {
        window.clearTimeout(timer);
        timer = null;
      }
      form.submit();
    }

    fields.forEach(function (field) {
      var waitsForTyping =
        field.tagName === "INPUT" && (field.type === "text" || field.type === "search");

      if (!waitsForTyping) {
        // Список и чекбокс: выбор сделан — задержка не нужна
        field.addEventListener("change", submitNow);
        return;
      }

      field.addEventListener("input", function () {
        if (timer !== null) {
          window.clearTimeout(timer);
        }
        timer = window.setTimeout(submitNow, DEBOUNCE_MS);
      });
    });

    form.addEventListener("keydown", function (event) {
      if (event.key === "Enter") {
        event.preventDefault();
        submitNow();
      }
    });
  });
})();

// data-back — кнопка «Назад» возвращает на предыдущую страницу браузерной
// истории, а не на жёстко заданный адрес. href остаётся запасным адресом:
// без скрипта, при открытии в новой вкладке и когда возвращаться некуда
// (истории нет, страница открыта по прямому адресу или предыдущая запись —
// эта же страница после POST-редиректа, например «Корзина» →
// /tasks/trash?restored=1), переход идёт по href.
(function () {
  "use strict";

  function backTarget(clicked) {
    var node = clicked;
    while (node && node !== document) {
      if (node.nodeType === 1 && node.hasAttribute("data-back")) {
        return node;
      }
      node = node.parentNode;
    }
    return null;
  }

  // После POST → 303 на ту же страницу (например, ?saved=1 или ?restored=1)
  // referrer указывает на тот же путь: history.back() вернул бы на эту же
  // страницу без параметров, поэтому такой случай отдаём обычному href.
  function isSamePageReferrer() {
    if (!document.referrer) {
      return false;
    }
    var referrer = document.createElement("a");
    referrer.href = document.referrer;
    return (
      referrer.protocol === window.location.protocol &&
      referrer.host === window.location.host &&
      referrer.pathname === window.location.pathname
    );
  }

  document.addEventListener("click", function (event) {
    if (event.defaultPrevented) {
      return;
    }
    // Ctrl/Cmd/Shift/Alt — открытие в новой вкладке/окне: не мешаем ссылке
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
      return;
    }

    if (!backTarget(event.target)) {
      return;
    }

    if (window.history.length <= 1 || !document.referrer || isSamePageReferrer()) {
      return;
    }

    event.preventDefault();
    window.history.back();
  });
})();
