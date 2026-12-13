"""Тесты экспорта наследственных дел из базы Access.

Две части. Разбор таблицы (build_cases) проверяется на обычном словаре —
без файла .mdb и без базы портала: отбор по году открытия, пропуск
удалённых и неполных строк, XML-поля Testator (реквизиты наследодателя)
и AddTestatorInfo (документ наследодателя) и запасной путь по колонкам.
Маршрут /cases/export проверяется через настоящий клиент: файл в настройках
и чтение базы подменяются (mdb в тестах нет), а дела пишутся в тестовую
базу портала — так видно и итог переноса, и пропуск уже скопированных дел.
"""
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from access_parser.access_parser import TYPE_MEMO
from httpx import AsyncClient

from app.modules.inheritance_export import mdb_memo
from app.modules.inheritance_export import reader
from app.modules.inheritance_export import service as export_service

EXPORT_URL = "/cases/export"
API = "/api/v1/cases"


# ------------------------------------------------- Строки таблицы Inheritance ---


def row(**overrides: Any) -> dict[str, Any]:
    """Строка таблицы Inheritance: открытое в 2026 году дело Иванова."""
    data: dict[str, Any] = {
        "Fio": "Иванов Иван Иванович",
        "CaseNumber": "12/2026",
        "CaseDate": "2026-01-15 00:00:00",
        "CaseCloseDate": None,
        "BirthDate": None,
        "DeathDate": None,
        "Deleted": False,
        "Testator": None,
        "AddTestatorInfo": None,
        "DraftState": None,
    }
    data.update(overrides)
    return data


def make_table(*rows: dict[str, Any]) -> dict[str, list[Any]]:
    """Таблица так, как её отдаёт AccessParser: имя колонки — список значений."""
    names = list({name: None for row_ in rows for name in row_})
    return {name: [row_.get(name) for row_ in rows] for name in names}


def as_parser_reads(text: str) -> str:
    """Текст базы в windows-1251 так, как его отдаёт AccessParser.

    Библиотека читает не-UTF-8 байты как latin-1, поэтому «Чоповда» приходит
    в виде «×îïîâäà» — ровно то, что видел нотариус в реестре после экспорта.
    """
    return text.encode("cp1251").decode("latin-1")



def test_takes_only_cases_opened_in_year() -> None:
    """Дела прошлых лет и помеченные удалёнными в реестр не попадают."""
    result = reader.build_cases(
        make_table(
            row(),
            row(CaseNumber="7/2025", CaseDate="2025-03-01 00:00:00"),
            row(CaseNumber="13/2026", Deleted=True),
            row(CaseNumber="14/2026", CaseDate="20240101"),
        ),
        year=2026,
    )

    assert result.total_rows == 4
    assert result.year_rows == 2
    assert result.deleted_rows == 1
    assert [case.case_number for case in result.cases] == ["12/2026"]


def test_builds_case_fields() -> None:
    """Дело заполняется из колонок: дата открытия, закрытие, открыт/закрыт."""
    result = reader.build_cases(
        make_table(
            row(CaseCloseDate="2026-04-20 00:00:00", BirthDate="1950-05-06 00:00:00"),
            row(CaseNumber="2/2026", Fio="Петрова Мария"),
        ),
        year=2026,
    )

    closed, opened = result.cases
    assert closed.case_start_date == date(2026, 1, 15)
    assert closed.case_end_date == date(2026, 4, 20)
    assert closed.deceased_birth_date == date(1950, 5, 6)
    assert closed.opened_flag is False
    assert opened.opened_flag is True
    assert opened.case_end_date is None
    # ФИО без отчества: две части, отчество пустое
    assert opened.deceased_middle_name is None


def test_reads_testator_xml() -> None:
    """Реквизиты наследодателя берутся из XML-поля Testator."""
    result = reader.build_cases(
        make_table(
            row(
                Testator=(
                    "<Testator><Fio>Сидоров Пётр Ильич</Fio>"
                    "<BirthDate>12.03.1940</BirthDate><BirthPlace>г. Москва</BirthPlace>"
                    "<DeathDate>05.01.2026</DeathDate><DeathAct>1234</DeathAct>"
                    "<DeathActDate>10.01.2026</DeathActDate>"
                    "<DeathActReg>Отдел ЗАГС</DeathActReg><Address>ул. Мира, 1</Address>"
                    "</Testator>"
                )
            )
        ),
        year=2026,
    )

    case = result.cases[0]
    assert case.deceased_last_name == "Сидоров"
    assert case.deceased_first_name == "Пётр"
    assert case.deceased_middle_name == "Ильич"
    assert case.deceased_birth_date == date(1940, 3, 12)
    assert case.deceased_birth_place == "г. Москва"
    assert case.deceased_death_date == date(2026, 1, 5)
    assert case.death_act_number == "1234"
    assert case.death_act_date == date(2026, 1, 10)
    assert case.death_act_authority == "Отдел ЗАГС"
    assert case.deceased_last_address == "ул. Мира, 1"


