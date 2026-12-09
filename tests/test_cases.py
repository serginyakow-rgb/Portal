"""Тесты модуля «Наследственные дела»: JSON-API и HTML-страницы.

Каждый тест работает на своей базе в памяти (tests/conftest.py), поэтому
порядок выполнения и параллельный запуск на результат не влияют.
"""
from typing import Any

from httpx import AsyncClient

API = "/api/v1/cases"


def payload(**overrides: Any) -> dict[str, Any]:
    """Минимальный набор полей создания дела: номер, фамилия и имя."""
    data: dict[str, Any] = {
        "case_number": "12/2026",
        "deceased_last_name": "Иванов",
        "deceased_first_name": "Иван",
    }
    data.update(overrides)
    return data


async def create_case(client: AsyncClient, **overrides: Any) -> dict[str, Any]:
    """Создаёт дело через API и возвращает тело ответа."""
    response = await client.post(API, json=payload(**overrides))
    assert response.status_code == 201, response.text
    return response.json()


# ------------------------------------------------------- Доступ и меню ---


async def test_section_requires_login(anon_client: AsyncClient) -> None:
    """Без сессии портала и страницы, и API раздела ведут на форму входа."""
    for method, url in (
        ("GET", "/cases/"),
        ("GET", "/cases/new"),
        ("GET", "/cases/1"),
        ("POST", "/cases/"),
        ("POST", "/cases/1/delete"),
        ("GET", "/api/v1/cases"),
        ("POST", "/api/v1/cases"),
        ("DELETE", "/api/v1/cases/1"),
    ):
        response = await anon_client.request(method, url)
        assert response.status_code == 303, (method, url, response.text)
        assert response.headers["location"] == "/auth/login", (method, url)


async def test_menu_is_complete_on_cases_page(client: AsyncClient) -> None:
    """Левое меню на странице раздела полное: профиль, настройки, выход, задачи."""
    response = await client.get("/cases/")
    assert response.status_code == 200
    html = response.text
    # Подсвечен пункт «Наследственные дела»
    assert "menu__item is-active" in html
    assert "Мой профиль" in html
    assert "Настройки" in html
    assert "Выйти" in html
    # Метка «Задачи»: числа считает middleware портала, а не маршрут раздела
    assert "data-menu-badge" in html
    # Пункт «База знаний» (модуль templates_db) назван так же, как в меню
    assert "База знаний" in html


# ---------------------------------------------------------------- JSON-API ---


async def test_create_case_minimal(client: AsyncClient) -> None:
    """Создание с минимальным набором: номер обрезается, флаг открыт."""
    body = await create_case(client, case_number="  12/2026  ")
    assert body["case_number"] == "12/2026"
    assert body["deceased_last_name"] == "Иванов"
    assert body["deceased_first_name"] == "Иван"
    assert body["deceased_middle_name"] is None
    assert body["opened_flag"] is True
    assert body["note"] is None
    # Документ наследодателя необязателен: без него поля пусты
    assert body["document_name"] is None
    assert body["document_number"] is None
    assert body["document_issued_by"] is None
    assert body["document_issue_date"] is None
    assert isinstance(body["id"], int)
    assert body["created_at"]


async def test_create_case_requires_number_and_names(client: AsyncClient) -> None:
    """Пустые обязательные поля — ошибка проверки в едином формате."""
    response = await client.post(
        API,
        json={
            "case_number": "   ",
            "deceased_last_name": "  ",
            "deceased_first_name": "",
        },
    )
    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"
    assert set(response.json()) == {"detail", "code"}


async def test_create_case_duplicate_number(client: AsyncClient) -> None:
    """Повтор номера — 409 CASE_NUMBER_DUPLICATE."""
    await create_case(client)
    response = await client.post(API, json=payload(deceased_last_name="Петров"))
    assert response.status_code == 409
    assert response.json() == {
        "detail": "Дело с таким номером уже существует",
        "code": "CASE_NUMBER_DUPLICATE",
    }


