/* Индикатор отправки форм: спиннер слева от кнопки.
   Формы с data-sync-form («Проверить почту» в «Ответах из Росреестра»,
   «Выполнить импорт» в «Наследственных делах») — обычные POST-формы:
   страница перезагружается результатом (PRG), поэтому индикатор нужен
   только на время отправки. Место под спиннер зарезервировано в разметке
   (.sync-loader, visibility: hidden), так что его появление не сдвигает
   кнопки. Без скрипта формы работают как раньше. */
(function () {
  "use strict";

  // Страховка: отменённая браузером отправка (Escape) не даёт ни pageshow,
  // ни новой страницы — через две минуты индикатор гаснет сам
  var RESET_MS = 120000;

  var forms = document.querySelectorAll("[data-sync-form]");
  if (!forms.length) {
    return;
  }

  var pending = [];

  function hide(item) {
    item.sending = false;
    if (item.resetTimer !== null) {
      window.clearTimeout(item.resetTimer);
      item.resetTimer = null;
    }
    if (item.loader) {
      item.loader.classList.remove("is-visible");
    }
    item.form.removeAttribute("aria-busy");
  }

  function hideAll() {
    var i;
    for (i = 0; i < pending.length; i += 1) {
      hide(pending[i]);
    }
  }

  function setup(form) {
    var item = {
      form: form,
      loader: form.querySelector("[data-sync-loader]"),
      sending: false,
      resetTimer: null
    };

    form.addEventListener("submit", function (event) {
      // Второе нажатие, пока браузер отправляет форму, пропускаем: иначе
      // запрос ушёл бы дважды
      if (item.sending) {
        event.preventDefault();
        return;
      }
      item.sending = true;
      if (item.loader) {
        item.loader.classList.add("is-visible");
      }
      form.setAttribute("aria-busy", "true");
      item.resetTimer = window.setTimeout(function () {
        hide(item);
      }, RESET_MS);
    });

    pending.push(item);
  }

  var i;
  for (i = 0; i < forms.length; i += 1) {
    setup(forms[i]);
  }

  // Возврат кнопкой «Назад»: браузер может восстановить страницу из кеша
  // с уже видимым спиннером и взведённым флагом
  window.addEventListener("pageshow", function (event) {
    if (event.persisted) {
      hideAll();
    }
  });
})();
