// Клиентские скрипты портала.
//
// data-autosubmit — форма с фильтрами перезагружается сама, без «Найти»:
// поле с этим атрибутом шлёт submit через 500 мс после последнего нажатия
// (набор текста не дёргает страницу на каждой букве), а select и чекбокс —
// сразу. Enter отправляет форму немедленно, минуя задержку.
(function () {
  "use strict";

  var DEBOUNCE_MS = 500;
  // id поля, из которого ушла форма: переживает перезагрузку и возвращает
  // фокус с курсором в конец поля (см. блок ниже)
  var FOCUS_KEY = "portal:autosubmit-focus";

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
      // Покинем страницу — запомним поле, где стоял курсор, чтобы после
      // перезагрузки вернуть в него фокус и не набирать текст заново
      var active = document.activeElement;
      if (active && active.id && form.contains(active)
          && active.tagName === "INPUT"
          && (active.type === "text" || active.type === "search")
          && active.hasAttribute("data-autosubmit")) {
        try {
          window.sessionStorage.setItem(FOCUS_KEY, active.id);
        } catch (error) {
          // без хранилища фокус просто не восстановится
        }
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

// Возврат фокуса после автоотправки: поле, из которого ушла форма, снова
// получает фокус, а курсор встаёт в конец введённого текста. Ключ читается
// один раз и сразу удаляется — на других страницах фокус не «залипает».
(function () {
  "use strict";

  var FOCUS_KEY = "portal:autosubmit-focus";
  var fieldId = null;
  try {
    fieldId = window.sessionStorage.getItem(FOCUS_KEY);
    window.sessionStorage.removeItem(FOCUS_KEY);
  } catch (error) {
    return;
  }
  if (!fieldId) {
    return;
  }
  var field = document.getElementById(fieldId);
  if (!field || !field.hasAttribute("data-autosubmit")) {
    return;
  }
  field.focus();
  // setSelectionRange не поддерживает type="number", а сохраняем мы только
  // текстовые поля и поиск — проверка на всякий случай
  if ((field.type === "text" || field.type === "search") && field.value) {
    var end = field.value.length;
    field.setSelectionRange(end, end);
  }
})();