def test_reads_case_folder() -> None:
    """Папка наследственного дела — текст колонки DraftState.

    Значение приходит из базы в windows-1251 и восстанавливается так же, как
    ФИО: у дел, где заявка в ЕИС не заводилась, колонка пустая.
    """
    result = reader.build_cases(
        make_table(
            row(
                DraftState=as_parser_reads("Заявка на регистрацию дела создана"),
            ),
            row(CaseNumber="13/2026"),
        ),
        year=2026,
    )

    filled, empty = result.cases
    assert filled.draft_state == "Заявка на регистрацию дела создана"
    assert empty.draft_state is None


def document(code: str, **fields: str) -> str:
    """XML-поле AddTestatorInfo так, как оно лежит в базе Access.

    Поле начинается с XML-декларации и хранит вид документа кодом, а номер,
    орган выдачи и дату — отдельными тегами: ровно как у дел из Inheritance2024.
    """
    inner = "".join(f"<{tag}>{value}</{tag}>" for tag, value in fields.items())
    return (
        '<?xml version="1.0" encoding="windows-1251"?>\n'
        f"<AddTestatorInfo>\n<DocType>{code}</DocType>\n{inner}\n</AddTestatorInfo>\n"
    )


def test_reads_document_of_testator() -> None:
    """Документ наследодателя берётся из XML-поля AddTestatorInfo."""
    result = reader.build_cases(
        make_table(
            row(
                AddTestatorInfo=document(
                    "21",
                    DocNumber="8004 267556",
                    DocDist=as_parser_reads("Илишевским РОВД Республики Башкортостан"),
                    DocDate="18.04.2003",
                    DocCode="022-047",
                )
            )
        ),
        year=2026,
    )

    case = result.cases[0]
    assert case.document_name == "Паспорт гражданина Российской Федерации"
    assert case.document_number == "8004 267556"
    assert case.document_issued_by == "Илишевским РОВД Республики Башкортостан"
    assert case.document_issue_date == date(2003, 4, 18)


def test_document_type_code_becomes_name() -> None:
    """Код вида документа заменяется названием по справочнику ФНС.

    Незнакомый код не теряется: в карточку попадает «Документ, код 99»,
    чтобы нотариус уточнил название, а не остался с пустым полем.
    """
    result = reader.build_cases(
        make_table(
            row(CaseNumber="1/2026", AddTestatorInfo=document("22")),
            row(CaseNumber="2/2026", AddTestatorInfo=document(" 21 ")),
            row(CaseNumber="3/2026", AddTestatorInfo=document("99")),
        ),
        year=2026,
    )

    foreign, passport, unknown = result.cases
    assert foreign.document_name == (
        "Заграничный паспорт гражданина Российской Федерации"
    )
    assert passport.document_name == "Паспорт гражданина Российской Федерации"
    assert unknown.document_name == "Документ, код 99"


def test_empty_document_gives_empty_fields() -> None:
    """«Документ не заполнен» — все четыре реквизита пустые.

    У большинства дел из Access в поле лежит только <DocType>00</DocType>
    (или 0, или пустой тег): карточка показывает прочерки, а не «Документ, код 00».
    """
    result = reader.build_cases(
        make_table(
            row(CaseNumber="1/2026", AddTestatorInfo=document("00")),
            row(CaseNumber="2/2026", AddTestatorInfo=document("0")),
            row(
                CaseNumber="3/2026",
                AddTestatorInfo="<AddTestatorInfo></AddTestatorInfo>",
            ),
            row(CaseNumber="4/2026", AddTestatorInfo=None),
        ),
        year=2026,
    )

    assert len(result.cases) == 4
    for case in result.cases:
        assert case.document_name is None
        assert case.document_number is None
        assert case.document_issued_by is None
        assert case.document_issue_date is None


