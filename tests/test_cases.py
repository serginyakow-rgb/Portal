"""Тесты модуля «Наследственные дела»: JSON-API и HTML-страницы.

Каждый тест работает на своей базе в памяти (tests/conftest.py), поэтому
порядок выполнения и параллельный запуск на результат не влияют.
"""
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from httpx import AsyncClient
from starlette.requests import Request

from app.core import case_folder, rosreestr_xml
from app.main import app as portal_app
from app.modules.inheritance_export import service as inheritance_export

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
        ("POST", "/cases/1/folder"),
        ("POST", "/cases/1/folder/open"),
        ("POST", "/cases/1/rosreestr-xml"),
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


async def test_html_list_pager_above_and_below_table(client: AsyncClient) -> None:
    """Переход по страницам — в строке кнопок над таблицей и под списком.

    Пагинация входит в строку действий панели фильтров: слева «Найти»
    и «Сбросить фильтр», справа «Назад — Стр. N из M — Вперёд» (над столбцом
    «Открыто»), поэтому её видно, не прокручивая список дел до конца. Такой
    же блок (макрос ``pager_nav``) продублирован под таблицей, чтобы листать
    длинный список, не возвращаясь наверх.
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

    # Под таблицей — тот же блок: листать длинный список можно снизу
    tail = text.split("</table>", 1)[1]
    assert "registry-pager" in tail
    assert "Стр. 1 из 2" in tail
    assert "page=2" in tail

    second = await client.get("/cases/", params={"page": 2})
    assert second.status_code == 200
    assert "Стр. 2 из 2" in second.text
    assert "Назад" in second.text
    # Пагинация листает страницы реестра, а не историю браузера:
    # data-back (история) у ссылок «Назад» пагинации нет
    pager = second.text.split('aria-label="Страницы реестра"', 1)[1].split("</nav>", 1)[0]
    assert 'href="/cases/?page=1' in pager
    assert "Назад" in pager
    assert "data-back" not in pager
    assert "data-back" not in second.text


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

    # Наследодатель: поиск подстрокой без учёта регистра — и в образце,
    # и в карточке (отбор идёт в Python: в этой БД ctype=C, ILIKE кириллицу
    # не понижает)
    by_name = await listing(deceased="етров")
    assert "Петров Семён" in by_name
    assert "Иванов Пётр" not in by_name
    assert "Петров Семён" in await listing(deceased="петров")
    assert "Петров Семён" in await listing(deceased="ПЕТРОВ СЕМЁН")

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
    """Форма создания отдаётся с полями дела, сгруппированными как карточка."""
    response = await client.get("/cases/new")
    assert response.status_code == 200
    text = response.text
    assert "Новое наследственное дело" in text
    assert 'name="case_number"' in text
    assert 'action="/cases/"' in text
    # Группы и подписи формы совпадают с карточкой дела
    for title in (
        "Наследодатель",
        "Сведения о документе, удостоверяющем личность",
        "Наследственное дело",
        "Примечание",
    ):
        assert title in text, title
    assert "ФИО наследодателя" in text
    assert "Запись акта о смерти №" in text
    assert "Дата открытия" in text
    assert "Дата окончания производства" in text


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
    assert "Тип документа" in text
    assert "Свидетельство о праве на наследство" in text
    assert "Серия и номер" in text
    assert "02-АБ 777777" in text
    assert "Кем выдан" in text
    assert "Нотариус Салаватского нотариального округа" in text
    assert "Дата выдачи" in text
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
    # Подписи документа на месте, а значения в полях карточки пустые
    assert "Тип документа" in empty
    assert "Серия и номер" in empty
    assert "Кем выдан" in empty
    assert "Дата выдачи" in empty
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
    """Карточка дела: дата окончания производства и пометка о передаче.

    Оба реквизита стоят в группе «Наследственное дело» (перенесены из
    «Примечания»): на них опираются фильтры реестра, и это реквизиты дела.
    """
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
    assert "Дата открытия" in text
    assert "15.01.2025" in text
    assert "Дата окончания производства" in text
    assert "30.11.2025" in text
    assert "Закрыто" in text
    assert "Передано" in text

    # Порядок групп: «Дата окончания производства» и «Состояние» — внутри
    # «Наследственного дела», а не в блоке «Примечание»
    case_block = text.index("Наследственное дело")
    end_date = text.index("Дата окончания производства")
    state = text.index("Состояние")
    note_block = text.index("Примечание", end_date)
    assert case_block < end_date < note_block
    assert case_block < state < note_block

    # Строки коротких значений собраны в .case-row: поля идут подряд с тем же
    # зазором, что и в сетке группы, — иначе справа от поля фиксированной
    # ширины оставалось пустое место до следующей подписи
    assert text.count('class="case-row"') == 3
    act_cell = text.index("Запись акта о смерти №")
    row_of_act = text.rindex('class="case-row"', 0, act_cell)
    assert row_of_act < text.index("Дата смерти") < act_cell
    # «Кем выдан» — длинное значение: поле тянется на остаток строки
    assert "case-field--grow" in text
    # «Состояние» — четвёртое поле той же строки, что и реквизиты дела:
    # отдельной строкой на всю ширину (--12) бейджи стояли зря
    status_cell = text.index("Состояние")
    assert status_cell > text.index("Дата окончания производства")
    assert 'class="case-field case-field--status"' in text
    assert "case-field--12 case-field--status" not in text
    # между датой окончания и подписью «Состояние» строку (.case-row) не закрывают
    fragment = text[text.index("Дата окончания производства"):status_cell]
    assert fragment.count("</div>") == 1


async def test_html_detail_title_with_death_date(client: AsyncClient) -> None:
    """Заголовок карточки: к номеру и ФИО добавлена дата смерти наследодателя.

    «Дело № … ФИО (дата смерти ДД.ММ.ГГГГ г.)» — формат даты как в полях
    карточки. Без даты смерти заголовок прежний, без скобок. Заголовок стоит
    в шапке панели, поэтому одинаков на всех вкладках дела.
    """
    with_date = await create_case(
        client,
        case_number="44187267-244/2026",
        deceased_last_name="Любина",
        deceased_first_name="Ирина",
        deceased_middle_name="Семеновна",
        deceased_death_date="2026-11-14",
    )
    expected = (
        '<h1 class="panel__title">Дело № 44187267-244/2026 '
        "Любина Ирина Семеновна (дата смерти 14.11.2026 г.)</h1>"
    )
    for url in (
        f"/cases/{with_date['id']}",
        f"/cases/{with_date['id']}?tab=requests",
        f"/cases/{with_date['id']}?tab=rosreestr",
    ):
        response = await client.get(url)
        assert response.status_code == 200
        assert expected in response.text

    without_date = await create_case(
        client,
        case_number="12/2026",
        deceased_last_name="Иванов",
        deceased_first_name="Иван",
        deceased_middle_name="Иванович",
    )
    page = await client.get(f"/cases/{without_date['id']}")
    assert page.status_code == 200
    assert (
        '<h1 class="panel__title">Дело № 12/2026 Иванов Иван Иванович</h1>'
        in page.text
    )
    assert "(дата смерти" not in page.text


async def test_html_detail_tabs(client: AsyncClient) -> None:
    """Карточка дела: вкладки «Подробно» / «Запросы» / «Росреестр» в адресе.

    Активна ровно одна вкладка — выбранная. «Запросы» показывает папку
    наследственного дела и тексты запросов для Росреестра; неизвестное
    значение tab (опечатка в ссылке) показывает «Подробно» и не даёт пустую
    карточку.
    """
    def assert_active_tab(html: str, expected: str) -> None:
        """В блоке вкладок ровно одна активная ссылка с aria-current."""
        nav = html.split('<nav class="case-tabs"', 1)[1].split("</nav>", 1)[0]
        assert nav.count("is-active") == 1
        assert nav.count('aria-current="page"') == 1
        active = []
        for chunk in nav.split("<a ")[1:]:
            tag, _, body = chunk.partition(">")
            if "is-active" in tag:
                active.append(body.split("</a>", 1)[0].strip())
        assert active == [expected]

    created = await create_case(client, case_number="41/2026")

    detail = await client.get(f"/cases/{created['id']}")
    assert detail.status_code == 200
    # «Назад» возвращает по истории браузера (data-back, app.js), а href="/cases/"
    # остаётся запасным адресом для браузера без скрипта и открытия в новой вкладке
    assert '<a class="btn btn--ghost" href="/cases/" data-back>Назад</a>' in detail.text
    assert "Подробно" in detail.text
    assert "Запросы" in detail.text
    assert "Росреестр" in detail.text
    assert_active_tab(detail.text, "Подробно")
    assert "ФИО наследодателя" in detail.text
    assert "Папка наследственного дела" not in detail.text

    requests = await client.get(f"/cases/{created['id']}?tab=requests")
    assert requests.status_code == 200
    assert_active_tab(requests.text, "Запросы")
    assert "Папка наследственного дела" in requests.text
    assert "Текст запросов для Росреестра" in requests.text
    assert "Необходимы сведения в отношении следующего лица" in requests.text
    assert "Для выдачи свидетельства о праве на наследство" in requests.text
    assert "ФИО наследодателя" not in requests.text

    rosreestr = await client.get(f"/cases/{created['id']}?tab=rosreestr")
    assert rosreestr.status_code == 200
    assert_active_tab(rosreestr.text, "Росреестр")
    assert "Ответы из Росреестра" in rosreestr.text

    junk = await client.get(f"/cases/{created['id']}?tab=junk")
    assert junk.status_code == 200
    assert_active_tab(junk.text, "Подробно")
    assert "ФИО наследодателя" in junk.text
    assert "Текст запросов для Росреестра" not in junk.text


async def test_html_requests_tab_hides_draft_state(client: AsyncClient) -> None:
    """Состояние заявки на регистрацию в ЕИС на экране не показывается.

    Значение колонки DraftState приходит импортом из Access, остаётся в базе
    и отдаётся API (его читает повторный экспорт), но в карточке дела поля
    и блока нет: задания показывать его на экране не было. Правка формы
    значение тоже не стирает — поля в форме нет.
    """
    created = await create_case(
        client,
        case_number="42/2026",
        draft_state="Заявка передана в ЕИС",
    )
    assert created["draft_state"] == "Заявка передана в ЕИС"

    requests = await client.get(f"/cases/{created['id']}?tab=requests")
    assert requests.status_code == 200
    assert "Заявка передана в ЕИС" not in requests.text
    assert "Заявка на регистрацию дела в ЕИС" not in requests.text

    details = await client.get(f"/cases/{created['id']}")
    assert "Заявка передана в ЕИС" not in details.text

    # Правка формы значение не трогает: поля в форме нет
    cleared = await client.post(
        f"/cases/{created['id']}/edit",
        data={
            "case_number": "42/2026",
            "deceased_last_name": "Иванов",
            "deceased_first_name": "Иван",
            "opened_flag": "1",
            "opened_present": "1",
        },
    )
    assert cleared.status_code == 303
    after = await client.get(f"{API}/{created['id']}")
    assert after.json()["draft_state"] == "Заявка передана в ЕИС"

    # Пустое значение в карточке ничем не выдаёт себя — «None» на экран не попадает
    empty = await create_case(client, case_number="43/2026")
    empty_tab = await client.get(f"/cases/{empty['id']}?tab=requests")
    assert "None" not in empty_tab.text


def test_case_folder_name_built_from_case_number() -> None:
    """Имя папки дела: «НД год-номер Фамилия И.О.» из номера и ФИО."""
    assert (
        case_folder.build_folder_name(
            "41443203-171/2026", "Дегтярев", "Валентин", "Олегович"
        )
        # Windows не разрешает точку в конце имени папки — «В.О» без неё
        == "НД 2026-171 Дегтярев В.О"
    )
    # Без отчества — один инициал; номер без дефиса тоже разбирается
    assert (
        case_folder.build_folder_name("43/2026", "Сень", "Антон", None)
        == "НД 2026-43 Сень А"
    )
    # Второй формат номера из Access: «префикс-число-ФИО/год»
    assert (
        case_folder.build_folder_name(
            "12345678-20-Иванова А.С./1994", "Иванова", "Анна", "Сергеевна"
        )
        == "НД 1994-20 Иванова А.С"
    )
    # Запрещённые Windows символы в фамилии заменяются, папку можно создать
    assert "/" not in case_folder.build_folder_name(
        "1-2/2026", "Петров/Водкин", "Иван", "Иванович"
    )
    # Номер не по правилу — понятная ошибка, а не «НД - …»
    with pytest.raises(case_folder.FolderError):
        case_folder.build_folder_name("б/н", "Иванов", "Иван")
    with pytest.raises(case_folder.FolderError):
        case_folder.build_folder_name("43/2026", "", "Иван")


async def test_html_requests_tab_folder_line(
    client: AsyncClient, export_dir, tmp_path: Path
) -> None:
    """Подпись, поле и кнопка «Создать» — одной строкой; поле только для чтения.

    Пока путь не записан, кнопка предлагает создать папку и подсказывает
    её имя и каталог из настроек.
    """
    base = tmp_path / "Наследственные дела"
    base.mkdir()
    inheritance_export.remember_default_directory(base)
    created = await create_case(
        client,
        case_number="41443203-171/2026",
        deceased_last_name="Дегтярев",
        deceased_first_name="Валентин",
        deceased_middle_name="Олегович",
    )

    page = await client.get(f"/cases/{created['id']}?tab=requests")
    assert page.status_code == 200
    # Одна строка: подпись, поле пути и кнопка справа от него
    assert 'class="case-field case-field--12 case-field--folder"' in page.text
    assert 'for="case-folder-path"' in page.text
    assert 'id="case-folder-path"' in page.text
    assert "readonly" in page.text
    assert ">Создать<" in page.text
    assert ">Открыть<" not in page.text
    # Подсказка: какое имя папки будет создано и в какой папке
    assert "НД 2026-171 Дегтярев В.О" in page.text
    assert str(base) in page.text


async def test_html_requests_tab_hint_without_directory_setting(
    client: AsyncClient, export_dir
) -> None:
    """Без выбранной папки карточка заранее подсказывает, где её выбрать.

    ``export_dir`` — пустая папка настроек: ключа ``default_directory`` в ней
    нет, поэтому подсказка объясняет причину ещё до нажатия «Создать».
    """
    created = await create_case(client, case_number="41443203-171/2026")

    page = await client.get(f"/cases/{created['id']}?tab=requests")
    assert "Папка для наследственных дел не выбрана" in page.text
    assert "«Настройки → Наследственные дела» → «Выбор папки»" in page.text
    # Каталога нет — обещать имя будущей папки нечего
    assert "Будет создана папка" not in page.text


def _render_requests_tab(*, with_folder_base: bool) -> str:
    """Рендерит карточку на вкладке «Запросы» с каталогом из настроек и без.

    Маршрут передаёт ``folder_base`` всегда, но шаблон может быть новее кода:
    Jinja перечитывает файлы с диска без перезапуска портала. Так проверяется
    поведение шаблона, когда переменной в контексте нет вовсе.
    """
    request = Request(
        {
            "type": "http",
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": "/cases/1",
            "raw_path": b"/cases/1",
            "query_string": b"tab=requests",
            "root_path": "",
            "headers": [],
            "server": ("testserver", 80),
            "client": ("127.0.0.1", 12345),
            "app": portal_app,
        }
    )
    case = SimpleNamespace(
        id=1,
        case_number="41443203-171/2026",
        case_folder=None,
        deceased_last_name="Дегтярев",
        deceased_first_name="Валентин",
        deceased_middle_name="Олегович",
    )
    context: dict[str, Any] = {
        "user": SimpleNamespace(full_name="Иванов Иван Иванович", role="admin"),
        "initials": "ИИ",
        "role_label": "Нотариус",
        "role_labels": {"admin": "Нотариус", "user": "Сотрудник"},
        "active_menu": "cases",
        "tasks_badge": None,
        "case": case,
        "tab": "requests",
        "folder_name": "НД 2026-171 Дегтярев В.О",
        "folder_name_error": None,
        "folder_created": False,
        "folder_opened": False,
        "folder_error": None,
    }
    if with_folder_base:
        context["folder_base"] = "E:\\01-19 РОСРЕЕСТР"
    response = portal_app.state.templates.TemplateResponse(
        request, "cases/detail.html", context
    )
    return response.body.decode("utf-8")


def test_requests_tab_hint_is_silent_without_folder_base() -> None:
    """Шаблон без folder_base не утверждает, что папка не выбрана.

    Пока портал работает со старым маршрутом (без folder_base), карточка
    молчит: ложное «папка не выбрана» при выбранной в настройках папке уже
    показывалось. Когда маршрут передаёт каталог — подсказка с именем и путём.
    """
    silent = _render_requests_tab(with_folder_base=False)
    assert "Папка для наследственных дел не выбрана" not in silent
    assert "case-folder__hint" not in silent

    hinted = _render_requests_tab(with_folder_base=True)
    assert "Будет создана папка «НД 2026-171 Дегтярев В.О»" in hinted
    assert "E:\\01-19 РОСРЕЕСТР" in hinted


async def test_html_create_case_folder(
    client: AsyncClient, export_dir, tmp_path: Path
) -> None:
    """Кнопка «Создать» заводит папку и записывает её полный путь.

    Папка появляется на диске в каталоге из настроек, путь сохраняется в
    ``case_folder``, кнопка меняется на «Открыть», а правка формы дела путь
    не стирает (в форме этого поля нет).
    """
    base = tmp_path / "Наследственные дела"
    base.mkdir()
    inheritance_export.remember_default_directory(base)
    created = await create_case(
        client,
        case_number="41443203-171/2026",
        deceased_last_name="Дегтярев",
        deceased_first_name="Валентин",
        deceased_middle_name="Олегович",
    )

    response = await client.post(f"/cases/{created['id']}/folder")
    assert response.status_code == 303
    assert response.headers["location"] == (
        f"/cases/{created['id']}?tab=requests&folder_created=1"
    )

    target = base / "НД 2026-171 Дегтярев В.О"
    assert target.is_dir()
    body = (await client.get(f"{API}/{created['id']}")).json()
    assert body["case_folder"] == str(target)

    page = await client.get(response.headers["location"])
    assert "Папка наследственного дела создана" in page.text
    assert str(target) in page.text
    # Путь записан — кнопка папки открывает папку, а не создаёт заново
    assert ">Открыть<" in page.text
    assert f'formaction="/cases/{created["id"]}/folder/open"' in page.text

    # Правка дела путь к папке не трогает: поля в форме нет
    edited = await client.post(
        f"/cases/{created['id']}/edit",
        data={
            "case_number": "41443203-171/2026",
            "deceased_last_name": "Дегтярев",
            "deceased_first_name": "Валентин",
            "opened_flag": "1",
            "opened_present": "1",
        },
    )
    assert edited.status_code == 303
    body = (await client.get(f"{API}/{created['id']}")).json()
    assert body["case_folder"] == str(target)


async def test_html_create_case_folder_without_directory(
    client: AsyncClient, export_dir
) -> None:
    """Без папки в настройках кнопка «Создать» объясняет, что выбрать."""
    created = await create_case(client, case_number="41443203-171/2026")

    response = await client.post(f"/cases/{created['id']}/folder")
    assert response.status_code == 303
    assert "folder_error=" in response.headers["location"]

    page = await client.get(response.headers["location"])
    assert "Папка для наследственных дел не выбрана" in page.text
    assert ">Создать<" in page.text
    body = (await client.get(f"{API}/{created['id']}")).json()
    assert body["case_folder"] is None


async def test_html_open_case_folder(
    client: AsyncClient,
    export_dir,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Кнопка «Открыть» показывает папку в проводнике компьютера портала."""
    folder = tmp_path / "НД 2026-171 Дегтярев В.О."
    folder.mkdir()
    created = await create_case(
        client, case_number="41443203-171/2026", case_folder=str(folder)
    )

    opened: list[str] = []
    monkeypatch.setattr(case_folder, "_start_file", opened.append)
    raised: list[str] = []
    monkeypatch.setattr(
        case_folder,
        "_bring_explorer_to_front",
        lambda title, before, timeout=0: raised.append(title),
    )

    response = await client.post(f"/cases/{created['id']}/folder/open")
    assert response.status_code == 303
    assert response.headers["location"] == (
        f"/cases/{created['id']}?tab=requests&folder_opened=1"
    )
    assert opened == [str(folder)]
    # Окно проводника поднимается поверх браузера: ищется окно с именем папки
    assert raised == [folder.name]
    page = await client.get(response.headers["location"])
    assert "открыта в проводнике" in page.text


