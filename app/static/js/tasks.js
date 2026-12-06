/* Модуль «Задачи»: перетаскивание карточек между столбцами доски и на кнопку
   «Корзина» (бросок убирает карточку в корзину без подтверждения), модальные
   окна создания и правки карточки, подтверждение удаления и перерисовка
   чек-листа при смене типа карточки.
   Скрипт подключается на доске (tasks/index.html) и в форме карточки
   (tasks/form.html); без него обе страницы работают как обычные формы. */
(function () {
  "use strict";

  // Адрес переноса карточки: /tasks/move/{id}, тело — {status, position}
  var MOVE_URL = "/tasks/move/";

  // Сколько ждём ответа сервера на перенос, миллисекунды
  var MOVE_TIMEOUT = 8000;

  // Сколько миллисекунд после перетаскивания щелчок по карточке не открывает
  // окно правки: отпускание кнопки мыши не должно считаться щелчком
  var CLICK_AFTER_DRAG = 250;

  function toArray(collection) {
    return Array.prototype.slice.call(collection);
  }

  // closest() есть только у элементов: клик по текстовому узлу не должен падать
  function closestElement(node, selector) {
    return node && node.nodeType === 1 && node.closest ? node.closest(selector) : null;
  }

  /* ── Доска: перетаскивание карточек ────────────────────────────────────── */

  var board = document.querySelector("[data-board]");
  var draggedCard = null;

  // Когда закончилось последнее перетаскивание: по этой отметке обработчик
  // щелчка отличает его от отпускания мыши после переноса
  var dragEndedAt = 0;

  // Карточки столбца в порядке отображения
  function columnCards(column) {
    return toArray(column.querySelectorAll(".board__card"));
  }

  // Пересчитывает счётчик столбца и позиции карточек по их месту в DOM:
  // сервис нумерует позиции подряд (0..n-1), поэтому после переноса
  // достаточно перечитать порядок элементов
  function refreshBoard() {
    toArray(document.querySelectorAll("[data-board-column]")).forEach(function (column) {
      var cards = columnCards(column);
      var counter = column.querySelector(".board__count");
      if (counter) {
        counter.textContent = String(cards.length);
      }
      // Подсказка «Карточек нет» показывается только у пустого столбца
      var empty = column.querySelector("[data-board-empty]");
      if (empty) {
        empty.hidden = cards.length > 0;
      }
      cards.forEach(function (card, index) {
        card.setAttribute("data-task-position", String(index));
      });
    });
  }

  // Индекс вставки по вертикали курсора: перед первой карточкой, чья середина
  // ниже курсора; если такой нет — в конец столбца. Перетаскиваемая карточка
  // в расчёт не входит, иначе позиция съезжала бы на единицу
  // Сортирует карточки столбца по сроку по возрастанию — так же, как их
  // отдаёт list_board: карточки без срока уходят в конец, при одинаковых
  // сроках сохраняется прежний порядок (место, куда карточку бросили).
  // Нужна после переноса между столбцами: сервер ставит карточку на место
  // по сроку, и доска не должна показывать другой порядок до перезагрузки
  function sortColumn(column) {
    var container = column.querySelector("[data-board-cards]");
    if (!container) {
      return;
    }
    var cards = columnCards(column);
    // Порядок до сортировки: вторичный ключ при одинаковых сроках
    var order = cards.slice();
    cards.sort(function (left, right) {
      var leftDue = left.getAttribute("data-task-due") || "";
      var rightDue = right.getAttribute("data-task-due") || "";
      if (leftDue !== rightDue) {
        // Срок лежит в data-task-due как ГГГГ-ММ-ДД: строки сравнимы напрямую
        if (!leftDue) {
          return 1;
        }
        if (!rightDue) {
          return -1;
        }
        return leftDue < rightDue ? -1 : 1;
      }
      return order.indexOf(left) - order.indexOf(right);
    });
    // appendChild переносит существующие узлы: клонировать карточки не нужно
    cards.forEach(function (card) {
      container.appendChild(card);
    });
  }

  function dropIndex(column, clientY) {
    var cards = columnCards(column).filter(function (card) {
      return card !== draggedCard;
    });
    for (var index = 0; index < cards.length; index += 1) {
      var rect = cards[index].getBoundingClientRect();
      if (clientY < rect.top + rect.height / 2) {
        return index;
      }
    }
    return cards.length;
  }

  // Обновляет исполнителя карточки по ответу сервера: если карточку без
  // исполнителя вытащили из «На очереди», им становится авторизованный
  // сотрудник, и без этого имя менялось бы только после перезагрузки страницы.
  // Вместе с именем правится снимок полей в data-task: окно «Редактирование
  // карточки» заполняет поле «Выполняет» именно из него, и со старым снимком
  // оно показывало «Не выбран», хотя исполнитель в БД уже есть
  function applyAssignee(card, data) {
    var label = card.querySelector("[data-task-assignee]");
    if (label) {
      label.textContent = data.assignee_name || "Без исполнителя";
    }
    // assignee_id приходит в ответе всегда: null — исполнителя у карточки нет
    if (data.assignee_id === undefined) {
      return;
    }
    var payload;
    try {
      payload = JSON.parse(card.getAttribute("data-task") || "");
    } catch (error) {
      return;
    }
    if (!payload || typeof payload !== "object") {
      return;
    }
    payload.assignee_id = typeof data.assignee_id === "number" ? data.assignee_id : null;
    card.setAttribute("data-task", JSON.stringify(payload));
  }

  // Полоса прогресса в карточке: ширина заливки в процентах и её цвет.
  // Значение и цвет берём из ответа сервера, чтобы после переноса полоса
  // не расходилась с БД до перезагрузки страницы; процент считает
  // service.task_progress. Атрибуты, а не style: оформление в CSS
  function applyProgress(card, data) {
    var fill = card.querySelector(".card__progress-fill");
    if (!fill) {
      return;
    }
    var progress = typeof data.progress === "number" ? data.progress : 0;
    fill.setAttribute("width", progress + "%");
    fill.setAttribute("fill", data.assignee_color || "none");
  }

  // Обновляет метку «Задачи» в левом меню по ответу сервера. Перетаскивание
  // меняет её числа — карточка сменила столбец, а при выходе из «На очереди»
  // получила ещё и исполнителя, — а страница при этом не перезагружается.
  // Текст и подсказка повторяют разметку base.html («X | Y» и расшифровку
  // в title): сервер отдаёт только числа, оформление остаётся в одном месте.
  // Значок «срок истекает» рисует шаблон (base.html); здесь он только
  // показывается или прячется: перенос в «Готово» снимает предупреждение,
  // возврат в работу — снова включает.
  function applyMenuBadge(data) {
    var badge = document.querySelector("[data-menu-badge]");
    var due = document.querySelector("[data-menu-badge-due]");
    if (
      !badge ||
      typeof data.menu_unassigned !== "number" ||
      typeof data.menu_mine !== "number"
    ) {
      return;
    }
    var unassigned = String(data.menu_unassigned);
    var mine = String(data.menu_mine);
    badge.textContent = unassigned + " | " + mine;
    badge.setAttribute(
      "title",
      "Не распределено: " + unassigned + " · Мои на очереди и в работе: " + mine
    );
    if (due && typeof data.menu_due_soon === "number") {
      if (data.menu_due_soon > 0) {
        due.removeAttribute("hidden");
      } else {
        due.setAttribute("hidden", "");
      }
    }
  }

  // Обновляет окно «Задачи по сотрудникам» по ответу сервера. Окно рендерит
  // шаблон при загрузке страницы, поэтому после перетаскивания в «Готово»
  // (этот столбец в загрузку не входит) цифра и полоса оставались бы
  // прежними до перезагрузки. Числа приходят готовыми в assignee_counts,
  // шкалу полосы строим так же, как шаблон: доля от самого загруженного
  // сотрудника, целые проценты. Окна нет у роли «Сотрудник» — тогда panel
  // не найдена и обновлять нечего.
  function applyAssignees(data) {
    var panel = document.querySelector("[data-assignees]");
    var counts = data.assignee_counts;
    if (!panel || !counts || typeof counts !== "object") {
      return;
    }
    var items = toArray(panel.querySelectorAll("[data-assignee-id]"));
    var max = 0;
    items.forEach(function (item) {
      var count = counts[item.getAttribute("data-assignee-id")];
      if (typeof count === "number" && count > max) {
        max = count;
      }
    });
    items.forEach(function (item) {
      var count = counts[item.getAttribute("data-assignee-id")];
      count = typeof count === "number" ? count : 0;
      var label = item.querySelector("[data-assignee-count]");
      if (label) {
        label.textContent = String(count);
      }
      var fill = item.querySelector("[data-assignee-fill]");
      if (fill) {
        fill.setAttribute("width", (max ? Math.floor((count * 100) / max) : 0) + "%");
      }
    });
  }

  // Переносит карточку в выбранный столбец и отправляет позицию на сервер
  function moveCard(card, column, clientY) {
    var container = column.querySelector("[data-board-cards]");
    if (!container) {
      return;
    }
    var status = column.getAttribute("data-status") || "";
    // Столбец, откуда карточку вытащили: при смене столбца целевой столбец
    // пересортировывается по сроку — так же, как его отдаёт сервер
    var previousStatus = card.getAttribute("data-task-status") || "";
    var index = dropIndex(column, clientY);
    var reference = toArray(container.querySelectorAll(".board__card")).filter(function (item) {
      return item !== card;
    })[index] || null;

    container.insertBefore(card, reference);
    card.setAttribute("data-task-status", status);
    if (status !== previousStatus) {
      sortColumn(column);
    }
    refreshBoard();
    // Позиция для сервера — фактическое место карточки после сортировки
    var placed = columnCards(column).indexOf(card);
    persistMove(card, status, placed < 0 ? index : placed);
  }

  // Отправляет перенос на сервер. В ответе приходит исполнитель карточки:
  // если он был пуст и карточку вытащили из «На очереди», им становится
  // авторизованный сотрудник, и имя в строке карточки обновляется без
  // перезагрузки. Там же — числа метки «Задачи» в левом меню (menu_unassigned,
  // menu_mine): перенос их меняет, поэтому метку переписываем сразу.
  // Числа окна «Задачи по сотрудникам» (assignee_counts) обновляются по той же
  // причине: «Готово» в загрузку не входит, и перенос туда меняет цифру.
  // При ошибке доска перезагружается — иначе карточка осталась бы не там,
  // где её видит сервер, и следующий перенос затёр бы чужие позиции
  function persistMove(card, status, position) {
    var taskId = card.getAttribute("data-task-id") || "";
    if (!taskId || typeof window.fetch !== "function") {
      window.location.reload();
      return;
    }
    var controller = typeof window.AbortController === "function" ? new window.AbortController() : null;
    var timer = controller
      ? window.setTimeout(function () {
          controller.abort();
        }, MOVE_TIMEOUT)
      : null;

    window
      .fetch(MOVE_URL + encodeURIComponent(taskId), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: status, position: position }),
        signal: controller ? controller.signal : undefined,
        credentials: "same-origin"
      })
      .then(function (response) {
        if (!response.ok) {
          throw new Error("move-failed-" + response.status);
        }
        // Ошибка разбора ответа тоже приведёт к перезагрузке доски
        return response.json();
      })
      .then(function (data) {
        if (data) {
          applyAssignee(card, data);
          applyProgress(card, data);
          applyMenuBadge(data);
          applyAssignees(data);
          // Версия доски после переноса: карточка уже стоит на новом месте
          // (её поставил сам браузер), поэтому запоминаем версию — иначе
          // ближайший опрос счёл бы разметку устаревшей и зря перезапросил
          // бы столбцы после каждого перетаскивания
          if (syncHandle && typeof data.version === "string" && data.version) {
            syncHandle.setVersion(data.version);
          }
        }
      })
      .catch(function () {
        window.location.reload();
      })
      .then(function () {
        if (timer) {
          window.clearTimeout(timer);
        }
      });
  }

  if (board) {
    // Начало перетаскивания: запоминаем карточку и кладём id в dataTransfer —
    // без данных Firefox не начинает drag
    board.addEventListener("dragstart", function (event) {
      var card = closestElement(event.target, ".board__card");
      if (!card) {
        return;
      }
      draggedCard = card;
      card.classList.add("is-dragging");
      if (event.dataTransfer) {
        event.dataTransfer.effectAllowed = "move";
        event.dataTransfer.setData("text/plain", card.getAttribute("data-task-id") || "");
      }
    });

    // Конец перетаскивания (в том числе отменённого по Escape): снимаем подсветку
    board.addEventListener("dragend", function (event) {
      var card = closestElement(event.target, ".board__card");
      if (card) {
        card.classList.remove("is-dragging");
      }
      draggedCard = null;
      dragEndedAt = Date.now();
      toArray(board.querySelectorAll("[data-board-cards]")).forEach(function (container) {
        container.classList.remove("is-over");
      });
      // Подсветка кнопки «Корзина» гаснет и при отменённом перетаскивании
      setTrashOver(false);
    });

    // Разрешаем бросок только над приёмником столбца: без preventDefault
    // браузер считает элемент недопустимой целью и событие drop не приходит
    board.addEventListener("dragover", function (event) {
      if (!draggedCard) {
        return;
      }
      var container = closestElement(event.target, "[data-board-cards]");
      if (!container) {
        return;
      }
      event.preventDefault();
      if (event.dataTransfer) {
        event.dataTransfer.dropEffect = "move";
      }
      container.classList.add("is-over");
    });

    // Подсветку снимаем только при выходе за пределы приёмника, а не при
    // переходе курсора на карточку внутри него
    board.addEventListener("dragleave", function (event) {
      var container = closestElement(event.target, "[data-board-cards]");
      if (!container) {
        return;
      }
      if (event.relatedTarget && container.contains(event.relatedTarget)) {
        return;
      }
      container.classList.remove("is-over");
    });

    board.addEventListener("drop", function (event) {
      var card = draggedCard;
      var column = closestElement(event.target, "[data-board-column]");
      draggedCard = null;
      toArray(board.querySelectorAll("[data-board-cards]")).forEach(function (container) {
        container.classList.remove("is-over");
      });
      if (!card) {
        return;
      }
      card.classList.remove("is-dragging");
      if (!column) {
        return;
      }
      event.preventDefault();
      moveCard(card, column, event.clientY);
    });
  }

  /* ── Корзина как приёмник перетаскивания ───────────────────────────────── */

  // Кнопка «Корзина» в шапке раздела (data-trash-drop): бросок карточки на неё
  // убирает карточку в корзину без подтверждения — вернуть её можно со
  // страницы корзины. Кнопка стоит вне [data-board], поэтому обработчики
  // перетаскивания у неё свои: события доски сюда не всплывают
  var trashDrop = document.querySelector("[data-trash-drop]");

  // Возвращает опрос доски (sync.js, блок «Синхронизация» ниже): после удаления
  // числа метки «Задачи» и окна «Задачи по сотрудникам» нужно переписать сразу,
  // не дожидаясь следующего тика
  var syncHandle = null;

  // Подсветка кнопки, пока карточку держат над ней: класс is-over тот же, что
  // подсвечивает столбцы доски
  function setTrashOver(flag) {
    if (trashDrop) {
      trashDrop.classList.toggle("is-over", flag);
    }
  }

  // Убирает карточку в корзину: POST на адрес из data-task-delete-url. Сервер
  // отвечает перенаправлением на /tasks/?deleted=1 (303), fetch идёт по нему
  // сам — поэтому успех узнаём по конечному адресу с deleted=1. Карточку
  // снимаем сразу, счётчики столбцов пересчитывает refreshBoard, а числа
  // в меню приходят следующим опросом (syncHandle.poll ниже).
  // Подтверждения нет: удаление обратимо, карточка ждёт в корзине
  function archiveCard(card) {
    var url = card.getAttribute("data-task-delete-url") || "";
    if (!url) {
      return;
    }
    if (typeof window.fetch !== "function") {
      // Скрипт без fetch — обычная отправка формы: страница перезагрузится,
      // но карточка всё равно уйдёт в корзину
      var fallback = document.createElement("form");
      fallback.method = "post";
      fallback.action = url;
      document.body.appendChild(fallback);
      fallback.submit();
      return;
    }
    var controller = typeof window.AbortController === "function" ? new window.AbortController() : null;
    var timer = controller
      ? window.setTimeout(function () {
          controller.abort();
        }, MOVE_TIMEOUT)
      : null;

    window
      .fetch(url, {
        method: "POST",
        credentials: "same-origin",
        cache: "no-store",
        signal: controller ? controller.signal : undefined
      })
      .then(function (response) {
        // Ошибка, «карточка не найдена» или истёкшая сессия — повод показать
        // доску как её видит сервер, а не угадывать состояние
        if (!response.ok || response.url.indexOf("deleted=1") === -1) {
          throw new Error("delete-failed-" + response.status);
        }
      })
      .then(function () {
        card.remove();
        refreshBoard();
        if (syncHandle) {
          syncHandle.poll();
        }
      })
      .catch(function () {
        window.location.reload();
      })
      .then(function () {
        if (timer) {
          window.clearTimeout(timer);
        }
      });
  }

  if (board && trashDrop) {
    // Разрешаем бросок над кнопкой: без preventDefault браузер считает ссылку
    // недопустимой целью и событие drop не приходит
    ["dragenter", "dragover"].forEach(function (name) {
      trashDrop.addEventListener(name, function (event) {
        if (!draggedCard) {
          return;
        }
        event.preventDefault();
        if (event.dataTransfer) {
          event.dataTransfer.dropEffect = "move";
        }
        setTrashOver(true);
      });
    });

    // Подсветку снимаем только при выходе за пределы кнопки, а не при
    // переходе курсора на её значок внутри
    trashDrop.addEventListener("dragleave", function (event) {
      if (event.relatedTarget && trashDrop.contains(event.relatedTarget)) {
        return;
      }
      setTrashOver(false);
    });

    // Бросок: карточка уходит в корзину без подтверждения. preventDefault
    // отменяет переход по ссылке /tasks/trash, который браузер иначе сделал бы
    // сам после drop
    trashDrop.addEventListener("drop", function (event) {
      var card = draggedCard;
      draggedCard = null;
      dragEndedAt = Date.now();
      setTrashOver(false);
      if (!card) {
        return;
      }
      event.preventDefault();
      card.classList.remove("is-dragging");
      archiveCard(card);
    });
  }

  /* ── Фильтры доски ─────────────────────────────────────────────────────── */

  // Фильтр применяется без кнопки «Обновить»: смена исполнителя — сразу,
  // поиск — при выходе из поля (Tab, клик мимо) и по Enter. Если строку не
  // меняли, лишней перезагрузки нет. Кнопка остаётся для браузера без
  // скрипта: сервер обрабатывает ту же GET-форму.
  var filterForm = document.querySelector(".tasks-filter");
  var assigneeSelect = filterForm ? filterForm.querySelector('select[name="assignee"]') : null;
  var searchField = filterForm ? filterForm.querySelector('input[name="q"]') : null;

  // Строка, которая сейчас показана на доске: с ней сравниваем поле при выходе
  var shownQuery = searchField ? searchField.value.trim() : "";

  // Отправка одна на страницу: повторный вызов (blur после Enter) игнорируется
  var filtersSent = false;

  function applyFilters() {
    if (!filterForm || filtersSent) {
      return;
    }
    filtersSent = true;
    filterForm.submit();
  }

  if (assigneeSelect) {
    assigneeSelect.addEventListener("change", applyFilters);
  }

  if (searchField) {
    // Enter: перехватываем отправку сами, чтобы blur после неё не отправил
    // форму второй раз. isComposing — Enter завершает ввод через IME, тогда
    // искать ещё рано
    searchField.addEventListener("keydown", function (event) {
      if (event.key === "Enter" && !event.isComposing) {
        event.preventDefault();
        applyFilters();
      }
    });

    searchField.addEventListener("focusout", function (event) {
      if (searchField.value.trim() === shownQuery) {
        return;
      }
      // Ушли на ссылку «Сброс»: она сама показывает все карточки, наша
      // перезагрузка с поиском отменила бы этот переход
      var next = event.relatedTarget;
      if (next && typeof next.closest === "function" && next.closest("a")) {
        return;
      }
      applyFilters();
    });
  }

  /* ── Модальные окна карточки: создание и правка ───────────────────────── */

  // Открывает <dialog> и ставит фокус в первое поле. Возвращает false, если
  // браузер не умеет showModal(): тогда ссылка сработает как обычная и
  // откроет страницу /tasks/create или /tasks/update/{id}
  function openModal(dialog) {
    if (typeof dialog.showModal !== "function") {
      return false;
    }
    dialog.showModal();
    var firstField = dialog.querySelector("input:not([type=hidden]), select, textarea");
    if (!firstField) {
      // Окно без полей ввода (список контактов справочника): фокус — на первом
      // пункте списка, чтобы контакт можно было выбрать с клавиатуры
      firstField = dialog.querySelector("[data-contact-name]");
    }
    if (firstField) {
      firstField.focus();
    }
    return true;
  }

  // Значение поля «Контакт» для выбранного в справочнике контакта: имя
  // и телефон через запятую — так их видно в узком поле и на карточке.
  // Пустой телефон (в справочнике он необязателен) оставляет только имя.
  function contactValue(name, phone) {
    var contactName = (name || "").trim();
    var contactPhone = (phone || "").trim();
    if (contactName && contactPhone) {
      return contactName + ", " + contactPhone;
    }
    return contactName || contactPhone;
  }

  // Поля окна правки ищутся по именам и data-хукам: разметка — те же части,
  // что у окна создания (_form_fields_main.html и _form_fields_extra.html),
  // поэтому список полей в JavaScript не повторяется
  function updateFields(form) {
    return {
      cardType: form.querySelector("[data-task-type]"),
      title: form.querySelector('[name="title"]'),
      contact: form.querySelector('[name="contact"]'),
      dueDate: form.querySelector('[name="due_date"]'),
      description: form.querySelector('[name="description"]'),
      assignee: form.querySelector('[name="assignee_id"]'),
      checklist: form.querySelector("[data-task-checklist]"),
      remove: form.querySelector("[data-task-remove]")
    };
  }

  // Значение списка ставится, только если такой пункт в нём есть: иначе
  // браузер оставил бы список без выбранного значения
  function setSelect(select, value) {
    if (!select || !value) {
      return;
    }
    var found = toArray(select.options).some(function (option) {
      return option.value === value;
    });
    if (found) {
      select.value = value;
    }
  }

  // Блок «Добавить в Google календарь» окна правки и его место в разметке.
  // .gcal в styles.css задаёт display: grid, поэтому атрибут hidden блок
  // не скрывает: у карточки со сроком он убирается из разметки и возвращается
  // на прежнее место (окно правки одно на всю доску, .field--due из DOM
  // не исчезает — sync.js перерисовывает только доску)
  var editGcalBlock = document.querySelector("#task-edit-modal .gcal");
  var editGcalPlace = editGcalBlock ? editGcalBlock.parentNode : null;

  // Блок нужен только карточке без срока — он тот же, что в окне «Новая
  // карточка». Отметка и время при показе сбрасываются: каждое открытие окна
  // начинается с пустого чекбокса и времени по умолчанию (09:00)
  function toggleEditGcal(hasDueDate) {
    if (!editGcalBlock || !editGcalPlace) {
      return;
    }
    if (hasDueDate) {
      if (editGcalBlock.parentNode) {
        editGcalPlace.removeChild(editGcalBlock);
      }
      return;
    }
    if (!editGcalBlock.parentNode) {
      editGcalPlace.appendChild(editGcalBlock);
    }
    var check = editGcalBlock.querySelector('[name="GoogCal"]');
    var time = editGcalBlock.querySelector('[name="GoogCalTime"]');
    if (check) {
      check.checked = false;
    }
    if (time) {
      time.value = time.defaultValue;
    }
  }

  // Заполняет окно правки значениями карточки: JSON лежит в data-task ссылки
  // «Редактировать», адреса сохранения и удаления — рядом (data-task-form,
  // data-task-delete-url). Возвращает false, если данных нет: тогда ссылка
  // открывает страницу правки как обычно
  function fillEditDialog(dialog, opener) {
    var form = dialog.querySelector("form");
    if (!form) {
      return false;
    }
    var payload;
    try {
      payload = JSON.parse(opener.getAttribute("data-task") || "");
    } catch (error) {
      return false;
    }
    if (!payload || typeof payload !== "object") {
      return false;
    }

    form.setAttribute("action", opener.getAttribute("data-task-form") || "");
    var fields = updateFields(form);
    setSelect(fields.cardType, payload.card_type || "");
    if (fields.title) {
      fields.title.value = payload.title || "";
    }
    if (fields.contact) {
      fields.contact.value = payload.contact || "";
    }
    if (fields.dueDate) {
      fields.dueDate.value = payload.due_date || "";
    }
    // Карточка без срока: у «Срока» появляются поля Google Календаря — по ним
    // кнопка «Сохранить изменения» создаст событие, как «Добавить карточку».
    // У карточки со сроком блока нет: событие уже могло быть создано
    toggleEditGcal(Boolean((payload.due_date || "").trim()));
    if (fields.description) {
      fields.description.value = payload.description || "";
    }
    if (fields.assignee) {
      // Пустое значение — пункт «Не выбран», он есть в списке всегда
      fields.assignee.value = payload.assignee_id ? String(payload.assignee_id) : "";
    }
    if (fields.remove) {
      fields.remove.setAttribute(
        "data-task-remove",
        opener.getAttribute("data-task-delete-url") || ""
      );
    }
    // Чек-лист перерисовывается под тип карточки: отметки приходят из JSON
    if (fields.checklist) {
      var sets = checklistSets(fields.checklist);
      renderChecklist(fields.checklist, sets[payload.card_type] || [], payload.checklist || {});
    }
    return true;
  }

  // Окно «Просмотр карточки» корзины: поля те же, что у окна правки (общие
  // части _form_fields_main.html и _form_fields_extra.html), поэтому значения
  // раскладываются теми же помощниками. Отличие одно — окно только для
  // просмотра: после заполнения все поля отключаются (disabled), сохранять
  // из него нечего. Кнопки окна отправляют форму в /tasks/restore/{id}
  // и /tasks/purge/{id}: адреса приходят от нажатой карточки
  // (data-task-restore и data-task-purge)
  function fillViewDialog(dialog, opener) {
    var payload;
    try {
      payload = JSON.parse(opener.getAttribute("data-task") || "");
    } catch (error) {
      return false;
    }
    if (!payload || typeof payload !== "object") {
      return false;
    }

    var form = dialog.querySelector("form");
    if (form) {
      form.setAttribute("action", opener.getAttribute("data-task-restore") || "");
    }
    // «Удалить карточку навсегда» — кнопка с formaction: обработчик submit
    // подменяет адрес формы после подтверждения, как у страницы правки
    var purgeButton = dialog.querySelector("[data-task-view-purge]");
    if (purgeButton) {
      purgeButton.setAttribute("formaction", opener.getAttribute("data-task-purge") || "");
      purgeButton.setAttribute(
        "data-confirm",
        payload.title
          ? "Удалить карточку «" + payload.title + "» навсегда?"
          : "Удалить карточку навсегда?"
      );
    }

    var fields = updateFields(dialog);
    setSelect(fields.cardType, payload.card_type || "");
    if (fields.title) {
      fields.title.value = payload.title || "";
    }
    if (fields.contact) {
      fields.contact.value = payload.contact || "";
    }
    if (fields.dueDate) {
      fields.dueDate.value = payload.due_date || "";
    }
    if (fields.description) {
      fields.description.value = payload.description || "";
    }
    if (fields.assignee) {
      fields.assignee.value = payload.assignee_id ? String(payload.assignee_id) : "";
    }
    // Чек-лист перерисовывается под тип карточки: отметки приходят из JSON
    if (fields.checklist) {
      var sets = checklistSets(fields.checklist);
      renderChecklist(fields.checklist, sets[payload.card_type] || [], payload.checklist || {});
    }
    // Когда карточка удалена — подпись рядом с заголовком окна
    var deletedHint = dialog.querySelector("[data-task-view-deleted]");
    if (deletedHint) {
      deletedHint.textContent = payload.deleted_at ? "Удалена: " + payload.deleted_at : "";
    }

    // Только просмотр: поля отключаются целиком, их вид задаёт styles.css
    // (.modal--view …:disabled). Кнопки окна остаются рабочими
    toArray(dialog.querySelectorAll("input, select, textarea")).forEach(function (field) {
      field.disabled = true;
    });
    return true;
  }

  // Открывает окно просмотра и ставит фокус на первую кнопку: все поля в нём
  // отключены, поэтому openModal() фокус в поле поставить не может
  function openViewDialog(card) {
    var dialog = document.getElementById("task-view-modal");
    if (!dialog || !fillViewDialog(dialog, card) || !openModal(dialog)) {
      return false;
    }
    var firstButton = dialog.querySelector("[data-task-view-restore]");
    if (firstButton) {
      firstButton.focus();
    }
    return true;
  }

  document.addEventListener("click", function (event) {
    // Кнопка «Новая карточка» — ссылка на /tasks/create, скрипт её перехватывает
    var opener = closestElement(event.target, "[data-modal-open]");
    if (opener) {
      var modalId = opener.getAttribute("data-modal-open") || "";
      var dialog = modalId ? document.getElementById(modalId) : null;
      if (dialog && openModal(dialog)) {
        // Кнопка справа от поля «Контакт» передаёт id поля окна, в которое
        // вернётся выбранный контакт: окно выбора одно на страницу
        var contactsTarget = opener.getAttribute("data-contacts-target");
        if (contactsTarget) {
          dialog.setAttribute("data-contacts-target", contactsTarget);
        }
        event.preventDefault();
      }
      return;
    }

    // Выбор контакта в окне справочника: имя и телефон уходят в поле
    // «Контакт» (data-contacts-target задал открыватель), окно закрывается,
    // фокус возвращается в поле — можно сразу продолжить заполнение карточки
    var contactPick = closestElement(event.target, "[data-contact-name]");
    if (contactPick) {
      var pickerDialog = contactPick.closest("dialog");
      var pickerTarget = pickerDialog
        ? pickerDialog.getAttribute("data-contacts-target") || ""
        : "";
      var contactField = pickerTarget ? document.getElementById(pickerTarget) : null;
      if (contactField) {
        contactField.value = contactValue(
          contactPick.getAttribute("data-contact-name"),
          contactPick.getAttribute("data-contact-phone")
        );
      }
      if (pickerDialog) {
        pickerDialog.close();
      }
      if (contactField) {
        contactField.focus();
      }
      return;
    }

    // Отпускание мыши после броска на «Корзину» — не щелчок по ссылке:
    // иначе браузер открыл бы страницу корзины сразу после удаления
    if (
      closestElement(event.target, "[data-trash-drop]") &&
      Date.now() - dragEndedAt < CLICK_AFTER_DRAG
    ) {
      event.preventDefault();
      return;
    }

    // Щелчок по карточке корзины открывает окно «Просмотр карточки».
    // Кнопки возврата и удаления внутри карточки работают сами по себе:
    // щелчок по форме, кнопке или ссылке окно не открывает
    var viewOpener = closestElement(event.target, "[data-task-view]");
    if (viewOpener) {
      if (closestElement(event.target, "button, a, form")) {
        return;
      }
      if (openViewDialog(viewOpener)) {
        event.preventDefault();
      }
      return;
    }

    // Щелчок по карточке открывает окно «Редактирование карточки», а не
    // страницу /tasks/update/{id}: окно одно на всю доску, значения берутся
    // у самой карточки (data-task)
    var editOpener = closestElement(event.target, "[data-task-edit]");
    if (editOpener) {
      // Отпускание мыши после переноса — не щелчок: окно не открываем
      if (Date.now() - dragEndedAt < CLICK_AFTER_DRAG) {
        return;
      }
      var editDialog = document.getElementById("task-edit-modal");
      if (editDialog && fillEditDialog(editDialog, editOpener) && openModal(editDialog)) {
        event.preventDefault();
      }
      return;
    }

    // Кнопки «Закрыть» и «Отмена» внутри окна
    var closer = closestElement(event.target, "[data-modal-close]");
    if (closer) {
      var ownDialog = closer.closest("dialog");
      if (ownDialog) {
        ownDialog.close();
      }
      return;
    }

    // Клик по затемнённой подложке: цель совпадает с самим окном
    if (closestElement(event.target, "dialog.modal") === event.target) {
      event.target.close();
    }
  });

  // Карточку можно открыть и с клавиатуры: Enter или пробел на карточке
  // (role="button" tabindex="0"). На доске это окно «Редактирование карточки»
  // (tasks/index.html), в корзине — окно «Просмотр карточки» (tasks/trash.html)
  document.addEventListener("keydown", function (event) {
    if (event.key !== "Enter" && event.key !== " ") {
      return;
    }
    // Enter на кнопке внутри карточки — обычное нажатие кнопки, окно не нужно
    if (closestElement(event.target, "button, a")) {
      return;
    }
    var card = closestElement(event.target, "[data-task-edit]");
    if (card) {
      var dialog = document.getElementById("task-edit-modal");
      if (dialog && fillEditDialog(dialog, card) && openModal(dialog)) {
        event.preventDefault();
      }
      return;
    }
    var trashCard = closestElement(event.target, "[data-task-view]");
    if (trashCard && openViewDialog(trashCard)) {
      event.preventDefault();
    }
  });


  /* ── Чек-лист карточки ────────────────────────────────────────────────── */

  // Наборы пунктов приходят из шаблонов карточек («Настройки» → «Шаблоны
  // карточек для раздела «Задачи»») через атрибут data-task-checklists:
  // список пунктов в JavaScript не дублируется
  function checklistSets(container) {
    var raw = container.getAttribute("data-task-checklists") || "{}";
    try {
      var sets = JSON.parse(raw);
      return sets && typeof sets === "object" ? sets : {};
    } catch (error) {
      return {};
    }
  }

  // Отмеченные сейчас пункты — их сохраняем при смене типа карточки
  function checkedItems(container) {
    var checked = {};
    toArray(container.querySelectorAll('input[type="checkbox"]')).forEach(function (box) {
      if (box.checked) {
        checked[box.value] = true;
      }
    });
    return checked;
  }

  // Перерисовывает пункты под выбранный тип (id шаблона карточки). Отметки,
  // которых нет в новом наборе, отбрасываются — так же поступает маршрут
  // (routes.py: _keep_checklist) при сохранении карточки
  function renderChecklist(container, items, checked) {
    container.textContent = "";
    if (!items || items.length === 0) {
      var hint = document.createElement("span");
      hint.className = "panel__hint";
      hint.textContent = "У этого типа карточки чек-листа нет";
      container.appendChild(hint);
      return;
    }
    items.forEach(function (item) {
      var label = document.createElement("label");
      label.className = "checklist__item";

      var box = document.createElement("input");
      box.type = "checkbox";
      box.name = "checklist";
      box.value = item;
      box.checked = Boolean(checked[item]);

      var text = document.createElement("span");
      text.textContent = item;

      label.appendChild(box);
      label.appendChild(text);
      container.appendChild(label);
    });
  }

  // Смена типа карточки перерисовывает чек-лист её формы
  function bindChecklist(select) {
    var form = select.form || select.closest("form");
    var container = form ? form.querySelector("[data-task-checklist]") : null;
    if (!container) {
      return;
    }
    var sets = checklistSets(container);
    select.addEventListener("change", function () {
      renderChecklist(container, sets[select.value] || [], checkedItems(container));
    });
  }

  toArray(document.querySelectorAll("[data-task-type]")).forEach(bindChecklist);

  /* ── Подтверждение удаления ───────────────────────────────────────────── */

  // Своё окно вместо window.confirm(): у системного окна сверху печатается
  // служебная строка «Подтвердите действие на сайте 127.0.0.1». Приём тот же,
  // что в js/templates_db.js, но модуль «Задачи» от него не зависит.
  var confirmDialog = null;
  var confirmText = null;
  // Действие, которое выполняется после подтверждения: отправку формы или
  // удаление из окна правки описывает тот, кто спрашивает подтверждение
  var confirmAction = null;

  function closeConfirm(accept) {
    var action = confirmAction;
    confirmAction = null;
    if (confirmDialog) {
      confirmDialog.close();
    }
    // Ожидаемое действие отправляет форму напрямую (form.submit()), минуя
    // обработчик submit — окно не открывается второй раз
    if (accept && action) {
      action();
    }
  }

  // Окно создаётся при первом обращении и дальше переиспользуется
  function ensureConfirmDialog() {
    if (confirmDialog) {
      return confirmDialog;
    }
    confirmDialog = document.createElement("dialog");
    confirmDialog.className = "modal modal--confirm";
    confirmDialog.setAttribute("aria-label", "Подтверждение действия");

    confirmText = document.createElement("p");
    confirmText.className = "card__title";

    var row = document.createElement("div");
    row.className = "calc__row";

    // Первой в фокусе оказывается «Отмена»: случайный Enter ничего не удалит
    var cancelButton = document.createElement("button");
    cancelButton.type = "button";
    cancelButton.className = "btn btn--ghost";
    cancelButton.textContent = "Отмена";
    cancelButton.addEventListener("click", function () {
      closeConfirm(false);
    });

    // Кнопка в цвете предупреждения — как «Удалить карточку» в окне правки:
    // все подтверждения в разделе «Задачи» уводят карточку в корзину
    var confirmButton = document.createElement("button");
    confirmButton.type = "button";
    confirmButton.className = "btn btn--ghost btn--danger";
    confirmButton.textContent = "Удалить";
    confirmButton.addEventListener("click", function () {
      closeConfirm(true);
    });

    row.appendChild(cancelButton);
    row.appendChild(confirmButton);
    confirmDialog.appendChild(confirmText);
    confirmDialog.appendChild(row);
    // Закрытие по Escape тоже забывает ожидающее действие
    confirmDialog.addEventListener("close", function () {
      confirmAction = null;
    });
    document.body.appendChild(confirmDialog);
    return confirmDialog;
  }

  // Спрашивает подтверждение и запоминает действие. Возвращает false, если
  // браузер не умеет <dialog>: тогда вызывающий код выполняет действие сразу
  function askConfirm(message, action) {
    var dialog = ensureConfirmDialog();
    if (typeof dialog.showModal !== "function") {
      return false;
    }
    confirmAction = action;
    confirmText.textContent = message;
    dialog.showModal();
    return true;
  }

  // Формы с атрибутом data-confirm (удаление в корзину и окончательное
  // удаление) спрашивают подтверждение перед отправкой
  document.addEventListener("submit", function (event) {
    var form = event.target;
    if (!form || typeof form.getAttribute !== "function") {
      return;
    }
    // Кнопка может нести свои подтверждение и адрес: «Удалить карточку»
    // на странице правки отправляет форму в /tasks/delete/{id} (formaction),
    // поэтому после подтверждения подменяем action — как это делает
    // обработчик [data-task-remove] для окна правки
    var submitter = event.submitter || null;
    var message = (submitter && submitter.getAttribute("data-confirm")) ||
      form.getAttribute("data-confirm");
    if (!message) {
      return;
    }
    // form.submit() отправляет форму напрямую, минуя обработчик submit —
    // окно не открывается второй раз
    var asked = askConfirm(message, function () {
      var address = submitter ? submitter.getAttribute("formaction") : "";
      if (address) {
        form.setAttribute("action", address);
      }
      form.submit();
    });
    if (asked) {
      event.preventDefault();
    }
  });

  // «Удалить карточку» в окне правки: адрес приходит от нажатой карточки
  // (data-task-delete-url → атрибут кнопки data-task-remove, его ставит
  // fillEditDialog). Кнопка не отправляет форму сама — сначала вопрос,
  // как и у кнопок «В корзину» на карточках доски
  document.addEventListener("click", function (event) {
    var removeButton = closestElement(event.target, "[data-task-remove]");
    if (!removeButton) {
      return;
    }
    var form = removeButton.form || closestElement(removeButton, "form");
    var action = removeButton.getAttribute("data-task-remove") || "";
    if (!form || !action) {
      return;
    }
    event.preventDefault();

    var send = function () {
      form.setAttribute("action", action);
      form.submit();
    };
    var titleField = form.querySelector('[name="title"]');
    var title = titleField ? titleField.value.trim() : "";
    var message = title
      ? "Убрать карточку «" + title + "» в корзину?"
      : "Убрать карточку в корзину?";
    if (!askConfirm(message, send)) {
      // Браузер без <dialog>: подтверждение пропускаем, удаляем сразу
      send();
    }
  });

  /* ── Синхронизация доски между сотрудниками ────────────────────────────── */

  // Адреса опроса: состояние доски (JSON с версией и числами) и её столбцы
  // фрагментом. Сам механизм общий — app/static/js/sync.js; здесь только
  // настройки раздела «Задачи»
  var BOARD_STATE_URL = "/tasks/state";
  var BOARD_FRAGMENT_URL = "/tasks/board";

  // Доска есть только на странице раздела: на /tasks/form и /tasks/trash
  // скрипт тоже подключён, но опрашивать там нечего
  if (board && window.portalSync) {
    // Фильтры, с которыми сервер собрал эту доску: шаблон вывел их
    // в data-board-assignee и data-board-query. Пустое значение — «Все
    // сотрудники», поэтому адрес фрагмента повторяет доску один в один
    var boardFilters =
      "?assignee=" + encodeURIComponent(board.getAttribute("data-board-assignee") || "") +
      "&q=" + encodeURIComponent(board.getAttribute("data-board-query") || "");
    // Страница открыта по ссылке «Показать все» (?all=1): фрагмент
    // запрашивается с тем же флагом, иначе после обновления столбец
    // вернулся бы к BOARD_COLUMN_LIMIT карточкам
    if (board.getAttribute("data-board-all") === "1") {
      boardFilters += "&all=1";
    }

    // Опрос возвращает {poll}: им пользуется удаление перетаскиванием на
    // «Корзину» (archiveCard), чтобы метка «Задачи» обновилась сразу
    syncHandle = window.portalSync.watch({
      target: board,
      // Версию показанной разметки вывел сервер (data-board-version): с ней
      // сравнивается версия из /tasks/state
      version: board.getAttribute("data-board-version") || "",
      versionAttribute: "data-board-version",
      stateUrl: BOARD_STATE_URL,
      fragmentUrl: BOARD_FRAGMENT_URL + boardFilters,
      // Пока карточку тащат, подменять столбцы нельзя: перетаскивание потеряет
      // свою цель. Опрос подождёт следующего тика
      isBusy: function () {
        return draggedCard !== null;
      },
      // Числа метки «Задачи» и окна «Задачи по сотрудникам» переписываются на
      // каждом опросе, даже если доска не менялась: они считаются по всей
      // доске, а не только по карточкам текущего фильтра
      onState: function (state) {
        applyMenuBadge(state);
        applyAssignees(state);
      }
    });
  }
})();