def test_document_with_partial_fields() -> None:
    """Незаполненные теги документа остаются пустыми, заполненные переносятся."""
    result = reader.build_cases(
        make_table(
            row(
                AddTestatorInfo=document(
                    "0",
                    DocNumber="  8004 171913  ",
                    DocDist="",
                    DocDate="12.05.2003",
                )
            )
        ),
        year=2026,
    )

    case = result.cases[0]
    assert case.document_name is None
    assert case.document_number == "8004 171913"
    assert case.document_issued_by is None
    assert case.document_issue_date == date(2003, 5, 12)


def test_broken_document_xml_does_not_stop_export() -> None:
    """Битый XML документа не ломает перенос: дело сохраняется без документа."""
    result = reader.build_cases(
        make_table(
            row(
                Testator="<Testator><Fio>Сидоров Пётр Ильич</Fio></Testator>",
                AddTestatorInfo="<AddTestatorInfo><DocType>21</DocNumber>",
            )
        ),
        year=2026,
    )

    assert result.invalid_rows == 0
    case = result.cases[0]
    assert case.deceased_last_name == "Сидоров"
    assert case.document_name is None
    assert case.document_number is None


def test_table_without_document_column() -> None:
    """В базе нет колонки AddTestatorInfo: дело переносится без документа."""
    table = make_table(row())
    del table["AddTestatorInfo"]

    result = reader.build_cases(table, year=2026)

    assert len(result.cases) == 1
    assert result.cases[0].document_name is None
    assert result.cases[0].document_issue_date is None


def test_document_taken_from_first_of_glued_documents() -> None:
    """Memo иногда склеен из двух документов: берём первый, остальное — мусор.

    Библиотека читает Memo потоком страниц, и у части записей Jet 3 в поле
    попадают данные следующей записи таблицы. Такой текст ElementTree не
    разбирает, поэтому реквизиты документа раньше терялись целиком.
    """
    glued = document(
        "21", DocNumber="8004 267556", DocDate="18.04.2003"
    ) + document("00")

    result = reader.build_cases(
        make_table(row(AddTestatorInfo=glued)), year=2026
    )

    case = result.cases[0]
    assert case.document_name == "Паспорт гражданина Российской Федерации"
    assert case.document_number == "8004 267556"
    assert case.document_issue_date == date(2003, 4, 18)


def test_memo_bytes_are_read_as_text() -> None:
    """Memo, пришедшее байтами, читается текстом, а не как «b'...'».

    Пустое Memo библиотека отдаёт пустыми байтами: раньше из них получалась
    строка «b''», поле документа считалось заполненным и в журнал писалась
    ошибка разбора XML.
    """
    xml = document(
        "21",
        DocNumber="8004 267556",
        DocDist="УВД г. Салавата",
    )

    filled = reader.build_cases(
        make_table(row(AddTestatorInfo=xml.encode("cp1251"))), year=2026
    )
    empty = reader.build_cases(
        make_table(row(CaseNumber="13/2026", AddTestatorInfo=b"")), year=2026
    )

    assert filled.cases[0].document_name == (
        "Паспорт гражданина Российской Федерации"
    )
    assert filled.cases[0].document_number == "8004 267556"
    assert filled.cases[0].document_issued_by == "УВД г. Салавата"
    assert empty.cases[0].document_name is None


class FakeTable:
    """Таблица AccessTable в объёме, нужном дочитыванию Memo-поля."""

    version = 3

    def __init__(self, value: object) -> None:
        self.parsed_table: dict[str, list[object]] = {"AddTestatorInfo": [value]}
        self.memo: bytes | None = None

    def _parse_memo(self, raw: bytes) -> str:
        self.memo = raw
        return "документ"


def memo_columns() -> dict[int, Any]:
    """Карта переменных колонок записи: две Memo-колонки, документ — вторая."""
    return {
        0: SimpleNamespace(col_name_str="Testator", type=TYPE_MEMO),
        1: SimpleNamespace(col_name_str="AddTestatorInfo", type=TYPE_MEMO),
    }


def memo_metadata() -> Any:
    """Метаданные записи: документ начинается с 4-го байта, метаданные — 2 байта."""
    return SimpleNamespace(
        variable_length_field_offsets=[0, 4],
        variable_length_jump_table=[],
        relative_metadata_end=2,
    )


def test_memo_fix_reads_last_column_of_long_record() -> None:
    """Конец последней колонки длинной записи считается от метаданных.

    Библиотека берёт его из однобайтового поля длины и теряет перенос через
    jump-таблицу: у записей длиннее 255 байт документ наследодателя оставался
    пустым. Настоящий конец колонки — начало метаданных записи.
    """
    table = FakeTable(b"")

    mdb_memo._read_last_column(table, b"0123456789", memo_metadata(), memo_columns())

    assert table.parsed_table["AddTestatorInfo"] == ["документ"]
    assert table.memo == b"4567"


