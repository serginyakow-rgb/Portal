/* Раздел «Ответы из Росреестра» в настройках: связка галок обработки ответов,
   поле «минут» автопроверки и поля «Имя другой папки».

   Блок «Обработка ответов» (форма #mail-processing):
     — вторая галка («Скачивать файл ответа в папку наследственного дела»)
       включается только вместе с первой («Привязывать ответ к делу
       автоматически»): без автопривязки архиву некуда попасть. То же правило
       сервер проверяет при сохранении (MailProcessingInput);
     — поле «минут» доступно, только пока стоит галка «Проверять почту
       автоматически»: при снятой галке поле заблокировано и не отправляется,
       и сервер сохраняет прежний интервал;
     — нецифровые символы из поля «минут» убираются на вводе: сервер принимает
       только целое число минут (MailProcessingInput).
   Без скрипта раздел работает как обычная форма.

   Поле имени папки нужно только варианту «Другая папка»: у «Входящих»
   имя INBOX подставляет сервер. */
(function () {
  "use strict";

  var processing = document.querySelector("#mail-processing form");
  if (processing) {
    var autoLink = processing.querySelector("[data-mail-auto-link]");
    var autoCopy = processing.querySelector("[data-mail-auto-copy]");
    var autoCheck = processing.querySelector("[data-mail-auto-check]");
    var autoMinutes = processing.querySelector("[data-mail-auto-check-minutes]");

    // Вторая галка без первой не действует: снимаем и блокируем её
    function syncCopy() {
      if (!autoLink || !autoCopy) {
        return;
      }
      if (autoLink.checked) {
        autoCopy.disabled = false;
        return;
      }
      autoCopy.checked = false;
      autoCopy.disabled = true;
    }

    // Поле «минут» доступно только при отмеченной автопроверке
    function syncMinutes() {
      if (!autoCheck || !autoMinutes) {
        return;
      }
      autoMinutes.disabled = !autoCheck.checked;
    }

    // В поле «минут» остаются только цифры
    function onlyDigits() {
      var cleaned = autoMinutes.value.replace(/\D+/g, "");
      if (cleaned !== autoMinutes.value) {
        autoMinutes.value = cleaned;
      }
    }

    if (autoLink && autoCopy) {
      autoLink.addEventListener("change", syncCopy);
      syncCopy();
    }
    if (autoCheck && autoMinutes) {
      autoCheck.addEventListener("change", syncMinutes);
      autoMinutes.addEventListener("input", onlyDigits);
      syncMinutes();
    }
  }

  var form = document.querySelector("#mail-form form");
  if (form) {
    var folderKind = form.querySelector("[data-mail-folder-kind]");
    var folderField = form.querySelector("[data-mail-folder-field]");
    var folderInput = folderField
      ? folderField.querySelector("input[name='folder']")
      : null;

    // Имя папки показывается и отправляется только для «Другой папки»
    function syncFolder() {
      if (!folderKind || !folderField || !folderInput) {
        return;
      }
      var custom = folderKind.value === "custom";
      folderField.hidden = !custom;
      folderInput.disabled = !custom;
    }

    if (folderKind) {
      folderKind.addEventListener("change", syncFolder);
    }
  }
})();
