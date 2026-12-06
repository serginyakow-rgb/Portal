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
        "case_start_date",
        "opened_flag",
    }

    tail = await client.get(API, params={"limit": 2, "offset": 2})
    assert [item["case_number"] for item in tail.json()["items"]] == ["03/2026"]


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
    """Список дел: заголовок раздела, таблица и строка дела."""
    await create_case(client, case_number="07/2026")
    response = await client.get("/cases/")
    assert response.status_code == 200
    text = response.text
    assert "Наследственные дела" in text
    assert "<table" in text
    assert "07/2026" in text
    assert "Всего: 1" in text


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