def test_memo_fix_keeps_read_value() -> None:
    """Прочитанное библиотекой значение не перечитывается."""
    table = FakeTable("<AddTestatorInfo/>")

    mdb_memo._read_last_column(table, b"0123456789", memo_metadata(), memo_columns())

    assert table.parsed_table["AddTestatorInfo"] == ["<AddTestatorInfo/>"]
    assert table.memo is None


def test_memo_fix_does_not_stack_wrappers() -> None:
    """Повторное включение исправления не ставит вторую обёртку."""
    table_class = mdb_memo.parser_module.AccessTable

    mdb_memo.enable_memo_fix()
    patched = table_class._parse_dynamic_length_data
    mdb_memo.enable_memo_fix()

    assert getattr(patched, mdb_memo.PATCHED_FLAG, False) is True
    assert table_class._parse_dynamic_length_data is patched


def test_restores_windows_1251_text() -> None:
    """Текст cp1251, прочитанный библиотекой как latin-1, возвращается в русский.

    Проверяются и ФИО из колонки, и все реквизиты из XML-поля Testator: орган,
    выдавший акт, место рождения и последний адрес наследодателя.
    """
    result = reader.build_cases(
        make_table(
            row(
                Fio=as_parser_reads("Чоповда Виталий Михайлович"),
                Testator=(
                    "<Testator>"
                    f"<Fio>{as_parser_reads('Комиссарова Анна Витальевна')}</Fio>"
                    "<BirthPlace>"
                    f"{as_parser_reads('Республика Башкортостан, г. Салават')}"
                    "</BirthPlace>"
                    "<DeathActReg>"
                    f"{as_parser_reads('Отделом ЗАГС г. Салават')}"
                    "</DeathActReg>"
                    f"<Address>{as_parser_reads('ул. Первомайская, дом 4')}</Address>"
                    "</Testator>"
                ),
            ),
            # Вторая строка пришла обычным UTF-8: её перекодировать не нужно
            row(CaseNumber="13/2026", Fio="Иванов Иван Иванович"),
        ),
        year=2026,
    )

    restored, correct = result.cases
    assert restored.deceased_last_name == "Комиссарова"
    assert restored.deceased_first_name == "Анна"
    assert restored.deceased_middle_name == "Витальевна"
    assert restored.deceased_birth_place == "Республика Башкортостан, г. Салават"
    assert restored.death_act_authority == "Отделом ЗАГС г. Салават"
    assert restored.deceased_last_address == "ул. Первомайская, дом 4"
    assert correct.deceased_last_name == "Иванов"


def test_broken_testator_falls_back_to_columns() -> None:
    """Битый XML не ломает перенос: данные берутся из колонок таблицы."""
    result = reader.build_cases(
        make_table(
            row(
                Testator="<Testator><Fio>Сидоров",
                BirthDate="1940-03-12 00:00:00",
                DeathDate="2026-01-05 00:00:00",
            )
        ),
        year=2026,
    )

    assert result.invalid_rows == 0
    case = result.cases[0]
    assert case.deceased_last_name == "Иванов"
    assert case.deceased_birth_date == date(1940, 3, 12)
    assert case.deceased_death_date == date(2026, 1, 5)


def test_counts_incomplete_rows() -> None:
    """Строки без номера, ФИО и с одной фамилией считаются, но не переносятся."""
    result = reader.build_cases(
        make_table(
            row(CaseNumber="  "),
            row(CaseNumber="15/2026", Fio=None),
            row(CaseNumber="16/2026", Fio="Иванов"),
        ),
        year=2026,
    )

    assert result.year_rows == 3
    assert result.cases == []
    assert result.invalid_rows == 3
    assert "не указан номер дела" in result.errors[0]
    assert "Строка 1" in result.errors[0]
    assert "не указано ФИО наследодателя" in result.errors[1]
    assert "Дело 16/2026" in result.errors[2]


def test_requires_table_columns() -> None:
    """Без обязательных колонок файл не разобрать: понятная ошибка."""
    table = make_table(row())
    del table["CaseCloseDate"]

    with pytest.raises(reader.MdbReadError) as excinfo:
        reader.build_cases(table, year=2026)

    assert "CaseCloseDate" in str(excinfo.value)


def test_empty_year_gives_no_cases() -> None:
    """Год без дел — пустой результат, а не ошибка."""
    result = reader.build_cases(make_table(row()), year=2027)

    assert result.year == 2027
    assert result.total_rows == 1
    assert result.year_rows == 0
    assert result.cases == []
    assert result.errors == []