async def test_get_case_and_404(client: AsyncClient) -> None:
    """Карточка дела отдаётся целиком, неизвестный id — 404."""
    created = await create_case(client, case_start_date="2026-01-15")
    response = await client.get(f"{API}/{created['id']}")
    assert response.status_code == 200
    body = response.json()
    assert body["case_number"] == "12/2026"
    assert body["case_start_date"] == "2026-01-15"

    missing = await client.get(f"{API}/999999")
    assert missing.status_code == 404
    assert missing.json() == {
        "detail": "Дело не найдено",
        "code": "CASE_NOT_FOUND",
    }


async def test_document_fields_create_patch_and_clear(client: AsyncClient) -> None:
    """Документ наследодателя: четыре поля, частичная правка и очистка.

    Поля необязательные: создание проходит без них, а пустая строка
    (и переданный null) означает «значения нет» — как у прочих текстов.
    """
    created = await create_case(
        client,
        document_name="  Свидетельство о смерти  ",
        document_number="  II-АР № 123456  ",
        document_issued_by="Отдел ЗАГС г. Салават",
        document_issue_date="2026-03-18",
    )
    body = (await client.get(f"{API}/{created['id']}")).json()
    # Пробелы по краям не сохраняются
    assert body["document_name"] == "Свидетельство о смерти"
    assert body["document_number"] == "II-АР № 123456"
    assert body["document_issued_by"] == "Отдел ЗАГС г. Салават"
    assert body["document_issue_date"] == "2026-03-18"

    patched = await client.patch(
        f"{API}/{created['id']}",
        json={"document_number": "III-АР № 654321", "document_issue_date": None},
    )
    assert patched.status_code == 200
    assert patched.json()["document_number"] == "III-АР № 654321"
    assert patched.json()["document_issue_date"] is None
    # Частичное обновление не трогает остальные поля документа
    assert patched.json()["document_name"] == "Свидетельство о смерти"
    assert patched.json()["document_issued_by"] == "Отдел ЗАГС г. Салават"

    cleared = await client.patch(
        f"{API}/{created['id']}",
        json={"document_name": "   ", "document_number": "", "document_issued_by": ""},
    )
    assert cleared.status_code == 200
    assert cleared.json()["document_name"] is None
    assert cleared.json()["document_number"] is None
    assert cleared.json()["document_issued_by"] is None


