"""Тесты универсального просмотра PDF из сохранённого файла.

Проверяются сервис ``app/services/file_preview.py`` (подпись и срок ссылки,
выбор PDF в ZIP) и общий маршрут ``GET /files/archive-pdf``, которым
пользуется карточка ответа Росреестра и может пользоваться любой раздел.
"""
import io
import zipfile
from pathlib import Path

from httpx import AsyncClient

from app.services import file_preview

PDF = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"
DOCUMENT = "Документ 02:59:0000000:1 ЭП.pdf"
NOTICE = "Уведомление о получении ответа 11.12.2026 ЭП.pdf"
ROUTE = "/files/archive-pdf"


def zip_bytes(files: dict[str, bytes]) -> bytes:
    """ZIP с указанными элементами — конверт выгрузки с документом."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def archive(
    tmp_path: Path, files: dict[str, bytes], name: str = "response.zip"
) -> Path:
    """Файл архива во временной папке теста."""
    target = tmp_path / name
    target.write_bytes(zip_bytes(files))
    return target


# ------------------------------------------- Подпись ссылки и PDF в архиве ---


def test_token_roundtrip_and_expiry(tmp_path: Path) -> None:
    """Токен возвращает тот же файл; подделанный и просроченный — None."""
    path = tmp_path / "doc.pdf"
    path.write_bytes(PDF)

    token = file_preview.sign_path(path)
    assert file_preview.verify_token(token) == path.resolve()

    encoded, _, signature = token.partition(".")
    tampered = f"{encoded[:-1]}{'A' if encoded[-1] != 'A' else 'B'}.{signature}"
    assert file_preview.verify_token(tampered) is None
    assert file_preview.verify_token(f"{encoded}.{signature[:-1]}0") is None
    assert file_preview.verify_token("") is None
    assert file_preview.verify_token("мусор") is None

    assert file_preview.verify_token(file_preview.sign_path(path, ttl_seconds=-1)) is None
    missing = tmp_path / "нет.pdf"
    assert file_preview.verify_token(file_preview.sign_path(missing)) is None


def test_token_keeps_zip_member(tmp_path: Path) -> None:
    """Запись архива входит в подписанные данные: подмена ломает подпись."""
    path = tmp_path / "response.zip"
    path.write_bytes(b"PK\\x03\\x04zip")

    token = file_preview.sign_path(path, member=DOCUMENT)
    assert file_preview.verify_target(token) == (path.resolve(), DOCUMENT)
    # Старая ссылка без записи — пустой member, показывается первый PDF
    assert file_preview.verify_target(file_preview.sign_path(path)) == (
        path.resolve(),
        "",
    )
    assert file_preview.verify_token(token) == path.resolve()

    # Подменённая запись архива — подпись не сходится
    encoded, _, signature = token.partition(".")
    payload = f"{file_preview._decode(encoded).splitlines()[0]}\\n{NOTICE}"
    forged = f"{file_preview._encode(payload)}.{signature}"
    assert file_preview.verify_target(forged) is None


def test_pdf_from_zip_prefers_document_over_notice(tmp_path: Path) -> None:
    """Из двух PDF берётся документ, служебное уведомление — только запасной."""
    path = archive(tmp_path, {NOTICE: b"notice", DOCUMENT: PDF})
    assert file_preview.pdf_names(path) == [DOCUMENT[:-4], NOTICE[:-4]]

    found = file_preview.pdf_from_file(path)
    assert found is not None
    name, data = found
    assert name == DOCUMENT[:-4]
    assert data == PDF

    only_notice = archive(tmp_path, {NOTICE: b"notice"}, name="notice.zip")
    assert file_preview.pdf_names(only_notice) == [NOTICE[:-4]]


def test_pdf_from_file_without_pdf(tmp_path: Path) -> None:
    """ZIP без PDF, «голый» XML и битый архив — показывать нечего."""
    empty = archive(tmp_path, {"report.xml": b"<extract/>"})
    assert file_preview.pdf_names(empty) == []
    assert file_preview.pdf_from_file(empty) is None
    assert file_preview.preview_url(empty) is None

    xml = tmp_path / "answer.xml"
    xml.write_bytes(b"<extract/>")
    assert file_preview.pdf_names(xml) == []
    assert file_preview.pdf_from_file(xml) is None

    broken = tmp_path / "broken.zip"
    broken.write_bytes(b"PK\x03\x04broken")
    assert file_preview.pdf_names(broken) == []
    assert file_preview.pdf_from_file(broken) is None

    assert file_preview.preview_url(None) is None


def test_pdf_file_and_preview_url(tmp_path: Path) -> None:
    """Отдельный PDF отдаётся целиком, ссылка ведёт на общий маршрут."""
    path = tmp_path / "Документ ЭП.pdf"
    path.write_bytes(PDF)

    assert file_preview.pdf_from_file(path) == ("Документ ЭП", PDF)
    url = file_preview.preview_url(path)
    assert url is not None
    assert url.startswith(f"{ROUTE}?token=")
    assert file_preview.content_disposition("Документ ЭП").startswith("inline;")


def test_pdf_links_and_member_selection(tmp_path: Path) -> None:
    """У каждого PDF архива своя подписанная ссылка и своя запись в токене."""
    path = archive(tmp_path, {NOTICE: b"notice", DOCUMENT: PDF})
    links = file_preview.pdf_links(path)
    # Порядок тот же, что у списка файлов: документ раньше уведомления
    assert [label for label, _ in links] == [DOCUMENT[:-4], NOTICE[:-4]]
    assert all(url.startswith(f"{ROUTE}?token=") for _, url in links)
    tokens = [url.split("token=", 1)[1] for _, url in links]
    assert tokens[0] != tokens[1]
    assert file_preview.verify_target(tokens[0]) == (path.resolve(), DOCUMENT)
    assert file_preview.verify_target(tokens[1]) == (path.resolve(), NOTICE)

    # Запись из ссылки отдаёт именно её PDF, а не первый попавшийся
    assert file_preview.pdf_from_file(path, NOTICE) == (NOTICE[:-4], b"notice")
    assert file_preview.pdf_from_file(path, DOCUMENT) == (DOCUMENT[:-4], PDF)
    # Записи нет в архиве или она не PDF — показывать нечего
    assert file_preview.pdf_from_file(path, "report.xml") is None
    assert file_preview.pdf_from_file(path, "нет.pdf") is None
    # Без записи — прежний выбор: документ раньше уведомления
    assert file_preview.pdf_from_file(path)[0] == DOCUMENT[:-4]

    # Один PDF в архиве: ссылка одна, запись архива в ней та же
    only = archive(tmp_path, {DOCUMENT: PDF}, name="only.zip")
    one = file_preview.pdf_links(only)
    assert [label for label, _ in one] == [DOCUMENT[:-4]]
    assert file_preview.verify_target(one[0][1].split("token=", 1)[1]) == (
        only.resolve(),
        DOCUMENT,
    )

    # Отдельный PDF: одна пара с пустой записью — файл отдаётся целиком
    single = tmp_path / "Документ ЭП.pdf"
    single.write_bytes(PDF)
    pair = file_preview.pdf_links(single)
    assert [label for label, _ in pair] == ["Документ ЭП"]
    assert file_preview.verify_target(pair[0][1].split("token=", 1)[1]) == (
        single.resolve(),
        "",
    )

    assert file_preview.pdf_links(None) == []
    assert file_preview.pdf_links(tmp_path / "нет.zip") == []


# ----------------------------------------------- Маршрут /files/archive-pdf ---


async def test_archive_pdf_opens_inline(client: AsyncClient, tmp_path: Path) -> None:
    """PDF из архива открывается во вкладке: 200, application/pdf, inline."""
    path = archive(tmp_path, {DOCUMENT: PDF})
    token = file_preview.sign_path(path)

    page = await client.get(ROUTE, params={"token": token})
    assert page.status_code == 200
    assert page.headers["content-type"] == "application/pdf"
    assert page.headers["content-disposition"].startswith("inline;")
    assert "filename*=UTF-8''" in page.headers["content-disposition"]
    assert page.content == PDF


async def test_archive_pdf_404_for_bad_token_and_empty_zip(
    client: AsyncClient, tmp_path: Path
) -> None:
    """Подделанная ссылка и архив без PDF — 404 с понятным сообщением."""
    assert (await client.get(ROUTE, params={"token": "мусор"})).status_code == 404

    path = archive(tmp_path, {"report.xml": b"<extract/>"})
    token = file_preview.sign_path(path)
    page = await client.get(ROUTE, params={"token": token})
    assert page.status_code == 404
    assert "PDF" in page.text


async def test_archive_pdf_opens_member_from_link(
    client: AsyncClient, tmp_path: Path
) -> None:
    """Ссылка с записью архива отдаёт выбранный PDF; чужая запись — 404."""
    path = archive(tmp_path, {NOTICE: b"notice", DOCUMENT: PDF})
    links = dict(file_preview.pdf_links(path))
    token = links[NOTICE[:-4]].split("token=", 1)[1]

    page = await client.get(ROUTE, params={"token": token})
    assert page.status_code == 200
    assert page.headers["content-type"] == "application/pdf"
    assert page.content == b"notice"

    # Запись не из PDF архива по честно подписанной ссылке — 404
    foreign = file_preview.sign_path(path, member="report.xml")
    assert (await client.get(ROUTE, params={"token": foreign})).status_code == 404


async def test_archive_pdf_requires_login(
    anon_client: AsyncClient, tmp_path: Path
) -> None:
    """Без сессии портала вкладка просмотра ведёт на форму входа."""
    token = file_preview.sign_path(archive(tmp_path, {DOCUMENT: PDF}))
    response = await anon_client.get(ROUTE, params={"token": token})
    assert response.status_code == 303
    assert response.headers["location"] == "/auth/login"