def test_missing_file_is_reported(tmp_path: Path) -> None:
    """Несуществующий файл базы: чтение объясняет, что делать."""
    with pytest.raises(reader.MdbReadError) as excinfo:
        reader.read_cases(tmp_path / "cases.mdb", 2026)

    assert "не найден" in str(excinfo.value)


# ------------------------------------------------- Источник импорта (service) ---


# Начало файла базы Access 97–2003: служебные байты и сигнатура Standard Jet DB
MDB_HEADER = b"\x00\x01\x00\x00Standard Jet DB\x00" + b"\x00" * 64


def make_mdb_file(tmp_path: Path, name: str = "Inheritance2024.mdb") -> Path:
    """Файл базы Access для проверки пути: сигнатура есть, таблиц нет."""
    path = tmp_path / name
    path.write_bytes(MDB_HEADER)
    return path


def test_source_path_is_checked_and_saved(
    export_dir: Path, tmp_path: Path
) -> None:
    """Проверенный путь сохраняется вместе со сведениями о проверке."""
    database = make_mdb_file(tmp_path)

    path, error = export_service.validate_source_path(str(database))

    assert (path, error) == (database, None)
    assert export_service.remember_source_path(path, rows=23184) is None
    assert export_service.get_source_path() == str(database)

    status = export_service.get_status()
    assert status.source_available is True
    assert status.source_rows == 23184
    assert status.source_size_text == "84 Б"


def test_source_path_requires_full_path(export_dir: Path) -> None:
    """Имя файла без папки не принимается: путь проверяется на портале."""
    path, error = export_service.validate_source_path("Inheritance2024.mdb")

    assert path is None
    assert "полный путь" in error


def test_source_path_rejects_missing_file(
    export_dir: Path, tmp_path: Path
) -> None:
    """Несуществующий файл: понятная ошибка с подсказкой про компьютер портала."""
    path, error = export_service.validate_source_path(
        str(tmp_path / "net-takogo.mdb")
    )

    assert path is None
    assert "не найден" in error
    assert "компьютере" in error


def test_source_path_rejects_other_format(
    export_dir: Path, tmp_path: Path
) -> None:
    """Файл не .mdb не принимается даже с сигнатурой Access."""
    other = tmp_path / "spisok.txt"
    other.write_bytes(MDB_HEADER)

    path, error = export_service.validate_source_path(str(other))

    assert path is None
    assert ".mdb" in error


def test_source_path_rejects_not_access(
    export_dir: Path, tmp_path: Path
) -> None:
    """Файл .mdb без сигнатуры Access не принимается."""
    fake = tmp_path / "Inheritance2024.mdb"
    fake.write_bytes(b"plain text")

    path, error = export_service.validate_source_path(str(fake))

    assert path is None
    assert "не похож" in error


def test_source_path_rejects_empty_file(
    export_dir: Path, tmp_path: Path
) -> None:
    """Пустой файл не принимается: в нём нет таблицы дел."""
    empty = tmp_path / "empty.mdb"
    empty.write_bytes(b"")

    path, error = export_service.validate_source_path(str(empty))

    assert path is None
    assert "пустой" in error


def test_resolve_source_prefers_saved_path(
    export_dir: Path, tmp_path: Path
) -> None:
    """Файл по пути важнее копии: импорт читает актуальную базу."""
    database = make_mdb_file(tmp_path)
    export_service.save_export(MDB_HEADER, "nasledstvo.mdb")
    export_service.remember_source_path(database, rows=1)

    source = export_service.resolve_source()

    assert source is not None
    assert source.from_path is True
    assert source.path == database
    assert source.file_name == database.name


def test_resolve_source_falls_back_to_copy(
    export_dir: Path, tmp_path: Path
) -> None:
    """Файл по пути исчез — импорт берёт резервную копию."""
    database = make_mdb_file(tmp_path)
    export_service.save_export(MDB_HEADER, "nasledstvo.mdb")
    export_service.remember_source_path(database, rows=1)
    database.unlink()

    source = export_service.resolve_source()

    assert source is not None
    assert source.from_path is False
    assert source.file_name == "nasledstvo.mdb"
    assert source.path == export_dir / export_service.EXPORT_FILE_NAME


def test_resolve_source_is_empty_without_files(export_dir: Path) -> None:
    """Ни пути, ни копии — импорту нечего читать."""
    assert export_service.resolve_source() is None


