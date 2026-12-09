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
