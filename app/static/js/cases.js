/* Карточка наследственного дела (/cases/{id}) и карточка ответа Росреестра:
   подтверждение удаления/отвязки. Своё окно вместо window.confirm(): у
   браузерного сверху печатается служебная строка «Подтвердите действие на
   сайте 127.0.0.1», а правила проекта требуют свой диалог. Без скрипта
   карточка остаётся обычной формой — действие начинается сразу после нажатия
   кнопки. */
(function () {
  "use strict";

  var dialog = document.getElementById("case-confirm");
  if (!dialog) {
    return;
  }

  var textNode = dialog.querySelector("[data-case-confirm-text]");
  var cancelButton = dialog.querySelector("[data-case-confirm-cancel]");
  var acceptButton = dialog.querySelector("[data-case-confirm-accept]");
  // Надпись кнопки по умолчанию: у карточки дела это «Удалить», у ответа
  // Росреестра — «Отвязать»; формы с data-confirm-action подменяют её
  var defaultAcceptText = acceptButton ? acceptButton.textContent : "";
  // Форма удаления, ожидающая подтверждения
  var pendingForm = null;

  function closeDialog() {
    pendingForm = null;
    if (typeof dialog.close === "function") {
      dialog.close();
    }
  }

  // form.submit() отправляет форму напрямую, минуя обработчик submit — окно
  // не показывается второй раз
  function submitPending() {
    var form = pendingForm;
    pendingForm = null;
    if (typeof dialog.close === "function") {
      dialog.close();
    }
    if (form) {
      form.submit();
    }
  }

  if (cancelButton) {
    cancelButton.addEventListener("click", closeDialog);
  }
  if (acceptButton) {
    acceptButton.addEventListener("click", submitPending);
  }

  // Escape и кнопка закрытия: просто забываем ожидающую форму
  dialog.addEventListener("close", function () {
    pendingForm = null;
  });

  // Клик по затемнённой подложке: цель совпадает с самим окном
  dialog.addEventListener("click", function (event) {
    if (event.target === dialog) {
      closeDialog();
    }
  });

  // Формы с data-confirm спрашивают подтверждение перед отправкой
  document.addEventListener("submit", function (event) {
    var form = event.target;
    if (!form || typeof form.getAttribute !== "function") {
      return;
    }
    var submitter = event.submitter || null;
    var message = (submitter && submitter.getAttribute("data-confirm"))
      || form.getAttribute("data-confirm");
    if (!message) {
      return;
    }
    // Браузер без <dialog>: подтверждение пропускаем, чтобы не потерять отправку
    if (typeof dialog.showModal !== "function") {
      return;
    }
    event.preventDefault();
    pendingForm = form;
    if (textNode) {
      textNode.textContent = message;
    }
    // У одной карточки бывает несколько действий: подпись кнопки берём
    // у нажатой кнопки/формы, иначе оставляем исходную
    var action = (submitter && submitter.getAttribute("data-confirm-action"))
      || form.getAttribute("data-confirm-action");
    if (acceptButton) {
      acceptButton.textContent = action || defaultAcceptText;
    }
    dialog.showModal();
  });
})();

/* Кнопки копирования на вкладке «Запросы»: копируют текст поля, на которое
   указывает data-copy-target, и на полторы секунды меняют значок на галочку —
   тот же приём, что у карточек «Базы знаний» (js/templates_db.js). Отдельный
   блок: выше диалог подтверждения, и при его отсутствии тот код выходит. */
(function () {
  "use strict";

  // Сколько миллисекунд кнопка показывает галочку «Скопировано»
  var COPY_MARK_TIMEOUT = 1500;

  // Подтверждение копирования — тот же значок галочки, что в «Базе знаний»
  var ICON_DONE = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5"/></svg>';

  // Запасной способ копирования: Clipboard API недоступен при работе портала по http://
  function legacyCopy(text) {
    var helper = document.createElement("textarea");
    helper.value = text;
    helper.setAttribute("readonly", "readonly");
    // Вспомогательное поле держим за пределами окна, чтобы оно не мешало пользователю
    helper.style.position = "fixed";
    helper.style.top = "-1000px";
    document.body.appendChild(helper);
    helper.select();
    var copied = false;
    try {
      copied = document.execCommand("copy");
    } catch (error) {
      copied = false;
    }
    document.body.removeChild(helper);
    if (!copied) {
      throw new Error("copy-failed");
    }
  }

  // Кладёт текст в буфер обмена: сначала штатным API, затем запасным способом
  function writeText(text) {
    if (window.isSecureContext && navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(text);
    }
    return new Promise(function (resolve, reject) {
      try {
        legacyCopy(text);
        resolve();
      } catch (error) {
        reject(error);
      }
    });
  }

  // Показывает на кнопке галочку «Скопировано» и возвращает её значок обратно
  function markCopied(button) {
    var icon = button.querySelector("svg");
    if (!icon) {
      return;
    }
    var original = icon.outerHTML;
    var title = button.getAttribute("title");
    icon.outerHTML = ICON_DONE;
    button.setAttribute("title", "Скопировано");
    window.setTimeout(function () {
      var current = button.querySelector("svg");
      if (current) {
        current.outerHTML = original;
      }
      button.setAttribute("title", title || "Скопировать текст в буфер обмена");
    }, COPY_MARK_TIMEOUT);
  }

  // Клик по кнопке с data-copy-target копирует текст поля с этим id
  document.addEventListener("click", function (event) {
    var button = event.target.closest("[data-copy-target]");
    if (!button) {
      return;
    }
    var source = document.getElementById(button.getAttribute("data-copy-target") || "");
    if (!source) {
      return;
    }
    event.preventDefault();
    writeText((source.value || "").trim()).then(
      function () {
        markCopied(button);
      },
      function () {
        window.alert("Скопировать текст не удалось: выделите его и нажмите Ctrl+C.");
      }
    );
  });
})();

/* Поля «Текст запросов для Росреестра»: высота — по содержимому, чтобы
   длинный текст переносился и читался целиком, без полосы прокрутки. Число
   строк зависит от ширины, поэтому пересчитываем и при изменении окна */
(function () {
  "use strict";

  function fitRequestTextareas() {
    var fields = document.querySelectorAll(
      ".case-field--request:not(.case-field--request-single) > textarea"
    );
    Array.prototype.forEach.call(fields, function (field) {
      field.style.height = "auto";
      // +2 — рамка поля сверху и снизу: scrollHeight её не учитывает
      field.style.height = (field.scrollHeight + 2) + "px";
    });
  }

  window.addEventListener("load", fitRequestTextareas);
  window.addEventListener("resize", fitRequestTextareas);
})();