def test_copy_from_source_updates_copy(
    export_dir: Path, tmp_path: Path
) -> None:
    """Копия из файла по пути создаётся без браузера и не отстаёт от файла."""
    database = make_mdb_file(tmp_path)
    export_service.remember_source_path(database, rows=1)

    assert export_service.copy_from_source() is None

    copy_path = export_dir / export_service.EXPORT_FILE_NAME
    assert copy_path.read_bytes() == MDB_HEADER
    status = export_service.get_status()
    assert status.uploaded is True
    assert status.file_name == database.name
    assert status.copy_stale is False


def test_copy_is_stale_after_source_changes(
    export_dir: Path, tmp_path: Path
) -> None:
    """Файл изменился после копирования — раздел настроек это показывает."""
    database = make_mdb_file(tmp_path)
    export_service.remember_source_path(database, rows=1)
    export_service.copy_from_source()

    with database.open("ab") as file:
        file.write(b"new cases")

    assert export_service.get_status().copy_stale is True


def test_uploaded_copy_has_unknown_staleness(
    export_dir: Path, tmp_path: Path
) -> None:
    """Копия из браузера: сведения о файле неизвестны — «устарела» не выдумываем."""
    database = make_mdb_file(tmp_path)
    export_service.remember_source_path(database, rows=1)
    export_service.save_export(MDB_HEADER, "nasledstvo.mdb")

    assert export_service.get_status().copy_stale is None


def test_delete_source_path_keeps_copy(
    export_dir: Path, tmp_path: Path
) -> None:
    """«Забыть файл» убирает только путь: резервная копия остаётся."""
    database = make_mdb_file(tmp_path)
    export_service.remember_source_path(database, rows=1)
    export_service.save_export(MDB_HEADER, "nasledstvo.mdb")

    export_service.delete_source_path()

    assert export_service.get_source_path() is None
    assert (export_dir / export_service.EXPORT_FILE_NAME).is_file()


# ------------------------------------------------- Маршрут /cases/export ---


def use_export_file(
    monkeypatch: pytest.MonkeyPatch,
    *rows: dict[str, Any],
    uploaded: bool = True,
    source_path: str | None = None,
    source_available: bool = True,
) -> Path:
    """Подменяет источники и чтение базы: экспорт видит ровно эти строки.

    ``source_path`` — путь к файлу базы в настройках: страница показывает его
    как основной источник. Возвращает путь, который получит разборщик.
    """
    path = Path(source_path) if source_path else Path("cases.mdb")
    monkeypatch.setattr(
        export_service,
        "get_status",
        lambda: export_service.InheritanceExportStatus(
            uploaded=uploaded,
            file_name="cases.mdb" if uploaded else None,
            size_text="1,2 МБ" if uploaded else None,
            uploaded_at="09.12.2026 14:05" if uploaded else None,
            source_path=source_path,
            source_available=source_path is not None and source_available,
            source_size_text="48,8 МБ" if source_path else None,
            source_modified_at="09.12.2026 15:40" if source_path else None,
        ),
    )
    monkeypatch.setattr(
        export_service,
        "resolve_source",
        lambda: (
            export_service.SourceFile(
                path=path,
                file_name="cases.mdb",
                size_text="1,2 МБ",
                modified_at="09.12.2026 14:05",
                from_path=source_path is not None,
            )
            if uploaded
            else None
        ),
    )
    monkeypatch.setattr(
        reader,
        "read_cases",
        lambda path, year: reader.build_cases(make_table(*rows), year),
    )
    return path


async def test_export_requires_login(anon_client: AsyncClient) -> None:
    """Страница импорта и запуск переноса закрыты входом в портал."""
    for method in ("GET", "POST"):
        response = await anon_client.request(method, EXPORT_URL)
        assert response.status_code == 303, (method, response.text)
        assert response.headers["location"] == "/auth/login"