async def test_patch_changes_only_given_field(client: AsyncClient) -> None:
    """PATCH меняет только переданное поле, остальные остаются как были."""
    created = await create_case(
        client, deceased_middle_name="Иванович", note="Срочно"
    )
    response = await client.patch(
        f"{API}/{created['id']}", json={"deceased_middle_name": "Петрович"}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["deceased_middle_name"] == "Петрович"
    assert body["note"] == "Срочно"
    assert body["case_number"] == "12/2026"


async def test_patch_null_clears_field(client: AsyncClient) -> None:
    """Переданный null очищает необязательное поле."""
    created = await create_case(client, note="Срочно")
    response = await client.patch(f"{API}/{created['id']}", json={"note": None})
    assert response.status_code == 200
    assert response.json()["note"] is None
    assert response.json()["case_number"] == "12/2026"


async def test_patch_duplicate_number(client: AsyncClient) -> None:
    """Переименование в занятый номер — тот же 409, что и при создании."""
    await create_case(client, case_number="01/2026")
    second = await create_case(client, case_number="02/2026")
    response = await client.patch(
        f"{API}/{second['id']}", json={"case_number": " 01/2026 "}
    )
    assert response.status_code == 409
    assert response.json()["code"] == "CASE_NUMBER_DUPLICATE"


async def test_delete_case(client: AsyncClient) -> None:
    """DELETE — 204 без тела, после него карточка отдаёт 404."""
    created = await create_case(client)
    response = await client.delete(f"{API}/{created['id']}")
    assert response.status_code == 204
    assert response.content == b""
    assert (await client.get(f"{API}/{created['id']}")).status_code == 404


# ------------------------------------------------------------- список дел ---


async def test_list_pagination_and_sorting(client: AsyncClient) -> None:
    """Порция, общее число и порядок по номеру дела."""
    for number in ("03/2026", "01/2026", "02/2026"):
        await create_case(client, case_number=number)

    response = await client.get(API, params={"limit": 2, "offset": 0})
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 3
    assert body["limit"] == 2
    assert body["offset"] == 0
    assert [item["case_number"] for item in body["items"]] == ["01/2026", "02/2026"]
    # CaseShort: только поля строки списка
    assert set(body["items"][0]) == {
        "id",
        "case_number",
        "deceased_last_name",
        "deceased_first_name",
        "deceased_middle_name",
        "deceased_birth_date",
        "deceased_death_date",
        "case_start_date",
        "opened_flag",
    }

    tail = await client.get(API, params={"limit": 2, "offset": 2})
    assert [item["case_number"] for item in tail.json()["items"]] == ["03/2026"]


async def test_list_sort_by_number_tail(client: AsyncClient) -> None:
    """Сортировка по номеру: учитывается только часть после «-».

    Префикс до дефиса — служебный номер записи, на порядок он не влияет.
    Внутри части после дефиса сравнение числовое: «9/2025» идёт раньше
    «10/2026», хотя как строки «10» меньше «9».
    """
    numbers = (
        "99999999-241/2026",
        "11111111-240/2026",
        "55555555-9/2025",
        "44444444-10/2026",
        "03/2026",
    )
    for number in numbers:
        await create_case(client, case_number=number)

    ascending = ["03/2026", "55555555-9/2025", "44444444-10/2026",
                 "11111111-240/2026", "99999999-241/2026"]
    descending = list(reversed(ascending))

    response = await client.get(API, params={"sort": "number", "order": "asc", "limit": 10})
    assert response.status_code == 200
    assert [item["case_number"] for item in response.json()["items"]] == ascending

    desc_response = await client.get(
        API, params={"sort": "number", "order": "desc", "limit": 10}
    )
    assert [item["case_number"] for item in desc_response.json()["items"]] == descending

    # Та же сортировка на странице реестра (номер по умолчанию — по убыванию)
    page = await client.get("/cases/")
    positions = [page.text.index(number) for number in descending]
    assert positions == sorted(positions)


async def test_list_filter_and_search(client: AsyncClient) -> None:
    """Фильтр opened_flag, поиск по номеру и по ФИО наследодателя."""
    await create_case(
        client,
        case_number="10/2026",
        deceased_last_name="Иванов",
        deceased_first_name="Пётр",
        deceased_middle_name="Сергеевич",
    )
    await create_case(
        client,
        case_number="11/2026",
        deceased_last_name="Петров",
        deceased_first_name="Семён",
        opened_flag=False,
    )

    opened = (await client.get(API, params={"opened_flag": "true"})).json()
    assert opened["total"] == 1
    assert opened["items"][0]["case_number"] == "10/2026"

    closed = (await client.get(API, params={"opened_flag": "false"})).json()
    assert closed["total"] == 1
    assert closed["items"][0]["case_number"] == "11/2026"

    by_number = (await client.get(API, params={"search": "11/2026"})).json()
    assert by_number["total"] == 1
    assert by_number["items"][0]["case_number"] == "11/2026"

    by_fio = (await client.get(API, params={"search": "Сергеевич"})).json()
    assert by_fio["total"] == 1
    assert by_fio["items"][0]["case_number"] == "10/2026"

    nothing = (await client.get(API, params={"search": "нет-такого"})).json()
    assert nothing["total"] == 0
    assert nothing["items"] == []


# ----------------------------------------------------------- HTML-страницы ---


async def test_html_list_page(client: AsyncClient) -> None:
    """Список дел: панель фильтров, сортируемая таблица и строка дела."""
    await create_case(
        client,
        case_number="07/2026",
        deceased_birth_date="1952-03-17",
        deceased_death_date="2026-09-03",
        case_start_date="2026-12-08",
    )
    response = await client.get("/cases/")
    assert response.status_code == 200
    text = response.text
    assert "Наследственные дела" in text
    assert "<table" in text
    assert "07/2026" in text
    assert "Всего: 1" in text

    # Панель фильтров: восемь параметров списка, поля обновляют форму сами
    for field in ("deceased", "number", "opened_year", "closed_year", "status",
                  "hide_transferred", "sort", "order"):
        assert f'name="{field}"' in text, field
    assert "Скрыть переданные" in text
    assert "data-autosubmit" in text

    # Столбцы реестра: только данные наследодателя и дела. ФИО и номер
    # сортируются, «Действия» живут в карточке, «Окончено» и «Статус» из
    # таблицы убраны — они видны в карточке дела
    head = text.split("<thead>", 1)[1].split("</thead>", 1)[0]
    assert head.count("<th") == 5
    for column in ("ФИО наследодателя", "Дата рождения", "Дата смерти", "Номер дела", "Открыто"):
        assert column in head, column
    for gone in ("Окончено", "Статус", "Действия"):
        assert gone not in head, gone
    assert "table__sort" in head

    body = text.split("<tbody>", 1)[1].split("</tbody>", 1)[0]
    assert "17.03.1952" in body
    assert "08.12.2026" in body
    assert "07/2026" in body
    assert "status" not in body


async def test_html_list_pager_above_table(client: AsyncClient) -> None:
    """Переход по страницам — в строке кнопок над таблицей, а не под ней.

    Пагинация входит в строку действий панели фильтров: слева «Сбросить
    фильтр» и «Найти», справа «Назад — Стр. N из M — Вперёд» (над столбцом
    «Открыто»), поэтому её видно, не прокручивая список дел до конца.
    """
    for number in range(1, 22):
        await create_case(client, case_number=f"{number:02d}/2026")

    first = await client.get("/cases/")
    assert first.status_code == 200
    text = first.text

    # Строка действий: внутри формы фильтров, до таблицы
    actions = text.split('class="calc__row registry-filters__actions"', 1)[1]
    actions = actions.split("</form>", 1)[0]
    assert "Сбросить фильтр" in actions
    assert "Найти" in actions
    assert "registry-pager" in actions
    assert "Стр. 1 из 2" in actions
    assert "Вперёд" in actions
    assert "Назад" not in actions          # с первой страницы назад некуда
    assert "page=2" in actions             # вперёд — с теми же фильтрами
    assert text.index("registry-pager") < text.index("<table")

    # Под таблицей пагинации больше нет: там сразу конец панели
    tail = text.split("</table>", 1)[1]
    assert "registry-pager" not in tail
    assert "page=" not in tail

    second = await client.get("/cases/", params={"page": 2})
    assert second.status_code == 200
    assert "Стр. 2 из 2" in second.text
    assert "Назад" in second.text


async def test_list_panel_filters_and_sorting(client: AsyncClient) -> None:
    """Панель фильтров реестра и сортировка по столбцам ФИО и номер."""
    await create_case(
        client,
        case_number="01/2026",
        deceased_last_name="Иванов",
        deceased_first_name="Пётр",
        case_start_date="2026-01-10",
    )
    await create_case(
        client,
        case_number="02/2025",
        deceased_last_name="Петров",
        deceased_first_name="Семён",
        case_start_date="2025-05-05",
        case_end_date="2025-12-20",
        opened_flag=False,
    )
    await create_case(
        client,
        case_number="03/2026",
        deceased_last_name="Сидоров",
        deceased_first_name="Илья",
        case_start_date="2026-03-03",
        is_transferred=True,
    )

    async def listing(**params: Any) -> str:
        """HTML реестра под заданными параметрами адреса."""
        response = await client.get("/cases/", params=params)
        assert response.status_code == 200, (params, response.text)
        return response.text

    # Наследодатель: поиск подстрокой. Регистр — как в данных: в этой БД
    # ctype=C, поэтому ILIKE не понижает регистр кириллицы
    by_name = await listing(deceased="етров")
    assert "Петров Семён" in by_name
    assert "Иванов Пётр" not in by_name

    # Номер дела
    by_number = await listing(number="03/2026")
    assert "Сидоров Илья" in by_number
    assert "Иванов Пётр" not in by_number

    # «Открыто» и «Окончено» — годы разных дат: начала и окончания
    by_opened_year = await listing(opened_year=2026)
    assert "Иванов Пётр" in by_opened_year
    assert "Сидоров Илья" in by_opened_year
    assert "Петров Семён" not in by_opened_year

    by_closed_year = await listing(closed_year=2025)
    assert "Петров Семён" in by_closed_year
    assert "Иванов Пётр" not in by_closed_year

    # Статус: открытые, оконченные, переданные
    assert "Петров Семён" not in await listing(status="opened")
    assert "Петров Семён" in await listing(status="closed")
    transferred = await listing(status="transferred")
    assert "Сидоров Илья" in transferred
    assert "Иванов Пётр" not in transferred

    # «Скрыть переданные»: переданное дело уходит из реестра
    hidden = await listing(hide_transferred="1")
    assert "Сидоров Илья" not in hidden
    assert "Иванов Пётр" in hidden

    # Сортировка по ФИО: по возрастанию и по убыванию
    asc = await listing(sort="fio", order="asc")
    assert asc.index("Иванов Пётр") < asc.index("Петров Семён") < asc.index("Сидоров Илья")
    desc = await listing(sort="fio", order="desc")
    assert desc.index("Сидоров Илья") < desc.index("Петров Семён") < desc.index("Иванов Пётр")

    # Сортировка по номеру — по части после «-» числом и годом:
    # «03/2026» > «02/2025» > «01/2026»
    by_number_desc = await listing(sort="number", order="desc")
    assert (
        by_number_desc.index("03/2026")
        < by_number_desc.index("02/2025")
        < by_number_desc.index("01/2026")
    )

    # Ссылка сортировки несёт фильтры: клик по столбцу их не сбрасывает
    filtered = await listing(deceased="Иванов", sort="fio", order="asc")
    assert "deceased=" in filtered
    assert "sort=number" in filtered
    assert "order=desc" in filtered


async def test_html_list_empty_filter_values(client: AsyncClient) -> None:
    """Пустые поля панели фильтров не дают 422: годы и страница необязательны."""
    await create_case(client, case_number="09/2026", deceased_last_name="Иванов")
    await create_case(
        client,
        case_number="10/2020",
        deceased_last_name="Петров",
        case_start_date="2020-02-02",
    )

    # Так форма и уходит из браузера: data-autosubmit шлёт все поля, включая
    # пустые годы и пустой статус — они не должны превращаться в 422 JSON
    response = await client.get(
        "/cases/",
        params={
            "deceased": "Иванов",
            "number": "",
            "opened_year": "",
            "closed_year": "",
            "status": "",
            "sort": "number",
            "order": "desc",
        },
    )
    assert response.status_code == 200
    assert "09/2026" in response.text
    assert "Петров" not in response.text

    # Пустая и мусорная страница/годы — первая страница и «условие не задано»
    junk = await client.get(
        "/cases/",
        params={"page": "", "opened_year": "abc", "closed_year": "2026-х"},
    )
    assert junk.status_code == 200
    assert "09/2026" in junk.text
    assert "10/2020" in junk.text


async def test_html_new_form(client: AsyncClient) -> None:
    """Форма создания отдаётся с полями дела."""
    response = await client.get("/cases/new")
    assert response.status_code == 200
    text = response.text
    assert "Новое наследственное дело" in text
    assert 'name="case_number"' in text
    assert 'action="/cases/"' in text


async def test_html_create_redirects_to_card(client: AsyncClient) -> None:
    """Успешное создание — 303 на карточку, дело сохранено."""
    response = await client.post(
        "/cases/",
        data={
            "case_number": "21/2026",
            "deceased_last_name": "Сидоров",
            "deceased_first_name": "Пётр",
            "case_start_date": "2026-02-01",
            "opened_flag": "1",
            "opened_present": "1",
        },
    )
    assert response.status_code == 303
    location = response.headers["location"]
    assert location.startswith("/cases/")
    case_id = int(location.rsplit("/", 1)[-1])

    detail = await client.get(location)
    assert detail.status_code == 200
    assert "Сидоров" in detail.text

    created = await client.get(f"{API}/{case_id}")
    assert created.json()["case_number"] == "21/2026"
    assert created.json()["case_start_date"] == "2026-02-01"


async def test_html_document_fields_in_form_and_card(client: AsyncClient) -> None:
    """Документ наследодателя: поля формы, сохранение и строки карточки."""
    form = await client.get("/cases/new")
    assert form.status_code == 200
    for field in (
        "document_name",
        "document_number",
        "document_issued_by",
        "document_issue_date",
    ):
        assert f'name="{field}"' in form.text, field
    assert "Кем выдан" in form.text
    assert "Дата выдачи" in form.text

    response = await client.post(
        "/cases/",
        data={
            "case_number": "31/2026",
            "deceased_last_name": "Кузнецов",
            "deceased_first_name": "Илья",
            "document_name": "Свидетельство о праве на наследство",
            "document_number": "02-АБ 777777",
            "document_issued_by": "Нотариус Салаватского нотариального округа",
            "document_issue_date": "2026-04-02",
            "opened_flag": "1",
            "opened_present": "1",
        },
    )
    assert response.status_code == 303
    location = response.headers["location"]
    case_id = int(location.rsplit("/", 1)[-1])

    detail = await client.get(location)
    assert detail.status_code == 200
    text = detail.text
    assert "Документ:" in text
    assert "Свидетельство о праве на наследство" in text
    assert "Номер документа:" in text
    assert "02-АБ 777777" in text
    assert "Кем выдан:" in text
    assert "Нотариус Салаватского нотариального округа" in text
    assert "Дата выдачи:" in text
    assert "02.04.2026" in text

    # Форма правки заполнена сохранёнными значениями документа
    edit = await client.get(f"/cases/{case_id}/edit")
    assert edit.status_code == 200
    assert 'value="02-АБ 777777"' in edit.text
    assert 'value="2026-04-02"' in edit.text
    assert "Свидетельство о праве на наследство" in edit.text

    # Сохранение из формы правки: новые значения документа попадают в карточку
    saved = await client.post(
        f"/cases/{case_id}/edit",
        data={
            "case_number": "31/2026",
            "deceased_last_name": "Кузнецов",
            "deceased_first_name": "Илья",
            "document_name": "Завещание",
            "document_number": "  IV-АВ 101010  ",
            "document_issued_by": "Нотариус Ишимбайского нотариального округа",
            "document_issue_date": "2026-05-06",
            "opened_flag": "1",
            "opened_present": "1",
        },
    )
    assert saved.status_code == 303
    after = (await client.get(f"/cases/{case_id}")).text
    assert "Завещание" in after
    assert "IV-АВ 101010" in after
    assert "Нотариус Ишимбайского нотариального округа" in after
    assert "06.05.2026" in after

    # Очистка полей в форме правки: карточка показывает «—»
    cleared = await client.post(
        f"/cases/{case_id}/edit",
        data={
            "case_number": "31/2026",
            "deceased_last_name": "Кузнецов",
            "deceased_first_name": "Илья",
            "document_name": "",
            "document_number": "",
            "document_issued_by": "",
            "document_issue_date": "",
            "opened_flag": "1",
            "opened_present": "1",
        },
    )
    assert cleared.status_code == 303
    empty = (await client.get(f"/cases/{case_id}")).text
    assert "Завещание" not in empty
    assert "IV-АВ 101010" not in empty
    assert "Документ: —" in empty
    assert "Номер документа: —" in empty
    assert "Кем выдан: —" in empty
    assert "Дата выдачи:" in empty
    assert "06.05.2026" not in empty


async def test_html_create_duplicate_shows_error(client: AsyncClient) -> None:
    """Дубликат номера в форме — 200 и сообщение об ошибке."""
    await create_case(client, case_number="21/2026")
    response = await client.post(
        "/cases/",
        data={
            "case_number": "21/2026",
            "deceased_last_name": "Сидоров",
            "deceased_first_name": "Пётр",
            "opened_flag": "1",
            "opened_present": "1",
        },
    )
    assert response.status_code == 200
    assert "Дело с таким номером уже существует" in response.text
    # Форма не потеряла введённые значения
    assert "Сидоров" in response.text


async def test_html_create_empty_number_shows_error(client: AsyncClient) -> None:
    """Пустой номер — 200 с сообщением проверки, а не 422."""
    response = await client.post(
        "/cases/",
        data={
            "case_number": "   ",
            "deceased_last_name": "Сидоров",
            "deceased_first_name": "Пётр",
            "opened_flag": "1",
            "opened_present": "1",
        },
    )
    assert response.status_code == 200
    assert "Номер дела" in response.text
    assert "обязательно" in response.text


async def test_html_detail_shows_end_date_and_transfer(client: AsyncClient) -> None:
    """Карточка дела: дата окончания производства и пометка о передаче."""
    created = await create_case(
        client,
        case_number="08/2025",
        case_start_date="2025-01-15",
        case_end_date="2025-11-30",
        opened_flag=False,
        is_transferred=True,
    )
    response = await client.get(f"/cases/{created['id']}")
    assert response.status_code == 200
    text = response.text
    assert "Дата начала производства" in text
    assert "15.01.2025" in text
    assert "Дата окончания производства" in text
    assert "30.11.2025" in text
    assert "Закрыто" in text
    assert "Передано" in text


async def test_html_non_numeric_case_id_is_not_found(client: AsyncClient) -> None:
    """Сегмент пути не число — 404, а не 422 «case_id».

    Раньше /cases/abc доходил до карточки и FastAPI отвечал 422
    (VALIDATION_ERROR); числовой конвертер оставляет карточке только id.
    Адрес /cases/export при этом остаётся за своим обработчиком.
    """
    for path in ("/cases/abc", "/cases/abc/edit"):
        response = await client.get(path)
        assert response.status_code == 404, path


async def test_html_edit_updates_field(client: AsyncClient) -> None:
    """Правка формы — 303 на карточку, изменённое поле сохранено."""
    created = await create_case(client)
    form = await client.get(f"/cases/{created['id']}/edit")
    assert form.status_code == 200
    assert "Редактирование наследственного дела" in form.text

    response = await client.post(
        f"/cases/{created['id']}/edit",
        data={
            "case_number": "12/2026",
            "deceased_last_name": "Иванов",
            "deceased_first_name": "Иван",
            "deceased_middle_name": "Петрович",
            "note": "Уточнить адрес",
            "opened_flag": "1",
            "opened_present": "1",
        },
    )
    assert response.status_code == 303
    assert response.headers["location"] == f"/cases/{created['id']}"

    body = (await client.get(f"{API}/{created['id']}")).json()
    assert body["deceased_middle_name"] == "Петрович"
    assert body["note"] == "Уточнить адрес"


async def test_html_delete_redirects_and_removes_case(client: AsyncClient) -> None:
    """Удаление — 303 на список, после него карточка отдаёт 404."""
    created = await create_case(client)
    response = await client.post(f"/cases/{created['id']}/delete")
    assert response.status_code == 303
    assert response.headers["location"] == "/cases/"

    assert (await client.get(f"/cases/{created['id']}")).status_code == 404
    assert (await client.get(f"{API}/{created['id']}")).status_code == 404
