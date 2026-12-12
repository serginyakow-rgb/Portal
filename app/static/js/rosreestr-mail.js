/* Раздел «Ответы из Росреестра» в настройках: связка двух галок обработки
   ответов и поля «Имя другой папки».

   Вторая галка («Скачивать файл ответа в папку наследственного дела»)
   включается только вместе с первой («Привязывать ответ к делу
   автоматически»): без автопривязки архиву некуда попасть. Скрипт повторяет
   то же правило, что сервер проверяет при сохранении (MailAccountInput),
   поэтому без скрипта раздел работает как обычная форма.

   Поле имени папки нужно только варианту «Другая папка»: у «Входящих»
   имя INBOX подставляет сервер. */
(function () {
  "use strict";

  var form = document.querySelector("#mail-form form");
  if (!form) {
    return;
  }

  var autoLink = form.querySelector("[data-mail-auto-link]");
  var autoCopy = form.querySelector("[data-mail-auto-copy]");
  var folderKind = form.querySelector("[data-mail-folder-kind]");
  var folderField = form.querySelector("[data-mail-folder-field]");
  var folderInput = folderField
    ? folderField.querySelector("input[name='folder']")
    : null;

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

  // Имя папки показывается и отправляется только для «Другой папки»
  function syncFolder() {
    if (!folderKind || !folderField || !folderInput) {
      return;
    }
    var custom = folderKind.value === "custom";
    folderField.hidden = !custom;
    folderInput.disabled = !custom;
  }

  if (autoLink && autoCopy) {
    autoLink.addEventListener("change", syncCopy);
    syncCopy();
  }
  if (folderKind) {
    folderKind.addEventListener("change", syncFolder);
  }
})();