async def test_export_page_shows_uploaded_file(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """На странице видно, какой файл из настроек будет источником дел."""
    use_export_file(monkeypatch, row())

    response = await client.get(EXPORT_URL)

    assert response.status_code == 200
    assert "cases.mdb" in response.text
    assert "За какой год" in response.text


async def test_import_page_has_sync_indicator(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Страница «Импорт наследственных дел»: кнопка и спиннер слева от неё.

    Индикатор — тот же, что у «Проверить почту»: место под спиннер
    зарезервировано в разметке (.sync-loader), поэтому при отправке формы
    кнопки не сдвигаются; класс is-visible ставит js/form-sync.js.
    """
    use_export_file(monkeypatch, row())

    response = await client.get(EXPORT_URL)

    assert response.status_code == 200
    text = response.text
    assert "Импорт наследственных дел" in text
    assert "Выполнить импорт" in text
    assert "Выполнить экспорт" not in text
    assert "data-sync-form" in text
    assert 'class="sync-loader"' in text
    assert "data-sync-loader" in text
    assert text.index("data-sync-loader") < text.index("Выполнить импорт")
    assert "js/form-sync.js" in text


async def test_export_page_shows_saved_path(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """На странице видно, из какого файла на компьютере портала читаются дела."""
    source_path = r"C:\Notary\Inheritance2024.mdb"
    use_export_file(monkeypatch, row(), source_path=source_path)

    response = await client.get(EXPORT_URL)

    assert response.status_code == 200
    assert source_path in response.text
    assert "48,8 МБ" in response.text


async def test_export_page_falls_back_to_copy(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Файл по пути недоступен: страница предупреждает и показывает копию."""
    source_path = r"C:\Notary\Inheritance2024.mdb"
    use_export_file(
        monkeypatch, row(), source_path=source_path, source_available=False
    )

    response = await client.get(EXPORT_URL)

    assert response.status_code == 200
    assert "Файл по пути недоступен" in response.text
    assert "Резервная копия: cases.mdb" in response.text


async def test_export_reads_file_from_saved_path(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Импорт читает файл по сохранённому пути, а не резервную копию."""
    source_path = r"C:\Notary\Inheritance2024.mdb"
    use_export_file(monkeypatch, row(), source_path=source_path)

    paths: list[Path] = []

    def read_cases(path: Path, year: int) -> reader.ReadResult:
        paths.append(path)
        return reader.build_cases(make_table(row()), year)

    monkeypatch.setattr(reader, "read_cases", read_cases)

    response = await client.post(EXPORT_URL, data={"year": "2026"})

    assert response.status_code == 200
    assert "Добавлено дел: 1" in response.text
    assert paths == [Path(source_path)]
    assert f"Прочитан файл: {source_path}" in response.text


async def test_export_page_without_file(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Файл не загружен — страница подсказывает, где его выбрать."""
    use_export_file(monkeypatch, uploaded=False)

    response = await client.get(EXPORT_URL)

    assert response.status_code == 200
    assert "Файл данных для экспорта не загружен" in response.text


async def test_export_rejects_bad_year(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Год вне 1900–2100 не принимается, дела не переносятся."""
    use_export_file(monkeypatch, row())

    response = await client.post(EXPORT_URL, data={"year": "26"})

    assert response.status_code == 200
    assert "Укажите год экспорта" in response.text
    assert "Добавлено дел" not in response.text


async def test_export_without_file_reports_error(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Экспорт без загруженного файла: понятная ошибка вместо падения."""
    use_export_file(monkeypatch, uploaded=False)

    response = await client.post(EXPORT_URL, data={"year": "2026"})

    assert response.status_code == 200
    assert "Файл данных для экспорта не загружен" in response.text
    assert "Настройки" in response.text


async def test_export_adds_cases_of_year(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Дела выбранного года появляются в реестре, чужие годы не переносятся."""
    use_export_file(
        monkeypatch,
        row(),
        row(CaseNumber="13/2026", Fio="Сидоров Пётр Ильич"),
        row(CaseNumber="7/2025", CaseDate="2025-03-01 00:00:00"),
    )

    response = await client.post(EXPORT_URL, data={"year": "2026"})

    assert response.status_code == 200
    assert "Добавлено дел: 2" in response.text
    assert "уже были скопированы: 0" in response.text

    registry = (await client.get("/cases/")).text
    assert "Иванов" in registry
    assert "Сидоров" in registry
    assert "7/2025" not in registry


async def test_export_saves_testator_document(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Документ наследодателя из XML-поля доходит до карточки дела.

    Путь целиком: XML-поле AddTestatorInfo → строка реестра → карточка, где
    вид документа показан названием, а дата выдачи — в формате дд.мм.гггг.
    """
    use_export_file(
        monkeypatch,
        row(
            AddTestatorInfo=document(
                "21",
                DocNumber="8004 267556",
                DocDist="УВД г. Салавата Респ. Башкортостан",
                DocDate="18.04.2003",
            )
        ),
    )

    exported = await client.post(EXPORT_URL, data={"year": "2026"})
    assert "Добавлено дел: 1" in exported.text

    registry = (await client.get(API)).json()
    card = await client.get(f"/cases/{registry['items'][0]['id']}")

    assert card.status_code == 200
    assert "Паспорт гражданина Российской Федерации" in card.text
    assert "8004 267556" in card.text
    assert "УВД г. Салавата Респ. Башкортостан" in card.text
    assert "18.04.2003" in card.text


async def test_export_saves_draft_state(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Состояние заявки в ЕИС доходит из базы Access до строки реестра.

    Колонка DraftState → ``draft_state`` в API. В карточке это служебное поле
    не показывается — ни на вкладке «Подробно», ни на «Запросы»: там строка
    «Папка наследственного дела» (``case_folder``), другое сведение.
    """
    use_export_file(monkeypatch, row(DraftState="Заявка на регистрацию дела создана"))

    exported = await client.post(EXPORT_URL, data={"year": "2026"})
    assert "Добавлено дел: 1" in exported.text

    registry = (await client.get(API)).json()
    case_id = registry["items"][0]["id"]
    body = (await client.get(f"{API}/{case_id}")).json()
    assert body["draft_state"] == "Заявка на регистрацию дела создана"

    requests_tab = await client.get(f"/cases/{case_id}?tab=requests")
    assert requests_tab.status_code == 200
    assert "Папка наследственного дела" in requests_tab.text
    assert "Заявка на регистрацию дела создана" not in requests_tab.text

    details_tab = await client.get(f"/cases/{case_id}")
    assert "Заявка на регистрацию дела создана" not in details_tab.text


async def test_export_updates_draft_state(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Повторный экспорт обновляет состояние заявки уже скопированного дела.

    Состояние заявки в ЕИС меняется («создана» → «передана в ЕИС»): дело не
    дублируется, а пустое значение из файла записанное не стирает.
    """
    use_export_file(monkeypatch, row(DraftState="Заявка на регистрацию дела создана"))
    first = await client.post(EXPORT_URL, data={"year": "2026"})
    assert "Добавлено дел: 1" in first.text

    use_export_file(monkeypatch, row(DraftState="Заявка передана в ЕИС"))
    second = await client.post(EXPORT_URL, data={"year": "2026"})
    assert "Добавлено дел: 0" in second.text
    assert "уже были скопированы: 1" in second.text
    assert "Обновлена папка наследственного дела: 1" in second.text

    registry = (await client.get(API)).json()
    assert registry["total"] == 1
    case_id = registry["items"][0]["id"]
    body = (await client.get(f"{API}/{case_id}")).json()
    assert body["draft_state"] == "Заявка передана в ЕИС"

    # В файле состояние пустое: уже записанное значение остаётся
    use_export_file(monkeypatch, row())
    third = await client.post(EXPORT_URL, data={"year": "2026"})
    assert "Обновлена папка наследственного дела: " not in third.text
    body = (await client.get(f"{API}/{case_id}")).json()
    assert body["draft_state"] == "Заявка передана в ЕИС"


async def test_export_skips_already_copied_cases(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Повторный экспорт того же года дублей не создаёт."""
    use_export_file(monkeypatch, row(), row(CaseNumber="13/2026"))

    first = await client.post(EXPORT_URL, data={"year": "2026"})
    assert "Добавлено дел: 2" in first.text

    second = await client.post(EXPORT_URL, data={"year": "2026"})
    assert second.status_code == 200
    assert "Добавлено дел: 0" in second.text
    assert "уже были скопированы: 2" in second.text

    registry = await client.get(API)
    assert registry.json()["total"] == 2


async def test_export_skips_case_number_conflict(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Номер занят делом другого наследодателя: строка пропускается в отчёт."""
    created = await client.post(
        API,
        json={
            "case_number": "12/2026",
            "deceased_last_name": "Петров",
            "deceased_first_name": "Пётр",
        },
    )
    assert created.status_code == 201, created.text
    use_export_file(monkeypatch, row())

    response = await client.post(EXPORT_URL, data={"year": "2026"})

    assert response.status_code == 200
    assert "Добавлено дел: 0" in response.text
    assert "другой наследодатель): 1" in response.text

    registry = await client.get(API)
    body = registry.json()
    assert body["total"] == 1
    assert body["items"][0]["deceased_last_name"] == "Петров"


async def test_registry_has_export_button(client: AsyncClient) -> None:
    """Кнопка «Импорт» стоит в шапке реестра рядом с «Добавить дело»."""
    response = await client.get("/cases/")

    assert response.status_code == 200
    assert 'class="registry-actions"' in response.text
    assert f'href="{EXPORT_URL}"' in response.text
    assert "Добавить дело" in response.text