def test_match_new_explorer_window() -> None:
    """Подъём окна проводника: новое окно ищется по заголовку папки дела."""
    before = {10: "Рабочий стол", 20: "Загрузки"}
    after = {
        10: "Рабочий стол",
        20: "Загрузки",
        30: "Сеть",
        40: "НД 2026-171 Дегтярев В.О. — Проводник",
    }
    assert (
        case_folder._match_new_explorer_window(
            before, after, "НД 2026-171 Дегтярев В.О."
        )
        == 40
    )
    # Заголовок ещё не обновился — берётся любое новое окно проводника
    assert case_folder._match_new_explorer_window(before, after, "другая папка") == 30
    # Новых окон нет — поднимать нечего
    assert case_folder._match_new_explorer_window(before, before, "папка") is None


async def test_html_open_missing_case_folder(
    client: AsyncClient,
    export_dir,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Папку убрали или переместили — предупреждение, а не ошибка 500."""
    created = await create_case(
        client, case_number="41443203-171/2026", case_folder=str(tmp_path / "нет")
    )
    opened: list[str] = []
    monkeypatch.setattr(case_folder, "_start_file", opened.append)

    response = await client.post(f"/cases/{created['id']}/folder/open")
    assert response.status_code == 303
    assert "folder_error=" in response.headers["location"]
    assert opened == []
    page = await client.get(response.headers["location"])
    assert "Папка не найдена" in page.text


async def test_html_folder_open_unavailable_outside_windows(
    client: AsyncClient,
    export_dir,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Вне Windows проводник не открывается: карточка объясняет причину."""
    folder = tmp_path / "НД 2026-171 Дегтярев В.О."
    folder.mkdir()
    created = await create_case(
        client, case_number="41443203-171/2026", case_folder=str(folder)
    )
    monkeypatch.setattr(case_folder.sys, "platform", "linux")

    response = await client.post(f"/cases/{created['id']}/folder/open")
    assert response.status_code == 303
    page = await client.get(response.headers["location"])
    assert "только на компьютере портала" in page.text


def test_rosreestr_xml_sex_from_patronymic() -> None:
    """Пол выводится из ФИО: отчество решает, имя уточняет.

    Отдельного поля «пол» в карточке дела нет, а тег ``sex`` ЕИС требует
    буквой «м» или «ж» — проверяем оба пути и мужские имена на «-а».
    """
    assert rosreestr_xml.detect_sex("Радионовна", "Мария", "Тестова") == "ж"
    assert rosreestr_xml.detect_sex("Олегович", "Валентин", "Дегтярев") == "м"
    assert rosreestr_xml.detect_sex("Ильинична", "Анна", "Сень") == "ж"
    assert rosreestr_xml.detect_sex(None, "Илья", "Муромец") == "м"
    assert rosreestr_xml.detect_sex(None, "Анна", "Сень") == "ж"


def test_rosreestr_xml_series_and_number() -> None:
    """«Серия и номер»: серия — первые четыре цифры, номер — последние шесть."""
    assert rosreestr_xml.split_document_number("1111 222222") == ("1111", "222222")
    assert rosreestr_xml.split_document_number("1111-222222") == ("1111", "222222")
    assert rosreestr_xml.split_document_number("1111222222") == ("1111", "222222")
    assert rosreestr_xml.split_document_number(None) == ("", "")
    assert rosreestr_xml.split_document_number("") == ("", "")


async def test_html_requests_tab_xml_line(client: AsyncClient) -> None:
    """Строка «Данные наследодателя в XML…»: надпись и кнопка «Создать».

    Пока папки дела нет, кнопка неактивна — файл писать некуда; подсказка
    объясняет, что сначала нужно создать папку.
    """
    created = await create_case(client)
    page = await client.get(f"/cases/{created['id']}?tab=requests")
    assert page.status_code == 200
    assert (
        "Данные наследодателя в XML формате для запросов в Росреестр"
        in page.text
    )
    assert f'action="/cases/{created["id"]}/rosreestr-xml"' in page.text
    assert "disabled" in page.text
    assert "Сначала создайте папку наследственного дела" in page.text


async def test_html_create_rosreestr_xml(
    client: AsyncClient, export_dir, tmp_path: Path
) -> None:
    """Кнопка пишет в папку дела файл по образцу «Тестова Мария Радионовна.xml».

    Проверяется всё сразу: имя файла — фамилия, имя и отчество наследодателя;
    даты в формате ISO; страна и тип документа — как в образце; серия и номер
    берутся из поля «Серия и номер»; пол выводится из отчества.
    """
    folder = tmp_path / "НД 2026-171 Тестова М.Р"
    folder.mkdir()
    created = await create_case(
        client,
        case_number="41443203-171/2026",
        deceased_last_name="Тестова",
        deceased_first_name="Мария",
        deceased_middle_name="Радионовна",
        deceased_birth_date="1990-01-02",
        deceased_birth_place="г. Тестоград Тестовой обл.",
        deceased_last_address=(
            "Тестовая обл., г. Тестоград, ул. Примерная, "
            "дом 1, квартира 2"
        ),
        document_number="1111 222222",
        document_issued_by="ОВД Тестограда",
        document_issue_date="2020-02-03",
        case_folder=str(folder),
    )

    response = await client.post(f"/cases/{created['id']}/rosreestr-xml")
    assert response.status_code == 303
    assert "xml_created=" in response.headers["location"]

    target = folder / "Тестова Мария Радионовна.xml"
    assert target.is_file()
    assert target.read_text(encoding="utf-8") == (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<n1:importRightHolder xmlns:n1="http://fciit.ru/eisn/rr/entity-import/1.0" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">\n'
        "<n1:person>\n"
        "<n1:lastName>Тестова</n1:lastName>\n"
        "<n1:firstName>Мария</n1:firstName>\n"
        "<n1:middleName>Радионовна</n1:middleName>\n"
        "<n1:birthDate>1990-01-02</n1:birthDate>\n"
        "<n1:birthPlace>г. Тестоград Тестовой обл.</n1:birthPlace>\n"
        "<n1:sex>ж</n1:sex>\n"
        "<n1:country>848000000643</n1:country>\n"
        "<n1:snils></n1:snils>\n"
        "<n1:address>Тестовая обл., г. Тестоград, ул. Примерная, "
        "дом 1, квартира 2</n1:address>\n"
        "<n1:idDocument>\n"
        "<n1:number>222222</n1:number>\n"
        "<n1:series>1111</n1:series>\n"
        "<n1:issuerOrgan>ОВД Тестограда</n1:issuerOrgan>\n"
        "<n1:date>2020-02-03</n1:date>\n"
        "<n1:type>008001001000</n1:type>\n"
        "</n1:idDocument>\n"
        "</n1:person>\n"
        "</n1:importRightHolder>\n"
    )

    page = await client.get(response.headers["location"])
    assert "Файл для запросов в Росреестр создан" in page.text
    assert str(target) in page.text
    # Папка дела записана — кнопка XML активна
    assert "Сначала создайте папку наследственного дела" not in page.text


async def test_html_create_rosreestr_xml_without_folder(
    client: AsyncClient, export_dir
) -> None:
    """Без папки дела файл не создаётся: карточка объясняет, что сделать."""
    created = await create_case(client)

    response = await client.post(f"/cases/{created['id']}/rosreestr-xml")
    assert response.status_code == 303
    assert "xml_error=" in response.headers["location"]

    page = await client.get(response.headers["location"])
    assert "Папка наследственного дела не создана" in page.text


async def test_html_create_rosreestr_xml_missing_folder(
    client: AsyncClient, export_dir, tmp_path: Path
) -> None:
    """Папку убрали или переместили — предупреждение, а не ошибка 500."""
    created = await create_case(
        client, case_number="41443203-171/2026", case_folder=str(tmp_path / "нет")
    )

    response = await client.post(f"/cases/{created['id']}/rosreestr-xml")
    assert response.status_code == 303
    assert "xml_error=" in response.headers["location"]

    page = await client.get(response.headers["location"])
    assert "Папка наследственного дела не найдена" in page.text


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
