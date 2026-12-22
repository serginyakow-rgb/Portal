"""Тесты раздела «Ответы из Росреестра».

Проверяются правила классификации (9 схем → 7 типов: два вида выписок после
регистрации различаются структурой XML), разбор синтетических
ZIP/XML, реальные архивы из папки Test (если она есть), импорт в тестовую
базу, автопривязка по ФИО и кадастровому номеру, ручная привязка/отвязка,
JSON-API и HTML-страницы. Почта в тестах не поднимается: IMAP подменяется.
"""
import email
import io
import re
import zipfile
from datetime import date, datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, unquote, unquote_plus, urlparse

import pytest
from httpx import AsyncClient
from sqlalchemy import text, update
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
)

from app.adapters import mail_receiver, rosreestr_fingerprint
from app.adapters.mail_receiver import MailAttachment, MailFetchResult
from app.adapters.rosreestr_parser import (
    AFTER_REG_DOC_TYPES,
    ParseError,
    parse_attachment,
    pdf_document,
    rename_after_reg_members,
    rename_after_reg_new_members,
)
from app.adapters.rosreestr_rules import (
    DISPLAY_TITLES,
    DOC_TYPE_CADASTRAL,
    DOC_TYPE_DOCUMENTS,
    DOC_TYPE_EXTRACT,
    DOC_TYPE_PERSON_RIGHTS,
    DOC_TYPE_RIGHTS_AFTER_REG,
    DOC_TYPE_RIGHTS_AFTER_REG_NEW,
    DOC_TYPE_RIGHTS_EXTRACT,
    DOCUMENT_TYPES,
    FILTER_DOC_TYPES,
    FILTER_DOCUMENT_TYPES,
    ROOT_TAG_MAP,
    display_name,
    filter_doc_type,
)
from app.models.case import Case
from app.models.rosreestr import Property, RosreestrResponse
from app.repositories import rosreestr_repository as repository
from app.services import (
    file_preview,
    mail_settings,
    rosreestr_files,
    rosreestr_response_service,
)

API = "/api/v1/rosreestr"
TEST_ARCHIVES = Path("Test")
# Реальные уведомления без XML (только печатная форма PDF) для проверки имён
PDF_ARCHIVES = Path("test-zip")
# Дата создания PDF в этих архивах — свойства ZIP-записи («Создан»)
PDF_ZIP_DATE = (2026, 12, 11, 9, 33, 50)

# Синтетическая справка о правах: ФИО строкой, объект и доля внутри записи
SPRAVKA_XML = """<?xml version="1.0" encoding="utf-8"?>
<extract_rights_individ_available_real_estate_objects>
  <details_request>
    <right_holder>Иванов Иван Иванович; дата рождения: 01.02.1980; Паспорт 8000 № 000000</right_holder>
  </details_request>
  <base_data>
    <room_records>
      <room_record>
        <object><common_data>
          <type><value>Помещение</value></type>
          <cad_number>02:59:000000:1</cad_number>
        </common_data></object>
        <address_room><address><address>
          <readable_address>Республика Башкортостан, г. Салават, ул. Ленина, д. 1, кв. 2</readable_address>
        </address></address></address_room>
        <right_record><right_data>
          <share_description>1/2</share_description>
        </right_data></right_record>
      </room_record>
    </room_records>
  </base_data>
</extract_rights_individ_available_real_estate_objects>
"""

# Синтетическая выписка о правах: ФИО полями, доля в right_records.
# Номер регистрации в верхних реквизитах — признак обычной выписки из ЕГРН
# о правах: без него корень extract_base_params_room читается как выписка
# после регистрации старого формата (см. rosreestr_rules.AFTER_REG_*).
VYPISKA_XML = """<?xml version="1.0" encoding="utf-8"?>
<extract_base_params_room>
  <details_request/>
  <details_statement>
    <group_top_requisites>
      <registration_number>КУВИ-001/2026-1</registration_number>
    </group_top_requisites>
  </details_statement>
  <room_record>
    <object><common_data>
      <type><value>room_record</value></type>
      <cad_number>02:59:000000:2</cad_number>
    </common_data></object>
    <params><type><value>Квартира</value></type></params>
    <address_room><address><address>
      <readable_address>Республика Башкортостан, г. Салават, ул. Мира, д. 3, кв. 4</readable_address>
    </address></address></address_room>
  </room_record>
  <right_records>
    <right_record>
      <right_data>
        <right_type><value>Общая долевая собственность</value></right_type>
        <shares><share><numerator>1</numerator><denominator>3</denominator></share></shares>
      </right_data>
      <right_holders><right_holder><individual>
        <surname>Петров</surname><name>Пётр</name><patronymic>Петрович</patronymic>
        <birth_date>1970-05-06</birth_date>
      </individual></right_holder></right_holders>
    </right_record>
  </right_records>
</extract_base_params_room>
"""

# Выписка после регистрации, старый формат (каталог test-zip/RegOld):
# у корня нет guid/qr, нет номера регистрации и блока нижних реквизитов
AFTER_REG_OLD_XML = """<?xml version="1.0" encoding="utf-8"?>
<extract_base_params_room>
  <details_request/>
  <details_statement>
    <group_top_requisites>
      <right_type><value>Выписка после регистрации</value></right_type>
    </group_top_requisites>
  </details_statement>
  <room_record>
    <object><common_data>
      <type><value>room_record</value></type>
      <cad_number>02:59:000000:20</cad_number>
    </common_data></object>
    <params><type><value>Квартира</value></type></params>
    <address_room><address><address>
      <address_gar>
        <street><type>ул.</type><name>Уфимская</name></street>
        <house><type>д.</type><name>84</name></house>
        <apartment><type>кв.</type><name>40</name></apartment>
      </address_gar>
      <readable_address>Республика Башкортостан, г.о. город Салават, г. Салават, ул. Уфимская, д. 84, кв. 40</readable_address>
    </address></address></address_room>
  </room_record>
</extract_base_params_room>
"""

# Выписка после регистрации, новый формат (каталог test-zip/RegNew):
# у корня только guid, есть блок нижних реквизитов и номер записи
AFTER_REG_NEW_XML = """<?xml version="1.0" encoding="utf-8"?>
<extract_base_params_room guid="01234567-89ab-cdef-0123-456789abcdef">
  <details_request/>
  <details_statement>
    <group_top_requisites>
      <registration_number>02:59:070126:345</registration_number>
    </group_top_requisites>
    <group_lower_requisites>
      <initials_surname>Иняков С.В.</initials_surname>
      <full_name_position>Иняков Сергей Владимирович</full_name_position>
    </group_lower_requisites>
  </details_statement>
  <room_record>
    <object><common_data>
      <type><value>Помещение</value></type>
      <cad_number>02:59:000000:21</cad_number>
    </common_data></object>
    <params><type><value>Помещение</value></type></params>
    <record_info>
      <record_number>02:59:070126:345</record_number>
    </record_info>
    <address_room><address><address>
      <address_gar>
        <street><type>ул.</type><name>Хирургическая</name></street>
        <house><type>д.</type><name>4</name></house>
        <apartment><type>кв.</type><name>74</name></apartment>
      </address_gar>
      <readable_address>Республика Башкортостан, г.о. город Салават, г. Салават, ул. Хирургическая, д. 4, кв. 74</readable_address>
    </address></address></address_room>
  </room_record>
</extract_base_params_room>
"""


# Блоки адреса из реальных архивов: ГАР (address_gar) и ФИАС (address_fias)
GAR_ROOM_ADDRESS = """
      <address_gar>
        <street><type>б-р</type><name>Космонавтов</name></street>
        <house><type>д.</type><name>6</name></house>
        <apartment><type>кв.</type><name>105</name></apartment>
      </address_gar>
"""

FIAS_ROOM_ADDRESS = """
      <address_fias>
        <detailed_level>
          <street><type_street>ул</type_street>
            <name_street>Мира</name_street></street>
          <level1><type_level1>д</type_level1>
            <name_level1>3</name_level1></level1>
          <apartment><type_apartment>кв</type_apartment>
            <name_apartment>4</name_apartment></apartment>
        </detailed_level>
      </address_fias>
"""

# Служебная фраза Росреестра перед адресом земельного участка
ORIENTATION_PREFIX = (
    "Местоположение установлено относительно ориентира, расположенного "
    "в границах участка. Почтовый адрес ориентира: "
)


def vypiska_with_address(address: str, readable: str) -> str:
    """Выписка о правах с заданным блоком адреса и полным адресом текстом.

    Номер регистрации в верхних реквизитах оставляет тип «Выписка рег.
    прав.»: без него корень читается как выписка после регистрации.
    """
    return f"""<?xml version="1.0" encoding="utf-8"?>
<extract_base_params_room>
  <details_request/>
  <details_statement>
    <group_top_requisites>
      <registration_number>КУВИ-001/2026-2</registration_number>
    </group_top_requisites>
  </details_statement>
  <room_record>
    <object><common_data>
      <type><value>room_record</value></type>
      <cad_number>02:59:000000:9</cad_number>
    </common_data></object>
    <params><type><value>Квартира</value></type></params>
    <address_room><address><address>{address}
      <readable_address>{readable}</readable_address>
    </address></address></address_room>
  </room_record>
</extract_base_params_room>
"""


# Адрес земельного участка (ГАР): улица и участок, без дома
GAR_LAND_ADDRESS = """
      <address_gar>
        <street><type>ул.</type><name>Ягодная</name></street>
        <land><type>з/у</type><name>1</name></land>
      </address_gar>
"""


def land_extract(root_tag: str) -> str:
    """Выписка на земельный участок: тип объекта «Земельный участок».

    ``root_tag`` — корень схемы: ``extract_about_property_land`` у выписки
    из ЕГРН об объекте, ``extract_base_params_land`` у выписки о правах
    (номер регистрации в верхних реквизитах оставляет её обычной выпиской,
    а не «после регистрации»).
    """
    return f"""<?xml version="1.0" encoding="utf-8"?>
<{root_tag}>
  <details_request/>
  <details_statement>
    <group_top_requisites>
      <registration_number>КУВИ-001/2026-3</registration_number>
    </group_top_requisites>
  </details_statement>
  <land_record>
    <object><common_data>
      <type><value>land_record</value></type>
      <cad_number>02:59:000000:7</cad_number>
    </common_data></object>
    <params><type><value>Земельный участок</value></type></params>
    <address_land><address><address>{GAR_LAND_ADDRESS}
      <readable_address>Республика Башкортостан, г. Салават, ул. Ягодная, з/у 1</readable_address>
    </address></address></address_land>
  </land_record>
</{root_tag}>
"""


@pytest.fixture
def storage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Временная папка архивов вместо config/rosreestr рабочего портала."""
    target = tmp_path / "rosreestr"
    monkeypatch.setattr(rosreestr_files, "STORAGE_DIR", target)
    return target


def zip_bytes(
    files: dict[str, bytes],
    date_time: tuple[int, int, int, int, int, int] | None = None,
) -> bytes:
    """ZIP с указанными элементами — конверт выгрузки Росреестра.

    ``date_time`` — дата файла в архиве (свойства «Создан»); без неё zipfile
    ставит текущий момент.
    """
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in files.items():
            info = zipfile.ZipInfo(name, date_time=date_time) if date_time else name
            archive.writestr(info, content)
    return buffer.getvalue()


def attachment(
    file_name: str, data: bytes, message_id: str = "test-message-1"
) -> MailAttachment:
    """Вложение письма для импорта в тестовую базу."""
    return MailAttachment(
        message_id=message_id,
        subject="Ответ Росреестра",
        sender="rosreestr@example.test",
        received_at=datetime(2026, 1, 15, 10, 0, tzinfo=timezone.utc),
        file_name=file_name,
        data=data,
    )


# Служебное имя файлов комплекта выписки после регистрации (как в реальных
# архивах): report-<uuid>-Vedomstvo-<дата>-<номер>-02-01[0]
AFTER_REG_BASE = (
    "report-1dbebe53-f93a-45eb-a570-81dd1dd6127f"
    "-Vedomstvo-2026-12-17-351833-02-01[0]"
)
# Служебное имя комплекта нового формата (как в реальных архивах
# config/rosreestr): «Выписка_по_ОН_…_получатель_<Представитель>;<Заявитель>»
AFTER_REG_NEW_BASE = (
    "Выписка_по_ОН_02_59_070306_1413_по_обращению_Vedomstvo-2026-12-16-418205"
    "_получатель_Алехина_Регина_Рашитовна;_Герасимов_Михаил_Григорьевич"
)
# Уведомление нового формата: из архива удаляется по имени «Уведомление…»
NOTICE_BASE = (
    "Уведомление_№_КУВД-001_2026-88380851_1_по_обращению"
    "_Vedomstvo-2026-12-16-418205_получатель_Герасимов_Михаил_Григорьевич"
)
NOTICE_XML = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<notification notificationType="16">'
    "<commonData><recipient>Герасимов Михаил Григорьевич</recipient>"
    "</commonData></notification>"
)


def after_reg_files(
    xml: str,
    base: str = AFTER_REG_BASE,
    *,
    roles: tuple[str, ...] = ("xml", "pdf", "xml.sig", "pdf.sig"),
) -> dict[str, bytes]:
    """Файлы комплекта выписки после регистрации под служебным именем.

    ``roles`` — какие файлы комплекта положить в архив: по умолчанию все
    четыре (XML, PDF, подписи обоих) — так архив приходит из почты.
    """
    templates = {
        "xml": (".xml", xml.encode("utf-8")),
        "pdf": (" ЭП.pdf", b"%PDF-1.7 print form"),
        "xml.sig": (".xml.sig", b"xml-signature"),
        "pdf.sig": (" ЭП.pdf.sig", b"pdf-signature"),
    }
    return {f"{base}{templates[role][0]}": templates[role][1] for role in roles}


def after_reg_new_files(
    xml: str,
    base: str = AFTER_REG_NEW_BASE,
    *,
    roles: tuple[str, ...] = ("xml", "pdf", "xml.sig", "pdf.sig"),
) -> dict[str, bytes]:
    """Файлы комплекта нового формата: расширения без отметки « ЭП»."""
    templates = {
        "xml": (".xml", xml.encode("utf-8")),
        "pdf": (".pdf", b"%PDF-1.7 print form"),
        "xml.sig": (".xml.sig", b"xml-signature"),
        "pdf.sig": (".pdf.sig", b"pdf-signature"),
    }
    return {f"{base}{templates[role][0]}": templates[role][1] for role in roles}


def with_recipient(xml: str, recipient: str | None) -> str:
    """Выписка после регистрации с ``recipient_statement`` — ФИО получателя."""
    if recipient is None:
        return xml
    return xml.replace(
        "</extract_base_params_room>",
        f"  <recipient_statement>{recipient}</recipient_statement>\n"
        "</extract_base_params_room>",
    )


def archive_names(data: bytes) -> list[str]:
    """Отсортированные имена файлов ZIP-архива."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return sorted(archive.namelist())


async def import_xml(
    db: AsyncSession,
    xml: str,
    file_name: str = "Справка о правах отд. л._2026-01-15_Иванов Иван Иванович.zip",
    message_id: str = "test-message-1",
) -> tuple[object, bool]:
    """Импортирует синтетический XML (в ZIP, как приходит из почты)."""
    data = zip_bytes({"report.xml": xml.encode("utf-8")})
    return await rosreestr_response_service.import_attachment(
        db, attachment(file_name, data, message_id)
    )


async def create_case(client: AsyncClient, **overrides) -> dict:
    """Создаёт дело через API и возвращает тело ответа."""
    payload = {
        "case_number": "12/2026",
        "deceased_last_name": "Иванов",
        "deceased_first_name": "Иван",
        "deceased_middle_name": "Иванович",
        "deceased_birth_date": "1980-02-01",
    }
    payload.update(overrides)
    response = await client.post("/api/v1/cases", json=payload)
    assert response.status_code == 201, response.text
    return response.json()



# --------------------------------------------------- Правила и парсер ---


def test_document_type_map_and_cyrillic_c() -> None:
    """9 корней дают 7 типов; «Справка…» начинается с кириллической С.

    Два вида выписок после регистрации по корню не отличаются от «Выписки
    рег. прав.»: их уточняет структура XML, поэтому в ROOT_TAG_MAP их нет.
    """
    assert set(ROOT_TAG_MAP.values()) <= set(DOCUMENT_TYPES)
    assert set(ROOT_TAG_MAP.values()) == {
        DOC_TYPE_CADASTRAL,
        DOC_TYPE_EXTRACT,
        DOC_TYPE_DOCUMENTS,
        DOC_TYPE_RIGHTS_EXTRACT,
        DOC_TYPE_PERSON_RIGHTS,
    }
    assert len(ROOT_TAG_MAP) == 9
    assert ord(DOC_TYPE_PERSON_RIGHTS[0]) == 0x421
    assert DOCUMENT_TYPES == (
        "Выписка",
        "Выписка рег. прав.",
        "Выписка после регистрации",
        "Выписка после регистрации:",
        "Справка о правах отд. л.",
        "Кадастр",
        "Справка о содержании документов",
    )
    assert (
        ROOT_TAG_MAP["extract_rights_individ_available_real_estate_objects"]
        == DOC_TYPE_PERSON_RIGHTS
    )


def test_display_titles_are_standard_and_ordered() -> None:
    """Подписи типов стандартные, без латиницы, в порядке фильтра."""
    assert tuple(DISPLAY_TITLES) == DOCUMENT_TYPES
    assert [DISPLAY_TITLES[doc_type] for doc_type in DOCUMENT_TYPES] == [
        "Выписка из ЕГРН об объекте",
        "Выписка из ЕГРН о правах",
        "Выписка после регистрации",
        # Оба формата выписки после регистрации выглядят одинаково
        "Выписка после регистрации",
        "Справка о правах отдельного лица",
        "Справка о стоимости",
        "Справка о содержании документов",
    ]
    assert not any(
        char.isascii() and char.isalpha()
        for title in DISPLAY_TITLES.values()
        for char in title
    )


def test_filter_doc_types_merge_after_reg_formats() -> None:
    """«Выписка после регистрации» — один пункт фильтра для двух форматов.

    Внутренние ключи в DOCUMENT_TYPES остаются разными: от них зависят
    классификация и переименование архива. Фильтр только сводит их к одному
    видимому пункту.
    """
    assert FILTER_DOCUMENT_TYPES == (
        "Выписка",
        "Выписка рег. прав.",
        "Выписка после регистрации",
        "Справка о правах отд. л.",
        "Кадастр",
        "Справка о содержании документов",
    )
    assert DOC_TYPE_RIGHTS_AFTER_REG_NEW not in FILTER_DOCUMENT_TYPES
    assert FILTER_DOC_TYPES[DOC_TYPE_RIGHTS_AFTER_REG] == (
        DOC_TYPE_RIGHTS_AFTER_REG,
        DOC_TYPE_RIGHTS_AFTER_REG_NEW,
    )
    # Любой ключ объединённого типа сводится к видимому пункту
    assert filter_doc_type(DOC_TYPE_RIGHTS_AFTER_REG) == DOC_TYPE_RIGHTS_AFTER_REG
    assert (
        filter_doc_type(DOC_TYPE_RIGHTS_AFTER_REG_NEW)
        == DOC_TYPE_RIGHTS_AFTER_REG
    )
    # Остальные типы и неизвестные значения не меняются
    assert filter_doc_type(DOC_TYPE_CADASTRAL) == DOC_TYPE_CADASTRAL
    assert filter_doc_type("чужой тип") == "чужой тип"
    assert filter_doc_type(None) is None


@pytest.mark.parametrize(
    ("file_name", "doc_type", "expected"),
    (
        (
            "Кадастр_2025-09-18_Помещение_ул. Ленина, д. 37, кв. 80.zip",
            DOC_TYPE_CADASTRAL,
            "Справка о стоимости ул. Ленина, д. 37, кв. 80",
        ),
        (
            "Выписка_2025-09-18_Помещение_ул. Ленина, д. 37, кв. 80.zip",
            DOC_TYPE_EXTRACT,
            "Выписка из ЕГРН об объекте ул. Ленина, д. 37, кв. 80",
        ),
        (
            "Выписка рег. прав._2025-11-26_Зем. уч._ул. Абсалямова, д. 10(1).zip",
            DOC_TYPE_RIGHTS_EXTRACT,
            "Выписка из ЕГРН о правах ул. Абсалямова, д. 10",
        ),
        (
            # Старый архив: первая буква типа в имени файла латинская (U+0043)
            "\u0043правка о правах отд. л._2025-09-11_Миньков Владимир "
            "Александрович.zip",
            DOC_TYPE_PERSON_RIGHTS,
            "Справка о правах отдельного лица Миньков Владимир Александрович",
        ),
        (
            # Выписка после регистрации, старый формат: дата через «_»
            "Выписка после регистрации_2026-11-30_Квартира_Респ.Башкортостан, "
            "г.о. город Салават, г. Салават, ул. Уфимская, д. 84, кв. 40.zip",
            DOC_TYPE_RIGHTS_AFTER_REG,
            "Выписка после регистрации Респ.Башкортостан, г.о. город Салават, "
            "г. Салават, ул. Уфимская, д. 84, кв. 40",
        ),
        (
            # Новый формат: двоеточие в типе заменено дефисом перед датой
            "Выписка после регистрации-2026-12-16_Помещение_"
            "Респ.Башкортостан, г.о. город Салават, г. Салават, "
            "ул. Хирургическая, д. 4, кв. 74.zip",
            DOC_TYPE_RIGHTS_AFTER_REG_NEW,
            "Выписка после регистрации Респ.Башкортостан, г.о. город Салават, "
            "г. Салават, ул. Хирургическая, д. 4, кв. 74",
        ),
        ("scan_001.zip", None, "scan_001.zip"),
    ),
)
def test_display_name_rules(
    file_name: str, doc_type: str | None, expected: str
) -> None:
    """Отображаемое имя: заголовок типа плюс адрес или «Фамилия И.О.»."""
    assert display_name(file_name, doc_type) == expected


def test_display_name_drops_orientation_prefix() -> None:
    """Служебная фраза об ориентире не попадает в имя документа.

    В сохранённом имени файла двоеточие после «ориентира» уже заменено
    дефисом — правило должно узнавать и такой вариант.
    """
    name = (
        "Выписка рег. прав._2026-12-18_Земельный участок_"
        "Местоположение установлено относительно ориентира, расположенного "
        "в границах участка. Почтовый адрес ориентира- респ Башкортостан, "
        "г Салават, ул. Ягодная, з-у 1.zip"
    )
    assert display_name(name, DOC_TYPE_RIGHTS_EXTRACT) == (
        "Выписка из ЕГРН о правах респ Башкортостан, г Салават, "
        "ул. Ягодная, з-у 1"
    )


@pytest.mark.parametrize(
    ("file_name", "doc_type", "person_fio", "expected"),
    (
        (
            # Справка о правах: ФИО в хвосте имени файла не сокращается
            f"{DOC_TYPE_PERSON_RIGHTS}_2026-01-15_Иванов Иван Иванович.zip",
            DOC_TYPE_PERSON_RIGHTS,
            None,
            "Справка о правах отдельного лица Иванов Иван Иванович",
        ),
        (
            # ФИО из XML важнее сокращённого хвоста старого имени файла
            f"{DOC_TYPE_PERSON_RIGHTS}_2026-01-15_Любина И.С.zip",
            DOC_TYPE_PERSON_RIGHTS,
            "Любина Ирина Семеновна",
            "Справка о правах отдельного лица Любина Ирина Семеновна",
        ),
        (
            # Произвольное имя архива: имя документа всё равно по ФИО из XML
            "spravka.zip",
            DOC_TYPE_PERSON_RIGHTS,
            "Иванов Иван Иванович",
            "Справка о правах отдельного лица Иванов Иван Иванович",
        ),
        (
            # Остальные типы по-прежнему сокращают хвост-ФИО до инициалов
            f"{DOC_TYPE_CADASTRAL}_2025-09-11_Миньков Владимир Александрович.zip",
            DOC_TYPE_CADASTRAL,
            "Миньков Владимир Александрович",
            "Справка о стоимости Миньков В.А.",
        ),
    ),
)
def test_display_name_person_rights_full_fio(
    file_name: str, doc_type: str, person_fio: str | None, expected: str
) -> None:
    """Справка о правах: ФИО полностью, «Фамилия И.О.» не делаем."""
    assert display_name(file_name, doc_type, person_fio) == expected


def test_parse_person_rights() -> None:
    """Справка о правах: ФИО строкой, дата рождения, объект и доля."""
    parsed = parse_attachment(
        "spravka.zip", zip_bytes({"report.xml": SPRAVKA_XML.encode("utf-8")})
    )
    assert parsed.doc_type == DOC_TYPE_PERSON_RIGHTS
    assert parsed.method == "root_tag"
    assert parsed.person_fio == "Иванов Иван Иванович"
    # В имени документа ФИО полностью, даже если архив назван произвольно
    assert parsed.display_name == (
        "Справка о правах отдельного лица Иванов Иван Иванович"
    )
    assert parsed.person_birth_date == date(1980, 2, 1)
    assert len(parsed.properties) == 1
    item = parsed.properties[0]
    assert item.cadastral_number == "02:59:000000:1"
    assert item.object_type == "Помещение"
    assert item.share == "1/2"
    assert "ул. Ленина" in (item.address or "")


def test_parse_extract_with_share() -> None:
    """Выписка: ФИО полями, тип помещения и доля из right_records."""
    parsed = parse_attachment(
        "vypiska.zip", zip_bytes({"report.xml": VYPISKA_XML.encode("utf-8")})
    )
    assert parsed.doc_type == "Выписка рег. прав."
    assert parsed.method == "root_tag"
    assert parsed.person_fio == "Петров Пётр Петрович"
    assert parsed.person_birth_date == date(1970, 5, 6)
    item = parsed.properties[0]
    assert item.object_type == "Квартира"
    assert item.share == "1/3"


def test_parse_after_registration_formats() -> None:
    """Выписки после регистрации: старый и новый формат различаются структурой.

    Корень у всех выписок о правах один (extract_base_params_room), поэтому
    тип уточняется по XML: без реквизитов ЕГРН и номера регистрации — старый
    формат, с блоком нижних реквизитов и номером записи — новый.
    """
    old = parse_attachment(
        "old.zip", zip_bytes({"report.xml": AFTER_REG_OLD_XML.encode("utf-8")})
    )
    assert old.doc_type == DOC_TYPE_RIGHTS_AFTER_REG
    assert old.method == "structure"
    assert old.root_tag == "extract_base_params_room"
    assert old.properties[0].object_type == "Квартира"
    assert old.properties[0].address_short == "ул. Уфимская, 84-40"

    new = parse_attachment(
        "new.zip", zip_bytes({"report.xml": AFTER_REG_NEW_XML.encode("utf-8")})
    )
    assert new.doc_type == DOC_TYPE_RIGHTS_AFTER_REG_NEW
    assert new.method == "structure"
    assert new.root_tag == "extract_base_params_room"
    assert new.properties[0].object_type == "Помещение"
    assert new.properties[0].address_short == "ул. Хирургическая, 4-74"


def test_parse_zip_errors_and_warnings() -> None:
    """ZIP без XML — ошибка; несколько XML — предупреждение и первый по имени."""
    with pytest.raises(ParseError, match="нет XML"):
        parse_attachment("empty.zip", zip_bytes({"readme.txt": b"x"}))
    with pytest.raises(ParseError, match="пустой"):
        parse_attachment("empty.zip", b"")
    parsed = parse_attachment(
        "two.zip",
        zip_bytes(
            {
                "b.xml": SPRAVKA_XML.encode("utf-8"),
                "a.xml": SPRAVKA_XML.encode("utf-8"),
            }
        ),
    )
    assert parsed.member == "a.xml"
    assert any("несколько XML" in warning for warning in parsed.warnings)


def test_parse_zip_iterates_xml_until_type_found() -> None:
    """Первый XML без типа пропускается: берётся следующий с известным типом."""
    data = zip_bytes(
        {
            "a_unknown.xml": b"<unknown_root><item/></unknown_root>",
            "b_spravka.xml": SPRAVKA_XML.encode("utf-8"),
        }
    )
    parsed = parse_attachment("two.zip", data)
    assert parsed.doc_type == DOC_TYPE_PERSON_RIGHTS
    assert parsed.member == "b_spravka.xml"
    assert parsed.person_fio == "Иванов Иван Иванович"
    assert any("несколько XML" in warning for warning in parsed.warnings)
    assert any("b_spravka.xml" in warning for warning in parsed.warnings)


def test_parse_zip_skips_broken_xml_and_takes_next() -> None:
    """Битый первый XML пропускается — тип определяется по следующему."""
    data = zip_bytes(
        {
            "a_broken.xml": b"<broken",
            "b_after_reg.xml": AFTER_REG_OLD_XML.encode("utf-8"),
        }
    )
    parsed = parse_attachment("broken.zip", data)
    assert parsed.doc_type == DOC_TYPE_RIGHTS_AFTER_REG
    assert parsed.member == "b_after_reg.xml"
    assert any(
        "a_broken.xml" in w and "не удалось разобрать XML" in w
        for w in parsed.warnings
    )
    assert any("несколько XML" in warning for warning in parsed.warnings)


def test_parse_zip_unknown_types_pick_first_xml() -> None:
    """Тип не определён ни у одного XML: берётся первый по алфавиту."""
    data = zip_bytes(
        {
            "a.xml": b"<unknown_root><a/></unknown_root>",
            "b.xml": b"<another_root><b/></another_root>",
        }
    )
    parsed = parse_attachment("unknown.zip", data)
    assert parsed.doc_type is None
    assert parsed.member == "a.xml"
    assert any("тип документа не определён" in w for w in parsed.warnings)
    assert any(
        "несколько XML" in w and "взят первый:" in w for w in parsed.warnings
    )


def test_parse_zip_all_xml_broken_is_error() -> None:
    """Все XML битые — ошибка разбора, как у одиночного битого XML."""
    data = zip_bytes({"a.xml": b"<broken", "b.xml": b"<also"})
    with pytest.raises(ParseError, match="не удалось разобрать XML"):
        parse_attachment("broken.zip", data)


def test_rename_after_reg_members_uses_recipient_fio() -> None:
    """Комплект из четырёх файлов получает имена по ФИО из recipient_statement."""
    xml = with_recipient(AFTER_REG_OLD_XML, "Фомина Нина Федоровна")
    # Секунды в ZIP хранятся с шагом 2 — 6 не округляется
    data = zip_bytes(after_reg_files(xml), date_time=(2026, 12, 17, 9, 8, 6))
    renamed = rename_after_reg_members(data)
    assert renamed != data
    assert archive_names(renamed) == [
        "Фомина Нина Федоровна.pdf",
        "Фомина Нина Федоровна.pdf.sig",
        "Фомина Нина Федоровна.xml",
        "Фомина Нина Федоровна.xml.sig",
    ]
    with zipfile.ZipFile(io.BytesIO(renamed)) as archive:
        pdf = archive.read("Фомина Нина Федоровна.pdf")
        info = archive.getinfo("Фомина Нина Федоровна.pdf")
    assert pdf == b"%PDF-1.7 print form"
    # Дата создания файла («Создан») сохраняется при пересборке архива
    assert info.date_time == (2026, 12, 17, 9, 8, 6)
    # Переименованный архив разбирается так же: тип, объект и дата на месте
    parsed = parse_attachment("renamed.zip", renamed)
    assert parsed.doc_type == DOC_TYPE_RIGHTS_AFTER_REG
    assert parsed.member == "Фомина Нина Федоровна.xml"
    assert parsed.archive_date == date(2026, 12, 17)
    assert parsed.properties[0].cadastral_number == "02:59:000000:20"


def test_after_reg_doc_types_keeps_old_format_only() -> None:
    """Общий набор по ФИО получателя — только старый формат выписки."""
    assert AFTER_REG_DOC_TYPES == frozenset({DOC_TYPE_RIGHTS_AFTER_REG})


# Текст recipient_statement нового формата: сначала представитель, затем
# заявитель через «;» — в имя файла идёт только заявитель
APPLICANT_RECIPIENT = (
    "Алехина Регина Рашитовна, представитель заявителя, действующий "
    "на основании Приказ № 164 от 29.11.2023; "
    "Заявитель: Герасимов Михаил Григорьевич"
)


def test_rename_after_reg_new_members_uses_applicant_fio() -> None:
    """Новый формат: комплект получает имена по ФИО заявителя («Заявитель:»)."""
    xml = with_recipient(AFTER_REG_NEW_XML, APPLICANT_RECIPIENT)
    data = zip_bytes(after_reg_new_files(xml), date_time=(2026, 12, 17, 9, 8, 6))
    renamed = rename_after_reg_new_members(data)
    assert renamed != data
    assert archive_names(renamed) == [
        "Герасимов Михаил Григорьевич.pdf",
        "Герасимов Михаил Григорьевич.pdf.sig",
        "Герасимов Михаил Григорьевич.xml",
        "Герасимов Михаил Григорьевич.xml.sig",
    ]
    with zipfile.ZipFile(io.BytesIO(renamed)) as archive:
        pdf = archive.read("Герасимов Михаил Григорьевич.pdf")
        info = archive.getinfo("Герасимов Михаил Григорьевич.pdf")
    assert pdf == b"%PDF-1.7 print form"
    # Дата создания файла («Создан») сохраняется при пересборке архива
    assert info.date_time == (2026, 12, 17, 9, 8, 6)
    parsed = parse_attachment("new.zip", renamed)
    assert parsed.doc_type == DOC_TYPE_RIGHTS_AFTER_REG_NEW
    assert parsed.member == "Герасимов Михаил Григорьевич.xml"


def test_rename_after_reg_new_members_deletes_notices() -> None:
    """Новый формат: любые файлы «Уведомление…» из архива удаляются."""
    xml = with_recipient(AFTER_REG_NEW_XML, APPLICANT_RECIPIENT)
    files: dict[str, bytes] = {}
    files.update(after_reg_new_files(xml))
    files.update(after_reg_new_files(NOTICE_XML, NOTICE_BASE))
    files.update(
        after_reg_new_files(
            NOTICE_XML,
            "Уведомление_№_КУВД-001_2026-88380851_2_по_обращению"
            "_Vedomstvo-2026-12-16-418205"
            "_получатель_Алехина_Регина_Рашитовна",
        )
    )
    files["extra.txt"] = b"not a member"
    files["Уведомление_без_комплекта.txt"] = b"notice without set"
    renamed = rename_after_reg_new_members(zip_bytes(files))
    assert archive_names(renamed) == [
        "extra.txt",
        "Герасимов Михаил Григорьевич.pdf",
        "Герасимов Михаил Григорьевич.pdf.sig",
        "Герасимов Михаил Григорьевич.xml",
        "Герасимов Михаил Григорьевич.xml.sig",
    ]
    parsed = parse_attachment("new.zip", renamed)
    assert parsed.doc_type == DOC_TYPE_RIGHTS_AFTER_REG_NEW
    assert parsed.member == "Герасимов Михаил Григорьевич.xml"


def test_rename_after_reg_new_members_multiple_recipients() -> None:
    """Несколько комплектов: каждый получает ФИО своего заявителя."""
    first = with_recipient(AFTER_REG_NEW_XML, APPLICANT_RECIPIENT)
    second = with_recipient(
        AFTER_REG_NEW_XML,
        "Алехина Регина Рашитовна, представитель заявителя, действующий "
        "на основании Приказ № 164 от 29.11.2023; "
        "Заявитель: Беркутов Богдан Ильдарович",
    )
    files: dict[str, bytes] = {}
    files.update(after_reg_new_files(first))
    files.update(
        after_reg_new_files(
            second,
            "Выписка_по_ОН_02_59_070310_4455_по_обращению"
            "_Vedomstvo-2026-12-16-855125"
            "_получатель_Алехина_Регина_Рашитовна"
            ";_Беркутов_Богдан_Ильдарович",
        )
    )
    renamed = rename_after_reg_new_members(zip_bytes(files))
    assert archive_names(renamed) == [
        "Беркутов Богдан Ильдарович.pdf",
        "Беркутов Богдан Ильдарович.pdf.sig",
        "Беркутов Богдан Ильдарович.xml",
        "Беркутов Богдан Ильдарович.xml.sig",
        "Герасимов Михаил Григорьевич.pdf",
        "Герасимов Михаил Григорьевич.pdf.sig",
        "Герасимов Михаил Григорьевич.xml",
        "Герасимов Михаил Григорьевич.xml.sig",
    ]


def test_rename_after_reg_new_members_numbers_duplicates() -> None:
    """Совпавшие ФИО заявителей нумеруются без пробела; регистр не важен."""
    files: dict[str, bytes] = {}
    files.update(
        after_reg_new_files(
            with_recipient(AFTER_REG_NEW_XML, "Заявитель: Иванов Иван Иванович"),
            "Выписка_по_ОН_02_59_070306_1413_по_обращению"
            "_Vedomstvo-2026-12-16-1_получатель_Иванов_Иван_Иванович",
        )
    )
    files.update(
        after_reg_new_files(
            with_recipient(AFTER_REG_NEW_XML, "Заявитель: ИВАНОВ ИВАН ИВАНОВИЧ"),
            "Выписка_по_ОН_02_59_070306_1414_по_обращению"
            "_Vedomstvo-2026-12-16-2_получатель_Иванов_Иван_Иванович",
        )
    )
    renamed = rename_after_reg_new_members(zip_bytes(files))
    assert archive_names(renamed) == [
        "ИВАНОВ ИВАН ИВАНОВИЧ(1).pdf",
        "ИВАНОВ ИВАН ИВАНОВИЧ(1).pdf.sig",
        "ИВАНОВ ИВАН ИВАНОВИЧ(1).xml",
        "ИВАНОВ ИВАН ИВАНОВИЧ(1).xml.sig",
        "Иванов Иван Иванович.pdf",
        "Иванов Иван Иванович.pdf.sig",
        "Иванов Иван Иванович.xml",
        "Иванов Иван Иванович.xml.sig",
    ]


def test_rename_after_reg_new_members_keeps_incomplete_and_no_applicant() -> None:
    """Неполный комплект, несколько заявителей и нет ФИО — без изменений."""
    xml = with_recipient(AFTER_REG_NEW_XML, "Заявитель: Иванов Иван Иванович")
    for roles in (
        ("xml", "pdf", "pdf.sig"),
        ("xml", "xml.sig", "pdf"),
        ("pdf", "xml.sig", "pdf.sig"),
        ("xml",),
    ):
        data = zip_bytes(after_reg_new_files(xml, roles=roles))
        assert rename_after_reg_new_members(data) == data, roles
    for recipient in (
        None,
        "Заявитель: Иванов Иван Иванович; Заявитель: Петров Петр Петрович",
    ):
        no_fio = zip_bytes(
            after_reg_new_files(with_recipient(AFTER_REG_NEW_XML, recipient))
        )
        assert rename_after_reg_new_members(no_fio) == no_fio, recipient
    # Без пометки «Заявитель:» — как в старом формате: ФИО до первой запятой
    plain = with_recipient(
        AFTER_REG_NEW_XML, "Иняков Сергей Владимирович, нотариус"
    )
    renamed = rename_after_reg_new_members(zip_bytes(after_reg_new_files(plain)))
    assert "Иняков Сергей Владимирович.xml" in archive_names(renamed)
    assert not any("нотариус" in name for name in archive_names(renamed))


def test_rename_after_reg_new_members_without_groups_keeps_archive() -> None:
    """Нет комплектов и уведомлений — архив возвращается без изменений."""
    data = zip_bytes({"readme.txt": b"x"})
    assert rename_after_reg_new_members(data) == data


def test_rename_after_reg_new_members_returns_raw_for_bad_input() -> None:
    """Не ZIP и битый архив возвращаются как есть."""
    raw = b"not a zip at all"
    assert rename_after_reg_new_members(raw) == raw
    broken = b"PK\x03\x04broken"
    assert rename_after_reg_new_members(broken) == broken


def test_rename_after_reg_members_numbers_duplicates() -> None:
    """Дубли ФИО в одном архиве нумеруются без пробела; регистр не важен."""
    files: dict[str, bytes] = {}
    files.update(
        after_reg_files(
            with_recipient(AFTER_REG_OLD_XML, "Иванов Иван Иванович"),
            "report-aaa-Vedomstvo-2026-01-01-1-02-01[0]",
        )
    )
    files.update(
        after_reg_files(
            with_recipient(AFTER_REG_OLD_XML, "ИВАНОВ ИВАН ИВАНОВИЧ"),
            "report-bbb-Vedomstvo-2026-01-02-2-02-01[0]",
        )
    )
    files["extra.txt"] = b"not a member"
    renamed = rename_after_reg_members(zip_bytes(files))
    assert archive_names(renamed) == [
        "extra.txt",
        "ИВАНОВ ИВАН ИВАНОВИЧ(1).pdf",
        "ИВАНОВ ИВАН ИВАНОВИЧ(1).pdf.sig",
        "ИВАНОВ ИВАН ИВАНОВИЧ(1).xml",
        "ИВАНОВ ИВАН ИВАНОВИЧ(1).xml.sig",
        "Иванов Иван Иванович.pdf",
        "Иванов Иван Иванович.pdf.sig",
        "Иванов Иван Иванович.xml",
        "Иванов Иван Иванович.xml.sig",
    ]


def test_rename_after_reg_members_strips_notary_role() -> None:
    """Хвост «, нотариус» в recipient_statement не попадает в имя файла."""
    xml = with_recipient(AFTER_REG_OLD_XML, "Иняков Сергей Владимирович, нотариус")
    renamed = rename_after_reg_members(zip_bytes(after_reg_files(xml)))
    assert "Иняков Сергей Владимирович.xml" in archive_names(renamed)
    assert not any("нотариус" in name for name in archive_names(renamed))


def test_rename_after_reg_members_without_fio_keeps_archive() -> None:
    """В XML нет recipient_statement — архив возвращается без изменений."""
    data = zip_bytes(after_reg_files(AFTER_REG_OLD_XML))
    assert rename_after_reg_members(data) == data


def test_rename_after_reg_members_skips_incomplete_set() -> None:
    """Нет всех четырёх файлов комплекта — набор не переименовывается."""
    xml = with_recipient(AFTER_REG_OLD_XML, "Иванов Иван Иванович")
    for roles in (
        ("xml", "pdf", "pdf.sig"),
        ("xml", "xml.sig", "pdf"),
        ("pdf", "xml.sig", "pdf.sig"),
        ("xml",),
    ):
        data = zip_bytes(after_reg_files(xml, roles=roles))
        assert rename_after_reg_members(data) == data, roles


def test_rename_after_reg_members_returns_raw_for_bad_input() -> None:
    """Не ZIP и битый архив возвращаются как есть."""
    raw = b"not a zip at all"
    assert rename_after_reg_members(raw) == raw
    broken = b"PK\x03\x04broken"
    assert rename_after_reg_members(broken) == broken


def test_parse_document_date_from_member_name() -> None:
    """Дата в имени XML и дата файла в архиве — разные поля ответа."""
    named = zip_bytes(
        {
            "report-1234-Vedomstvo-2025-09-11-398296-02-01[0].xml": (
                SPRAVKA_XML.encode("utf-8")
            )
        },
        date_time=(2025, 9, 12, 9, 30, 0),
    )
    parsed = parse_attachment("spravka.zip", named)
    assert parsed.document_date == date(2025, 9, 11)
    assert parsed.archive_date == date(2025, 9, 12)

    # Без отметки Vedomstvo в имени дата файла всё равно известна
    plain_zip = parse_attachment(
        "spravka.zip",
        zip_bytes(
            {"report.xml": SPRAVKA_XML.encode("utf-8")},
            date_time=(2025, 9, 11, 11, 7, 6),
        ),
    )
    assert plain_zip.document_date is None
    assert plain_zip.archive_date == date(2025, 9, 11)

    bare = parse_attachment("report.xml", SPRAVKA_XML.encode("utf-8"))
    assert bare.document_date is None
    assert bare.archive_date is None


def test_parse_unknown_root() -> None:
    """Неизвестный корень — не ошибка: тип None и предупреждение."""
    parsed = parse_attachment(
        "unknown.zip", b"<unknown_root><foo>bar</foo></unknown_root>"
    )
    assert parsed.doc_type is None
    assert parsed.method == "none"
    assert any("не определён" in warning for warning in parsed.warnings)


def test_real_archives_are_recognized() -> None:
    """Реальные архивы Test: все 9 схем распознаются, объекты извлекаются."""
    if not TEST_ARCHIVES.is_dir():
        pytest.skip("папки Test с архивами нет")
    seen: set[str] = set()
    for path in sorted(TEST_ARCHIVES.glob("*.zip")):
        parsed = parse_attachment(path.name, path.read_bytes())
        assert parsed.doc_type is not None, path.name
        assert parsed.root_tag in ROOT_TAG_MAP, path.name
        assert parsed.properties, path.name
        seen.add(parsed.root_tag)
        if len(seen) == 9:
            break
    assert len(seen) == 9


# Реальные выписки о правах из test-zip (см. test_zip.txt): каталог, тип,
# метод классификации, начало экранного имени и начало имени файла
AFTER_REG_ARCHIVES: dict[str, tuple[str, str, str, str]] = {
    "EGRN": (
        DOC_TYPE_RIGHTS_EXTRACT,
        "root_tag",
        "Выписка из ЕГРН о правах ",
        "Выписка о правах ",
    ),
    "RegOld": (
        DOC_TYPE_RIGHTS_AFTER_REG,
        "structure",
        "Выписка после регистрации ",
        "Выписка после регистрации_",
    ),
    "RegNew": (
        DOC_TYPE_RIGHTS_AFTER_REG_NEW,
        "structure",
        "Выписка после регистрации ",
        "Выписка после регистрации-",
    ),
}


def test_real_after_registration_archives() -> None:
    """Реальные архивы test-zip: вид выписки, экранное имя и имя сохранения."""
    if not PDF_ARCHIVES.is_dir():
        pytest.skip("папки test-zip с архивами нет")
    for folder, (
        doc_type,
        method,
        shown_prefix,
        file_prefix,
    ) in AFTER_REG_ARCHIVES.items():
        directory = PDF_ARCHIVES / folder
        if not directory.is_dir():
            pytest.skip(f"нет каталога test-zip/{folder}")
        archives = sorted(directory.glob("*.zip"))
        assert archives, folder
        for path in archives:
            data = path.read_bytes()
            parsed = parse_attachment(path.name, data)
            assert parsed.doc_type == doc_type, path.name
            assert parsed.method == method, path.name
            # Экранное имя считается от имени, названного по правилам
            saved = mail_receiver.rename_by_rules(data)
            shown = parse_attachment(saved, data).display_name
            assert shown.startswith(shown_prefix), (path.name, shown)
            download = mail_receiver.short_download_name(data)
            if download:
                assert download.startswith(file_prefix), (path.name, download)
            # Двоеточие из нового типа в имена файлов не попадает
            assert ":" not in saved, saved
            assert ":" not in download, download


@pytest.mark.parametrize(
    ("folder", "archive", "doc_type", "shown", "download"),
    (
        (
            "EGRN",
            "Выписка рег. прав._2026-07-28_Квартира_ул Колхозная, д. 18, кв. 6.zip",
            DOC_TYPE_RIGHTS_EXTRACT,
            "Выписка из ЕГРН о правах Респ.Башкортостан, г.о. город Салават, "
            "г Салават, ул Колхозная, д. 18, кв. 6",
            "Выписка о правах 2026-07-28_Квартира_ул Колхозная, 18-6.zip",
        ),
        (
            "RegOld",
            "Выписка рег. прав._2026-11-30_Квартира_ул. Уфимская, д. 84, кв. 40.zip",
            DOC_TYPE_RIGHTS_AFTER_REG,
            "Выписка после регистрации Респ.Башкортостан, г.о. город Салават, "
            "г. Салават, ул. Уфимская, д. 84, кв. 40",
            "Выписка после регистрации_2026-11-30_Квартира_ул. Уфимская, 84-40.zip",
        ),
        (
            "RegNew",
            "result (1).zip",
            DOC_TYPE_RIGHTS_AFTER_REG_NEW,
            "Выписка после регистрации Респ.Башкортостан, г.о. город Салават, "
            "г. Салават, ул. Хирургическая, д. 4, кв. 74",
            "Выписка после регистрации-2026-12-16_Помещение_"
            "ул. Хирургическая, 4-74.zip",
        ),
    ),
)
def test_real_after_registration_names(
    folder: str, archive: str, doc_type: str, shown: str, download: str
) -> None:
    """Примеры из test_zip.txt: тип, имя на экране и имя при сохранении."""
    path = PDF_ARCHIVES / folder / archive
    if not path.is_file():
        pytest.skip(f"нет архива test-zip/{folder}/{archive}")
    data = path.read_bytes()
    assert parse_attachment(archive, data).doc_type == doc_type
    assert display_name(mail_receiver.rename_by_rules(data), doc_type) == shown
    assert mail_receiver.short_download_name(data) == download


def test_pdf_document_reads_name_and_creation_date() -> None:
    """Архив без XML: PDF даёт имя без служебных частей и дату создания."""
    data = zip_bytes(
        {
            "report-1f2c3d4e-5a6b-7c8d-9e0f-a1b2c3d4e5f6-"
            "Справка о выплате пая.pdf": b"%PDF-1.7",
            "report-1f2c3d4e-5a6b-7c8d-9e0f-a1b2c3d4e5f6-"
            "Справка о выплате пая.pdf_2026-12-11_11-32-45.sig": b"sig",
        },
        date_time=PDF_ZIP_DATE,
    )
    print_form = pdf_document(data)
    assert print_form is not None
    # Служебный префикс «report-<uuid>-» не часть имени, подпись «.sig» — не PDF
    assert print_form.name == "Справка о выплате пая"
    assert print_form.archive_date == date(2026, 12, 11)

    # Хвост « ЭП» — отметка подписи, в имени документа его нет
    signed = pdf_document(
        zip_bytes(
            {"Свидетельство о праве на наследство 2619 ЭП.pdf": b"%PDF-1.4"},
            date_time=PDF_ZIP_DATE,
        )
    )
    assert signed is not None
    assert signed.name == "Свидетельство о праве на наследство 2619"

    # Без PDF, не архив и битый архив — None: имя остаётся прежним
    assert pdf_document(zip_bytes({"readme.txt": b"x"})) is None
    assert pdf_document(b"not-a-zip") is None
    assert pdf_document(b"PK\x03\x04") is None


def test_real_pdf_archives_names() -> None:
    """Реальные уведомления без XML: имя документа, дата и имя скачивания."""
    if not PDF_ARCHIVES.is_dir():
        pytest.skip("папки test-zip с архивами нет")
    cases = {
        "Уведомление о завершении обработки запроса.zip": "Справка о выплате пая",
        "Уведомление о завершении обработки обращения.zip": (
            "Свидетельство о праве на наследство 2619"
        ),
    }
    for file_name, pdf_name in cases.items():
        path = PDF_ARCHIVES / file_name
        if not path.is_file():
            pytest.skip(f"нет архива «{file_name}»")
        data = path.read_bytes()
        with pytest.raises(ParseError, match="нет XML"):
            parse_attachment(file_name, data)
        print_form = pdf_document(data)
        assert print_form is not None, file_name
        assert print_form.name == pdf_name, file_name
        assert print_form.archive_date == date(2026, 12, 11), file_name
        assert mail_receiver.short_download_name(data) == (
            f"Документ_2026-12-11 {pdf_name}.zip"
        ), file_name



# ------------------------------------------------------- API и HTML ---


async def test_section_requires_login(anon_client: AsyncClient) -> None:
    """Без сессии страницы и API раздела ведут на форму входа."""
    for method, url in (
        ("GET", "/rosreestr/"),
        ("GET", "/rosreestr/1"),
        ("POST", "/rosreestr/sync"),
        ("POST", "/rosreestr/upload"),
        ("GET", API),
        ("POST", f"{API}/sync"),
        ("POST", "/rosreestr/1/delete"),
        ("DELETE", f"{API}/1"),
    ):
        response = await anon_client.request(method, url)
        assert response.status_code == 303, (method, url, response.text)
        assert response.headers["location"] == "/auth/login", (method, url)


async def test_import_autolinks_by_fio_and_api(
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
) -> None:
    """Импорт справки связывает её с делом по ФИО; API отдаёт карточку."""
    case = await create_case(client)
    async with session_maker() as db:
        response, created = await import_xml(db, SPRAVKA_XML)
        assert created is True
        assert response.case_id == case["id"]
        assert response.link_source == "auto_fio"
        assert response.doc_type == DOC_TYPE_PERSON_RIGHTS
        assert response.display_name == (
            "Справка о правах отдельного лица Иванов Иван Иванович"
        )
        assert Path(response.stored_path or "").is_file()
        properties = await repository.list_properties_by_response(db, response.id)
        assert len(properties) == 1
        assert properties[0].share == "1/2"
        response_id = response.id

    detail = await client.get(f"{API}/{response_id}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["case_number"] == "12/2026"
    assert body["properties"][0]["cadastral_number"] == "02:59:000000:1"

    listed = (await client.get(API)).json()
    assert listed["total"] == 1
    assert listed["items"][0]["case_number"] == "12/2026"

    filtered = (await client.get(f"{API}?status=unlinked")).json()
    assert filtered["total"] == 0
    found = (await client.get(f"{API}?search=02:59:000000:1")).json()
    assert found["total"] == 1

    # Поиск не зависит от регистра: образец «СПРАВКА»/«иванов» находит
    # документ «Справка о правах … Иванов Иван Иванович»
    upper = (await client.get(f"{API}?search=СПРАВКА")).json()
    assert upper["total"] == 1
    lower = (await client.get(f"{API}?search=иванов")).json()
    assert lower["total"] == 1

    download = await client.get(f"{API}/{response_id}/download")
    assert download.status_code == 200
    assert download.content[:2] == b"PK"


async def test_import_is_idempotent(
    storage: Path, session_maker: async_sessionmaker
) -> None:
    """Повторный импорт того же письма не создаёт вторую строку."""
    async with session_maker() as db:
        first, created = await import_xml(db, SPRAVKA_XML)
        second, created_again = await import_xml(db, SPRAVKA_XML)
        assert created is True
        assert created_again is False
        assert first.id == second.id
        assert await repository.count_responses(db) == 1


async def test_import_renames_after_reg_archive_by_setting(
    storage: Path, session_maker: async_sessionmaker
) -> None:
    """Галка rename_archive_members переписывает архив выписки после регистрации.

    Пока галка выключена, сохранённый архив остаётся как пришёл из почты;
    включённая галка переписывает его с именами файлов по ФИО получателя.
    Повтор письма при этом ловится по исходному вложению, а не по
    переименованному архиву.
    """
    xml = with_recipient(AFTER_REG_OLD_XML, "Фомина Нина Федоровна")
    data = zip_bytes(after_reg_files(xml))
    async with session_maker() as db:
        response, created = await rosreestr_response_service.import_attachment(
            db, attachment("Выписка.zip", data, "after-reg-off")
        )
        assert created is True
        assert response.doc_type == DOC_TYPE_RIGHTS_AFTER_REG
        stored = Path(response.stored_path or "").read_bytes()
    assert archive_names(stored) == sorted(after_reg_files(xml))

    mail_settings.save_processing_settings(
        auto_link=True,
        auto_copy_to_case=True,
        rename_archive_members=True,
        auto_check=True,
        auto_check_minutes=mail_settings.DEFAULT_POLL_MINUTES,
    )
    async with session_maker() as db:
        renamed, created = await rosreestr_response_service.import_attachment(
            db, attachment("Выписка 2.zip", data, "after-reg-on")
        )
        assert created is True
        names = archive_names(Path(renamed.stored_path or "").read_bytes())
    assert names == [
        "Фомина Нина Федоровна.pdf",
        "Фомина Нина Федоровна.pdf.sig",
        "Фомина Нина Федоровна.xml",
        "Фомина Нина Федоровна.xml.sig",
    ]
    # Повтор того же письма: строка не создаётся, архив не переписывается заново
    async with session_maker() as db:
        again, created = await rosreestr_response_service.import_attachment(
            db, attachment("Выписка 2.zip", data, "after-reg-on")
        )
        assert created is False
        assert again.id == renamed.id


async def test_import_renames_after_reg_new_archive_by_setting(
    storage: Path, session_maker: async_sessionmaker
) -> None:
    """Новый формат: галка снимает «Уведомление…» и именует по заявителю.

    Пока галка выключена, архив сохраняется как пришёл из почты (вместе
    с уведомлениями); включённая галка удаляет уведомления и переименовывает
    комплект выписки по ФИО из «Заявитель:». Повтор письма ловится
    по исходному вложению, а не по переписанному архиву.
    """
    xml = with_recipient(AFTER_REG_NEW_XML, APPLICANT_RECIPIENT)
    files: dict[str, bytes] = {}
    files.update(after_reg_new_files(xml))
    files.update(after_reg_new_files(NOTICE_XML, NOTICE_BASE))
    data = zip_bytes(files)
    async with session_maker() as db:
        response, created = await rosreestr_response_service.import_attachment(
            db, attachment("Выписка new.zip", data, "after-reg-new-off")
        )
        assert created is True
        assert response.doc_type == DOC_TYPE_RIGHTS_AFTER_REG_NEW
        stored = Path(response.stored_path or "").read_bytes()
    assert archive_names(stored) == sorted(files)

    mail_settings.save_processing_settings(
        auto_link=True,
        auto_copy_to_case=True,
        rename_archive_members=True,
        auto_check=True,
        auto_check_minutes=mail_settings.DEFAULT_POLL_MINUTES,
    )
    async with session_maker() as db:
        renamed, created = await rosreestr_response_service.import_attachment(
            db, attachment("Выписка new 2.zip", data, "after-reg-new-on")
        )
        assert created is True
        names = archive_names(Path(renamed.stored_path or "").read_bytes())
    assert names == [
        "Герасимов Михаил Григорьевич.pdf",
        "Герасимов Михаил Григорьевич.pdf.sig",
        "Герасимов Михаил Григорьевич.xml",
        "Герасимов Михаил Григорьевич.xml.sig",
    ]
    # Повтор того же письма: строка не создаётся, архив не переписывается заново
    async with session_maker() as db:
        again, created = await rosreestr_response_service.import_attachment(
            db, attachment("Выписка new 2.zip", data, "after-reg-new-on")
        )
        assert created is False
        assert again.id == renamed.id


async def test_import_saves_content_hashes_and_delete_frees_them(
    storage: Path, session_maker: async_sessionmaker
) -> None:
    """Отпечаток документа хранится за ответом, удаление ответа его снимает.

    Запись отпечатка — барьер от дублей на будущих проверках почты; снятие
    отпечатка при удалении возвращает документ в оборот: письмо с ним снова
    можно импортировать.
    """
    pdf = b"%PDF-1.5\n" + b"pdf-body" * 4
    data = zip_bytes({"report.pdf": pdf})
    expected = rosreestr_fingerprint.describe_archive(
        data, "Выписка.zip"
    ).identity_hashes
    assert expected
    async with session_maker() as db:
        response, created = await rosreestr_response_service.import_attachment(
            db, attachment("Выписка.zip", data, message_id="hash-1")
        )
        assert created is True
        stored = await repository.list_content_hashes(db)
        assert set(expected) <= stored
    async with session_maker() as db:
        await rosreestr_response_service.delete_response(db, response.id)
        remaining = await repository.list_content_hashes(db)
        assert not set(expected) & remaining


async def test_import_stores_address_without_orientation_prefix(
    storage: Path, session_maker: async_sessionmaker
) -> None:
    """Импорт: поле «Адрес объекта» и имя документа без фразы об ориентире."""
    address = (
        "Российская Федерация, Республика Башкортостан, г. Салават, "
        "ул. Ягодная, з/у 1"
    )
    xml = land_extract("extract_about_property_land").replace(
        "Республика Башкортостан, г. Салават, ул. Ягодная, з/у 1",
        f"{ORIENTATION_PREFIX}{address}",
    )
    file_name = (
        "Выписка_2026-12-18_Земельный участок_"
        "Местоположение установлено относительно ориентира, расположенного "
        "в границах участка. Почтовый адрес ориентира- респ Башкортостан, "
        "г Салават, ул. Ягодная, з-у 1.zip"
    )
    async with session_maker() as db:
        response, created = await import_xml(db, xml, file_name=file_name)
        assert created is True
        assert response.address == address
        assert response.display_name == (
            "Выписка из ЕГРН об объекте респ Башкортостан, г Салават, "
            "ул. Ягодная, з-у 1"
        )
        assert await rosreestr_files.download_name(
            response.stored_path, response.file_name, response.received_at
        ) == (
            f"Выписка об объекте {response.received_at.date().isoformat()}_"
            "Зем.участок_ул. Ягодная, з-у 1.zip"
        )


async def test_import_received_at_is_archive_file_date(
    storage: Path, session_maker: async_sessionmaker
) -> None:
    """«Получено» из почты — дата создания файла в архиве («Создан»)."""
    data = zip_bytes(
        {
            "report-8831f775-4ecf-41a2-aaa3-b236009d4584-Vedomstvo-2025-09-11-"
            "398296-02-01[0].xml": SPRAVKA_XML.encode("utf-8")
        },
        date_time=(2025, 9, 11, 11, 7, 6),
    )
    async with session_maker() as db:
        response, created = await rosreestr_response_service.import_attachment(
            db, attachment("rezult.zip", data, message_id="file-date-1")
        )
        assert created is True
        assert response.received_at == datetime(2025, 9, 11, tzinfo=timezone.utc)

        # Без отметки Vedomstvo в имени XML дата файла всё равно заполняет поле
        plain = zip_bytes(
            {"report.xml": SPRAVKA_XML.encode("utf-8")},
            date_time=(2025, 3, 5, 8, 30, 0),
        )
        fallback, _ = await rosreestr_response_service.import_attachment(
            db, attachment("plain.zip", plain, message_id="file-date-2")
        )
        assert fallback.received_at == datetime(2025, 3, 5, tzinfo=timezone.utc)

        # Дата файла важнее даты Vedomstvo: так показывают свойства архива
        shifted = zip_bytes(
            {
                "report-1234-Vedomstvo-2025-09-11-398296-02-01[0].xml": (
                    SPRAVKA_XML.encode("utf-8")
                )
            },
            date_time=(2025, 9, 12, 10, 0, 0),
        )
        shifted_response, _ = await rosreestr_response_service.import_attachment(
            db, attachment("shifted.zip", shifted, message_id="file-date-3")
        )
        assert shifted_response.received_at == datetime(
            2025, 9, 12, tzinfo=timezone.utc
        )

        # «Голый» XML: даты файла нет — остаётся дата письма
        bare, _ = await rosreestr_response_service.import_attachment(
            db,
            attachment(
                "report.xml", SPRAVKA_XML.encode("utf-8"), message_id="file-date-4"
            ),
        )
        assert bare.received_at == datetime(2026, 1, 15, 10, 0, tzinfo=timezone.utc)


async def test_missing_response_404(client: AsyncClient) -> None:
    """Неизвестный id — 404 в едином формате."""
    response = await client.get(f"{API}/999999")
    assert response.status_code == 404
    assert response.json()["code"] == "ROSREESTR_NOT_FOUND"


async def test_manual_link_and_unlink(
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
) -> None:
    """Ручная привязка переносит объекты, отвязка удаляет их, архив остаётся."""
    case = await create_case(
        client,
        case_number="99/2026",
        deceased_last_name="Сидоров",
        deceased_first_name="Сидор",
        deceased_middle_name="Сидорович",
        deceased_birth_date="1990-01-01",
    )
    async with session_maker() as db:
        response, _ = await import_xml(db, VYPISKA_XML)
        assert response.case_id is None
        response_id = response.id
        stored_path = Path(response.stored_path or "")
        assert stored_path.is_file()

    linked = await client.post(
        f"{API}/{response_id}/link", json={"case_id": case["id"]}
    )
    assert linked.status_code == 200
    body = linked.json()
    assert body["case_id"] == case["id"]
    assert body["link_source"] == "manual"
    assert len(body["properties"]) == 1
    assert body["properties"][0]["share"] == "1/3"
    async with session_maker() as db:
        properties = await repository.list_properties(db, case["id"])
        assert len(properties) == 1
        assert properties[0].share == "1/3"

    unlinked = await client.post(f"{API}/{response_id}/unlink")
    assert unlinked.status_code == 200
    body = unlinked.json()
    assert body["case_id"] is None
    assert body["properties"] == []
    # Архив не удаляется и остаётся привязанным к записи ответа
    assert stored_path.is_file()
    download = await client.get(f"{API}/{response_id}/download")
    assert download.status_code == 200
    assert download.content[:2] == b"PK"
    async with session_maker() as db:
        assert await repository.list_properties(db, case["id"]) == []
        stored = await repository.get_response(db, response_id)
        assert stored is not None
        assert stored.stored_path == str(stored_path)

    # В карточке после отвязки кнопка скачивания остаётся на месте
    detail = await client.get(f"/rosreestr/{response_id}")
    assert detail.status_code == 200
    assert f'href="/rosreestr/{response_id}/download"' in detail.text
    assert "Скачать архив" in detail.text


async def test_delete_response_removes_row_and_archive(
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
) -> None:
    """Кнопка «Удалить» убирает ответ и архив, объект остаётся в деле."""
    case = await create_case(client)
    async with session_maker() as db:
        response, _ = await import_xml(db, SPRAVKA_XML)
        response_id = response.id
        stored_path = Path(response.stored_path or "")
        assert stored_path.is_file()

    page = await client.get(f"/rosreestr/{response_id}")
    assert page.status_code == 200
    assert f'action="/rosreestr/{response_id}/delete"' in page.text
    assert 'data-confirm-action="Удалить"' in page.text

    deleted = await client.post(f"/rosreestr/{response_id}/delete")
    assert deleted.status_code == 303
    assert deleted.headers["location"] == "/rosreestr/?deleted=1"
    assert not stored_path.exists()

    async with session_maker() as db:
        assert await repository.get_response(db, response_id) is None
        # Объект из ответа остался в деле, источник очищен (SET NULL)
        properties = await repository.list_properties(db, case["id"])
        assert len(properties) == 1
        assert properties[0].source_response_id is None

    page = await client.get("/rosreestr/?deleted=1")
    assert page.status_code == 200
    assert "Ответ Росреестра удалён" in page.text

    # Повторная отправка формы уже удалённого ответа — тот же итог
    again = await client.post(f"/rosreestr/{response_id}/delete")
    assert again.status_code == 303
    assert again.headers["location"] == "/rosreestr/?deleted=1"


async def test_html_delete_property_from_case_card(
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
) -> None:
    """Кнопка-корзина на вкладке «Росреестр» удаляет объект дела навсегда."""
    case = await create_case(client)
    async with session_maker() as db:
        response, _ = await import_xml(db, SPRAVKA_XML)
        response_id = response.id
        properties = await repository.list_properties(db, case["id"])
        assert len(properties) == 1
        property_id = properties[0].id

    page = await client.get(f"/cases/{case['id']}?tab=rosreestr")
    assert page.status_code == 200
    assert (
        f'action="/cases/{case["id"]}/properties/{property_id}/delete"'
        in page.text
    )
    assert "Удалить объект из дела" in page.text

    deleted = await client.post(
        f"/cases/{case['id']}/properties/{property_id}/delete"
    )
    assert deleted.status_code == 303
    assert (
        deleted.headers["location"]
        == f"/cases/{case['id']}?tab=rosreestr"
    )

    async with session_maker() as db:
        assert await repository.list_properties(db, case["id"]) == []
        # Удаляется только объект: сам ответ Росреестра остаётся
        assert await repository.get_response(db, response_id) is not None

    # Повторная отправка формы уже удалённого объекта — тот же результат
    again = await client.post(
        f"/cases/{case['id']}/properties/{property_id}/delete"
    )
    assert again.status_code == 303


async def test_api_delete_response(
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
) -> None:
    """DELETE /api/v1/rosreestr/{id}: 204 и запись исчезает, повтор — 404."""
    async with session_maker() as db:
        response, _ = await import_xml(db, SPRAVKA_XML)
        response_id = response.id

    deleted = await client.delete(f"{API}/{response_id}")
    assert deleted.status_code == 204
    async with session_maker() as db:
        assert await repository.get_response(db, response_id) is None

    missing = await client.delete(f"{API}/{response_id}")
    assert missing.status_code == 404
    assert missing.json()["code"] == "ROSREESTR_NOT_FOUND"


async def test_autolink_prefers_cadastral_number(
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
) -> None:
    """Кадастровый номер важнее ФИО: второй ответ идёт в дело первого."""
    first_case = await create_case(client)
    async with session_maker() as db:
        first, _ = await import_xml(db, SPRAVKA_XML, message_id="m1")
        assert first.case_id == first_case["id"]

    # У второго дела ФИО и дата рождения Петрова, но объект тот же
    await create_case(
        client,
        case_number="77/2026",
        deceased_last_name="Петров",
        deceased_first_name="Пётр",
        deceased_middle_name="Петрович",
        deceased_birth_date="1970-05-06",
    )
    same_object = VYPISKA_XML.replace("02:59:000000:2", "02:59:000000:1")
    async with session_maker() as db:
        second, _ = await import_xml(db, same_object, message_id="m2")
        assert second.case_id == first_case["id"]
        assert second.link_source == "auto_cadastral"
        # Повторный ответ по тому же кадастровому номеру не дублирует объект
        properties = await repository.list_properties(db, first_case["id"])
        assert [item.cadastral_number for item in properties] == ["02:59:000000:1"]


async def test_autolink_all_after_case_created(
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
) -> None:
    """Ответ, пришедший раньше дела, связывается кнопкой «Автопривязка»."""
    async with session_maker() as db:
        response, _ = await import_xml(db, SPRAVKA_XML)
        assert response.case_id is None
        response_id = response.id
    case = await create_case(client)
    result = await client.post(f"{API}/autolink")
    assert result.status_code == 200
    assert result.json() == {"checked": 1, "linked": 1}
    async with session_maker() as db:
        properties = await repository.list_properties(db, case["id"])
        assert len(properties) == 1
        assert properties[0].share == "1/2"
        assert properties[0].source_response_id == response_id


async def test_relink_after_unlink_restores_share(
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
) -> None:
    """После отвязки ручная и авто-привязка снова берут долю из архива."""
    case = await create_case(client)
    async with session_maker() as db:
        response, _ = await import_xml(db, SPRAVKA_XML)
        response_id = response.id
        properties = await repository.list_properties_by_response(db, response.id)
        assert properties[0].share == "1/2"

    await client.post(f"{API}/{response_id}/unlink")
    manual = await client.post(
        f"{API}/{response_id}/link", json={"case_id": case["id"]}
    )
    assert manual.status_code == 200
    manual_property = manual.json()["properties"][0]
    assert manual_property["share"] == "1/2"
    assert manual_property["source"] == "manual"

    await client.post(f"{API}/{response_id}/unlink")
    autolink = await client.post(f"{API}/autolink")
    assert autolink.status_code == 200
    assert autolink.json() == {"checked": 1, "linked": 1}
    async with session_maker() as db:
        properties = await repository.list_properties(db, case["id"])
        assert len(properties) == 1
        assert properties[0].share == "1/2"
        assert properties[0].source == "auto_fio"


async def test_manual_link_keeps_existing_case_property(
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
) -> None:
    """Ручная привязка не добавляет объект с уже имеющимся кадастровым номером."""
    case = await create_case(
        client,
        case_number="99/2026",
        deceased_last_name="Сидоров",
        deceased_first_name="Сидор",
        deceased_middle_name="Сидорович",
        deceased_birth_date="1990-01-01",
    )
    async with session_maker() as db:
        response, _ = await import_xml(db, VYPISKA_XML)
        assert response.case_id is None
        response_id = response.id
        await repository.add_property(
            db,
            {
                "case_id": case["id"],
                "cadastral_number": "02:59:000000:2",
                "object_type": "Квартира",
                "source": "manual",
            },
        )
        await db.commit()

    linked = await client.post(
        f"{API}/{response_id}/link", json={"case_id": case["id"]}
    )
    assert linked.status_code == 200
    assert linked.json()["properties"] == []

    async with session_maker() as db:
        properties = await repository.list_properties(db, case["id"])
        assert len(properties) == 1
        assert properties[0].cadastral_number == "02:59:000000:2"
        assert properties[0].source == "manual"
        assert properties[0].source_response_id is None


def html_letter(
    html: str,
    message_id: str = "<letter@rosreestr.ru>",
    sender: str = "Росреестр <noreply-site@rosreestr.ru>",
    subject: str = "Уведомление о завершении обработки обращения",
) -> bytes:
    """Письмо Росреестра с HTML-частью: plain-текст и ссылка на документ."""
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = sender
    message["To"] = "notary@example.test"
    message["Date"] = "Fri, 11 Dec 2026 14:06:51 +0300"
    message["Message-ID"] = message_id
    message.set_content("Чтобы скачать документ, перейдите по ссылке.")
    message.add_alternative(html, subtype="html")
    return message.as_bytes()


def test_collect_links_only_rosreestr_downloads() -> None:
    """Из письма берутся только ссылки файлового хранилища Росреестра."""
    raw = html_letter(
        '<p>Скачать: <a href="https://lk.rosreestr.ru/filestorage/download'
        '?token=abc&amp;id=1">документ</a></p>'
        '<p><a href="https://example.com/filestorage/download?token=evil">'
        "чужое</a></p>"
        '<p><a href="https://lk.rosreestr.ru/other?token=abc">не файл</a></p>'
        '<p><a href="https://lk.rosreestr.ru/filestorage/download'
        '?token=abc&amp;id=1">повтор</a></p>'
    )
    links = mail_receiver._collect_links(email.message_from_bytes(raw))
    assert links == ["https://lk.rosreestr.ru/filestorage/download?token=abc&id=1"]


def test_download_file_name_uses_subject_for_generic_name() -> None:
    """Если XML не разобран, result.zip заменяется темой письма и КУВД."""
    name = mail_receiver._download_file_name(
        'attachment; filename="result.zip"',
        "Уведомление о завершении обработки обращения",
        "<p>Заявление № <b>КУВД-001/2026-87129860</b></p>",
        b"PK\x03\x04",
    )
    assert name.startswith("Уведомление о завершении обработки обращения")
    assert "КУВД-001-2026-87129860" in name
    assert name.endswith(".zip")


def test_download_file_name_keeps_server_name() -> None:
    """Серверное имя остаётся, когда XML не разобран (запасной вариант)."""
    name = mail_receiver._download_file_name(
        'attachment; filename="Выписка_ЕГРН.zip"',
        "Уведомление",
        "",
        b"PK\x03\x04",
    )
    assert name == "Выписка_ЕГРН.zip"


def test_download_file_name_uses_pdf_form_without_xml() -> None:
    """Архив без XML: «Документ_<дата> <имя PDF>.zip», дата — создание PDF."""
    data = zip_bytes(
        {"Справка о выплате пая.pdf": b"%PDF-1.7"}, date_time=PDF_ZIP_DATE
    )
    assert (
        mail_receiver.short_download_name(data)
        == "Документ_2026-12-11 Справка о выплате пая.zip"
    )
    # PDF нет — имени не придумываем: маршрут скачивания оставит сохранённое
    assert mail_receiver.short_download_name(zip_bytes({"readme.txt": b"x"})) == ""


def test_download_file_name_follows_person_rights_rule() -> None:
    """Имя — по шаблону правил: тип, дата ISO и ФИО (раздел 11)."""
    data = zip_bytes({"report.xml": SPRAVKA_XML.encode("utf-8")})
    name = mail_receiver._download_file_name(
        'attachment; filename="result.zip"',
        "Уведомление о завершении обработки обращения",
        "",
        data,
        datetime(2026, 1, 15, 10, 0, tzinfo=timezone.utc),
    )
    assert name == f"{DOC_TYPE_PERSON_RIGHTS}_2026-01-15_Иванов Иван Иванович.zip"
    assert display_name(name, DOC_TYPE_PERSON_RIGHTS) == (
        "Справка о правах отдельного лица Иванов Иван Иванович"
    )


def test_download_file_name_follows_extract_rule() -> None:
    """В хвосте имени — тип и адрес первого объекта, как в примерах правил."""
    data = zip_bytes({"report.xml": VYPISKA_XML.encode("utf-8")})
    name = mail_receiver._download_file_name(
        'attachment; filename="result.zip"',
        "Уведомление",
        "",
        data,
        datetime(2026, 1, 15, 10, 0, tzinfo=timezone.utc),
    )
    assert name == (
        "Выписка рег. прав._2026-01-15_Квартира_"
        "Респ.Башкортостан, г. Салават, ул. Мира, д. 3, кв. 4.zip"
    )
    assert display_name(name, DOC_TYPE_RIGHTS_EXTRACT) == (
        "Выписка из ЕГРН о правах Респ.Башкортостан, г. Салават, "
        "ул. Мира, д. 3, кв. 4"
    )


def test_download_file_name_follows_after_registration_rules() -> None:
    """Выписки после регистрации: тип в имени файла и на экране.

    Старый формат: «Выписка после регистрации_<дата>_…». Новый формат:
    внутренний ключ типа оканчивается на «:», в имени файла двоеточие
    заменяется дефисом перед датой, на экране тип печатается без «:» —
    как у старого формата.
    """
    received = datetime(2026, 1, 15, 10, 0, tzinfo=timezone.utc)
    old_data = zip_bytes({"report.xml": AFTER_REG_OLD_XML.encode("utf-8")})
    old_name = mail_receiver._download_file_name(
        'attachment; filename="result.zip"', "Уведомление", "", old_data, received
    )
    assert old_name == (
        "Выписка после регистрации_2026-01-15_Квартира_"
        "Респ.Башкортостан, г.о. город Салават, г. Салават, "
        "ул. Уфимская, д. 84, кв. 40.zip"
    )
    assert mail_receiver.short_download_name(old_data, received) == (
        "Выписка после регистрации_2026-01-15_Квартира_ул. Уфимская, 84-40.zip"
    )
    assert display_name(old_name, DOC_TYPE_RIGHTS_AFTER_REG) == (
        "Выписка после регистрации Респ.Башкортостан, г.о. город Салават, "
        "г. Салават, ул. Уфимская, д. 84, кв. 40"
    )

    new_data = zip_bytes({"report.xml": AFTER_REG_NEW_XML.encode("utf-8")})
    new_name = mail_receiver._download_file_name(
        'attachment; filename="result.zip"', "Уведомление", "", new_data, received
    )
    assert new_name == (
        "Выписка после регистрации-2026-01-15_Помещение_"
        "Респ.Башкортостан, г.о. город Салават, г. Салават, "
        "ул. Хирургическая, д. 4, кв. 74.zip"
    )
    assert mail_receiver.short_download_name(new_data, received) == (
        "Выписка после регистрации-2026-01-15_Помещение_"
        "ул. Хирургическая, 4-74.zip"
    )
    assert display_name(new_name, DOC_TYPE_RIGHTS_AFTER_REG_NEW) == (
        "Выписка после регистрации Респ.Башкортостан, г.о. город Салават, "
        "г. Салават, ул. Хирургическая, д. 4, кв. 74"
    )
    assert ":" not in new_name


def test_download_file_name_uses_member_date() -> None:
    """Дата выдачи из имени XML важнее даты письма (раздел 1 правил)."""
    data = zip_bytes(
        {
            "report-1234-Vedomstvo-2025-09-11-398296-02-01[0].xml": (
                SPRAVKA_XML.encode("utf-8")
            )
        }
    )
    name = mail_receiver._download_file_name(
        'attachment; filename="result.zip"',
        "Уведомление",
        "",
        data,
        datetime(2026, 1, 15, 10, 0, tzinfo=timezone.utc),
    )
    assert name == (
        f"{DOC_TYPE_PERSON_RIGHTS}_2025-09-11_Иванов Иван Иванович.zip"
    )


def test_download_file_name_drops_country_and_shortens_republic() -> None:
    """«Российская Федерация» из адреса убирается, «Республика» → «Респ.»."""
    xml = VYPISKA_XML.replace(
        "Республика Башкортостан",
        "Российская Федерация, Республика Башкортостан",
    )
    data = zip_bytes({"report.xml": xml.encode("utf-8")})
    name = mail_receiver._download_file_name(
        'attachment; filename="result.zip"',
        "Уведомление",
        "",
        data,
        datetime(2026, 1, 15, 10, 0, tzinfo=timezone.utc),
    )
    assert "Российская Федерация" not in name
    assert name == (
        "Выписка рег. прав._2026-01-15_Квартира_"
        "Респ.Башкортостан, г. Салават, ул. Мира, д. 3, кв. 4.zip"
    )


def test_short_address_matches_user_example() -> None:
    """Пример заказчика: страна убрана, «Республика» стала «Респ.» без пробела."""
    source = (
        "Российская Федерация, Республика Башкортостан, г.о. город Салават, "
        "г. Салават, б-р Космонавтов, д. 6, кв. 105"
    )
    assert mail_receiver._short_address(source) == (
        "Респ.Башкортостан, г.о. город Салават, г. Салават, "
        "б-р Космонавтов, д. 6, кв. 105"
    )


def test_short_address_drops_orientation_prefix() -> None:
    """В имени файла адрес без фразы об ориентире, страна и «Республика» сокращены."""
    source = (
        f"{ORIENTATION_PREFIX}Российская Федерация, Республика Башкортостан, "
        "г. Салават, ул. Ягодная, з/у 1"
    )
    assert mail_receiver._short_address(source) == (
        "Респ.Башкортостан, г. Салават, ул. Ягодная, з/у 1"
    )


def test_short_download_name_uses_street_house_and_flat() -> None:
    """Скачивание: «улица, дом-квартира» вместо полного адреса с регионом."""
    xml = vypiska_with_address(
        FIAS_ROOM_ADDRESS,
        "Российская Федерация, Республика Башкортостан, г.о. город Салават, "
        "г. Салават, ул. Мира, д. 3, кв. 4",
    )
    data = zip_bytes({"report.xml": xml.encode("utf-8")})
    name = mail_receiver.short_download_name(
        data, datetime(2026, 1, 15, 10, 0, tzinfo=timezone.utc)
    )
    assert name == "Выписка о правах 2026-01-15_Квартира_ул. Мира, 3-4.zip"
    # Имя по шаблону раздела 11 не меняется: короткое — только у скачивания
    assert mail_receiver.rename_by_rules(data).endswith(
        "_Квартира_Респ.Башкортостан, г.о. город Салават, г. Салават, "
        "ул. Мира, д. 3, кв. 4.zip"
    )


def test_short_download_name_keeps_house_without_flat() -> None:
    """Дом без квартиры пишется единообразно — «улица, дом» без «д.»."""
    xml = vypiska_with_address(
        """
      <address_gar>
        <street><type>ул.</type><name>Бурангулова</name></street>
        <house><type>д.</type><name>29</name></house>
      </address_gar>
""",
        "Республика Башкортостан, г.Мелеуз, ул.Бурангулова, д.29",
    )
    data = zip_bytes({"report.xml": xml.encode("utf-8")})
    name = mail_receiver.short_download_name(
        data, datetime(2026, 1, 15, 10, 0, tzinfo=timezone.utc)
    )
    assert name == (
        "Выписка о правах 2026-01-15_Квартира_ул.Бурангулова, 29.zip"
    )


def test_short_download_name_keeps_land_tail() -> None:
    """Участок без дома: после улицы остаётся «з/у 34» (в имени «з-у»)."""
    xml = vypiska_with_address(
        """
      <address_gar>
        <street><type>ул.</type><name>Урожайная</name></street>
        <land><type>з/у</type><name>34</name></land>
      </address_gar>
""",
        "Российская Федерация, Республика Башкортостан, г. Салават, "
        "ул. Урожайная, з/у 34",
    )
    data = zip_bytes({"report.xml": xml.encode("utf-8")})
    name = mail_receiver.short_download_name(
        data, datetime(2026, 1, 15, 10, 0, tzinfo=timezone.utc)
    )
    assert name == (
        "Выписка о правах 2026-01-15_Квартира_ул. Урожайная, з-у 34.zip"
    )


def test_download_file_name_renames_object_extract_land() -> None:
    """«Выписка из ЕГРН об объекте»: в имени при скачивании — «Выписка об
    объекте <дата>», тип объекта сокращён: «Земельный участок» → «Зем.участок»."""
    data = zip_bytes(
        {"report.xml": land_extract("extract_about_property_land").encode("utf-8")}
    )
    received = datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc)
    assert parse_attachment("report.zip", data).doc_type == DOC_TYPE_EXTRACT
    assert mail_receiver.short_download_name(data, received) == (
        "Выписка об объекте 2026-12-18_Зем.участок_ул. Ягодная, з-у 1.zip"
    )


def test_short_download_name_shortens_land_object_type() -> None:
    """Тип объекта «Земельный участок» в имени при скачивании — «Зем.участок»,
    а имя по шаблону и экранное имя оставляют тип полным."""
    data = zip_bytes(
        {"report.xml": land_extract("extract_base_params_land").encode("utf-8")}
    )
    received = datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc)
    assert mail_receiver.short_download_name(data, received) == (
        "Выписка о правах 2026-12-18_Зем.участок_ул. Ягодная, з-у 1.zip"
    )
    template_name = mail_receiver.rename_by_rules(data, received)
    assert template_name == (
        "Выписка рег. прав._2026-12-18_Земельный участок_"
        "Респ.Башкортостан, г. Салават, ул. Ягодная, з-у 1.zip"
    )
    assert display_name(template_name, DOC_TYPE_RIGHTS_EXTRACT) == (
        "Выписка из ЕГРН о правах Респ.Башкортостан, г. Салават, "
        "ул. Ягодная, з-у 1"
    )


def test_rename_by_rules_drops_orientation_prefix() -> None:
    """Имя по шаблону раздела 11: без фразы об ориентире и с сокращённым адресом."""
    address = (
        "Российская Федерация, Республика Башкортостан, г. Салават, "
        "ул. Ягодная, з/у 1"
    )
    xml = land_extract("extract_base_params_land").replace(
        "Республика Башкортостан, г. Салават, ул. Ягодная, з/у 1",
        f"{ORIENTATION_PREFIX}{address}",
    )
    data = zip_bytes({"report.xml": xml.encode("utf-8")})
    received = datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc)
    name = mail_receiver.rename_by_rules(data, received)
    assert "Местоположение установлено" not in name
    assert name == (
        "Выписка рег. прав._2026-12-18_Земельный участок_"
        "Респ.Башкортостан, г. Салават, ул. Ягодная, з-у 1.zip"
    )
    assert mail_receiver.short_download_name(data, received) == (
        "Выписка о правах 2026-12-18_Зем.участок_ул. Ягодная, з-у 1.zip"
    )


async def test_download_name_drops_orientation_prefix_from_fallback() -> None:
    """Без архива возвращается сохранённое имя без фразы об ориентире."""
    fallback = (
        "Выписка рег. прав._2026-12-18_Земельный участок_"
        "Местоположение установлено относительно ориентира, расположенного "
        "в границах участка. Почтовый адрес ориентира- респ Башкортоста.zip"
    )
    name = await rosreestr_files.download_name(
        None, fallback, datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc)
    )
    assert name == (
        "Выписка рег. прав._2026-12-18_Земельный участок_респ Башкортоста.zip"
    )


def test_short_download_name_keeps_apartment_list() -> None:
    """Список квартир в дефисный формат не укладывается — адрес как в XML."""
    xml = vypiska_with_address(
        """
      <address_fias>
        <detailed_level>
          <street><type_street>ул</type_street>
            <name_street>Калинина</name_street></street>
          <level1><type_level1>д</type_level1>
            <name_level1>39</name_level1></level1>
          <apartment><type_apartment>кв</type_apartment>
            <name_apartment>1, 2, 3, 4, 5, 6</name_apartment></apartment>
        </detailed_level>
      </address_fias>
""",
        "Республика Башкортостан, г. Салават, ул. Калинина, д. 39, "
        "кв. 1, 2, 3, 4, 5, 6",
    )
    data = zip_bytes({"report.xml": xml.encode("utf-8")})
    name = mail_receiver.short_download_name(
        data, datetime(2026, 1, 15, 10, 0, tzinfo=timezone.utc)
    )
    assert name == (
        "Выписка о правах 2026-01-15_Квартира_"
        "ул. Калинина, д. 39, кв. 1, 2, 3, 4, 5, 6.zip"
    )


def test_short_download_name_skips_territory_without_street() -> None:
    """Садовое товарищество без улицы: имя файла остаётся прежним."""
    xml = vypiska_with_address(
        """
      <address_gar>
        <territory><type>снт</type>
          <name>Садоводческое товарищество N4</name></territory>
        <land><type>з/у</type><name>282</name></land>
      </address_gar>
""",
        "Республика Башкортостан, г. Салават, "
        "снт Садоводческое товарищество N4, з/у 282",
    )
    data = zip_bytes({"report.xml": xml.encode("utf-8")})
    assert (
        mail_receiver.short_download_name(
            data, datetime(2026, 1, 15, 10, 0, tzinfo=timezone.utc)
        )
        == ""
    )


def test_short_download_name_keeps_person_rights_fio() -> None:
    """Справка о правах отдельного лица называется по ФИО, как при импорте."""
    street = (
        "<address_fias><detailed_level>"
        "<street><type_street>ул</type_street>"
        "<name_street>Ленина</name_street></street>"
        "<level1><type_level1>д</type_level1>"
        "<name_level1>1</name_level1></level1>"
        "<apartment><type_apartment>кв</type_apartment>"
        "<name_apartment>2</name_apartment></apartment>"
        "</detailed_level></address_fias>"
    )
    xml = SPRAVKA_XML.replace("<readable_address>", f"{street}<readable_address>")
    parsed = parse_attachment("report.xml", xml.encode("utf-8"))
    assert parsed.properties[0].address_short == "ул. Ленина, 1-2"
    data = zip_bytes({"report.xml": xml.encode("utf-8")})
    assert (
        mail_receiver.short_download_name(
            data, datetime(2026, 1, 15, 10, 0, tzinfo=timezone.utc)
        )
        == ""
    )


def test_parse_address_short_does_not_replace_address() -> None:
    """Короткий адрес дополняет полный: полный остаётся для экрана и поиска."""
    readable = (
        "Российская Федерация, Республика Башкортостан, г.о. город Салават, "
        "г. Салават, б-р Космонавтов, д. 6, кв. 105"
    )
    xml = vypiska_with_address(GAR_ROOM_ADDRESS, readable)
    first = parse_attachment("report.xml", xml.encode("utf-8")).properties[0]
    assert first.address == readable
    assert first.address_short == "б-р Космонавтов, 6-105"


def test_parse_address_drops_orientation_prefix() -> None:
    """Поле адреса: фраза об ориентире отброшена и в readable_address,
    и в запасном position_description."""
    address = (
        "Российская Федерация, Республика Башкортостан, г. Салават, "
        "ул. Ягодная, з/у 1"
    )
    source = "Республика Башкортостан, г. Салават, ул. Ягодная, з/у 1"
    base = land_extract("extract_about_property_land")
    readable_xml = base.replace(source, f"{ORIENTATION_PREFIX}{address}")
    description_xml = base.replace(
        f"<readable_address>{source}</readable_address>",
        f"<position_description>{ORIENTATION_PREFIX}{address}"
        "</position_description>",
    )
    for xml in (readable_xml, description_xml):
        first = parse_attachment("report.xml", xml.encode("utf-8")).properties[0]
        assert first.address == address
        assert first.address_short == "ул. Ягодная, з/у 1"


async def test_download_gets_short_name_while_stored_name_is_kept(
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
) -> None:
    """Имя скачивания — в заголовке ответа и в поле «Имя файла» карточки."""
    xml = vypiska_with_address(
        FIAS_ROOM_ADDRESS,
        "Российская Федерация, Республика Башкортостан, г.о. город Салават, "
        "г. Салават, ул. Мира, д. 3, кв. 4",
    )
    data = zip_bytes(
        {
            "report-1234-Vedomstvo-2026-01-15-398296-02-01[0].xml": (
                xml.encode("utf-8")
            )
        }
    )
    full_name = (
        "Выписка рег. прав._2026-01-15_Квартира_Респ.Башкортостан, "
        "г.о. город Салават, г. Салават, ул. Мира, д. 3, кв. 4.zip"
    )
    async with session_maker() as db:
        response, _ = await rosreestr_response_service.import_attachment(
            db, attachment(full_name, data, message_id="short-name-1")
        )
        response_id = response.id
        shown = response.display_name
        assert response.file_name == full_name

    short = "Выписка о правах 2026-01-15_Квартира_ул. Мира, 3-4.zip"
    for url in (
        f"{API}/{response_id}/download",
        f"/rosreestr/{response_id}/download",
    ):
        download = await client.get(url)
        assert download.status_code == 200
        assert download.content[:2] == b"PK"
        disposition = download.headers["content-disposition"]
        assert unquote(disposition.split("utf-8''")[-1]) == short

    detail = await client.get(f"/rosreestr/{response_id}")
    # Заголовок карточки — «человеческое» display_name, поле «Имя файла» —
    # то же имя, под которым архив скачивается и ложится в папку дела
    assert shown in detail.text
    assert f'value="{short}"' in detail.text
    assert f'value="{full_name}"' not in detail.text
    async with session_maker() as db:
        stored = await repository.get_response(db, response_id)
        assert stored is not None
        assert stored.file_name == full_name


async def test_detail_file_name_falls_back_without_short_address(
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
) -> None:
    """Справка о правах отдельного лица: короткого имени нет — в карточке file_name."""
    async with session_maker() as db:
        response, _ = await import_xml(
            db, SPRAVKA_XML, message_id="short-name-person-rights"
        )
        response_id = response.id
        stored_name = response.file_name
        assert stored_name.startswith("Справка о правах отд. л._")

    detail = await client.get(f"/rosreestr/{response_id}")
    assert detail.status_code == 200
    assert f'value="{stored_name}"' in detail.text
    download = await client.get(f"/rosreestr/{response_id}/download")
    assert unquote(
        download.headers["content-disposition"].split("utf-8''")[-1]
    ) == stored_name


async def test_detail_file_name_falls_back_without_archive(
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
) -> None:
    """Файл удалён с диска: карточка открывается и показывает file_name."""
    xml = vypiska_with_address(
        FIAS_ROOM_ADDRESS,
        "Российская Федерация, Республика Башкортостан, г.о. город Салават, "
        "г. Салават, ул. Мира, д. 3, кв. 4",
    )
    full_name = (
        "Выписка рег. прав._2026-01-15_Квартира_Респ.Башкортостан, "
        "г.о. город Салават, г. Салават, ул. Мира, д. 3, кв. 4.zip"
    )
    async with session_maker() as db:
        response, _ = await import_xml(
            db, xml, file_name=full_name, message_id="short-name-lost-file"
        )
        response_id = response.id
        stored_path = Path(response.stored_path or "")
        assert stored_path.is_file()
    stored_path.unlink()

    detail = await client.get(f"/rosreestr/{response_id}")
    assert detail.status_code == 200
    assert f'value="{full_name}"' in detail.text


async def test_detail_file_name_falls_back_without_stored_path(
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
) -> None:
    """``stored_path`` пуст: карточка открывается и показывает file_name."""
    async with session_maker() as db:
        response, _ = await import_xml(db, SPRAVKA_XML, message_id="no-stored-path")
        response_id = response.id
        stored_name = response.file_name
        response.stored_path = None
        await db.commit()

    detail = await client.get(f"/rosreestr/{response_id}")
    assert detail.status_code == 200
    assert f'value="{stored_name}"' in detail.text


async def test_link_copies_short_name_to_case_folder(
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
    tmp_path: Path,
) -> None:
    """Копия в папке дела называется так же, как скачивание и поле карточки."""
    case = await create_case(client)
    folder = tmp_path / "НД 2026-12 Иванов И.И"
    folder.mkdir()
    xml = vypiska_with_address(
        FIAS_ROOM_ADDRESS,
        "Российская Федерация, Республика Башкортостан, г.о. город Салават, "
        "г. Салават, ул. Мира, д. 3, кв. 4",
    )
    full_name = (
        "Выписка рег. прав._2026-01-15_Квартира_Респ.Башкортостан, "
        "г.о. город Салават, г. Салават, ул. Мира, д. 3, кв. 4.zip"
    )
    short = "Выписка о правах 2026-01-15_Квартира_ул. Мира, 3-4.zip"
    data = zip_bytes(
        {
            "report-1234-Vedomstvo-2026-01-15-398296-02-01[0].xml": (
                xml.encode("utf-8")
            )
        }
    )
    async with session_maker() as db:
        row = await db.get(Case, case["id"])
        assert row is not None
        row.case_folder = str(folder)
        await db.commit()
        response, _ = await rosreestr_response_service.import_attachment(
            db, attachment(full_name, data, message_id="short-name-copy")
        )
        response_id = response.id
        source = Path(response.stored_path or "")
        assert source.is_file()

    reply = await client.post(
        f"/rosreestr/{response_id}/link", data={"case_id": case["id"]}
    )
    assert reply.status_code == 303
    query = parse_qs(urlparse(reply.headers["location"]).query)
    assert "file_error" not in query
    copied = Path(query["file_copied"][0])
    assert copied == folder / short
    assert copied.read_bytes() == source.read_bytes()

    # Повторная привязка находит ту же копию по содержимому, дубля нет
    again = await client.post(
        f"/rosreestr/{response_id}/link", data={"case_id": case["id"]}
    )
    assert again.status_code == 303
    assert [item.name for item in folder.iterdir()] == [short]


def test_download_link_names_file_by_content(monkeypatch: pytest.MonkeyPatch) -> None:
    """Имя файла из ссылки строится по XML, а не по теме письма."""
    data = zip_bytes({"report.xml": SPRAVKA_XML.encode("utf-8")})
    monkeypatch.setattr(mail_receiver.shutil, "which", lambda name: "curl")
    monkeypatch.setattr(
        mail_receiver,
        "_download_with_curl",
        lambda curl, url: (data, 'attachment; filename="result.zip"'),
    )
    name, payload = mail_receiver._download_link(
        "https://lk.rosreestr.ru/filestorage/download?token=abc",
        "Уведомление о завершении обработки обращения",
        "",
        datetime(2026, 1, 15, 10, 0, tzinfo=timezone.utc),
    )
    assert payload == data
    assert name == (
        f"{DOC_TYPE_PERSON_RIGHTS}_2026-01-15_Иванов Иван Иванович.zip"
    )


class FakeImap:
    """Минимальный IMAP: отдаёт письма по UID и помнит отметки прочтения.

    ``select`` повторяет поведение настоящего imaplib: строковый аргумент
    команды кодируется как ASCII (русское имя без перекодировки даёт
    UnicodeEncodeError), а байтовый пропускается как есть. Так тесты ловят
    возврат прежней ошибки и проверяют откат на UTF-8.
    """

    letters: dict[bytes, bytes] = {}
    stored: list[bytes] = []
    selected: list[str | bytes] = []
    searches: list[tuple[object, ...]] = []

    def __init__(self, *args: object, **kwargs: object) -> None:
        pass

    def login(self, user: str, password: str) -> tuple[str, list[bytes]]:
        return "OK", [b""]

    def select(
        self, folder: str | bytes, readonly: bool = False
    ) -> tuple[str, list[bytes]]:
        if isinstance(folder, str):
            bytes(folder, "ascii")
        self.selected.append(folder)
        return "OK", [b"1"]

    def uid(self, command: str, *args: object):
        if command == "search":
            self.searches.append((command, *args))
            return "OK", [b" ".join(self.letters)]
        if command == "fetch":
            raw = self.letters[args[0]]  # type: ignore[index]
            return "OK", [(b"1 (BODY[] {%d}" % len(raw), raw), b")"]
        if command == "store":
            self.stored.append(args[0])  # type: ignore[arg-type]
            return "OK", [b""]
        raise AssertionError(f"неожиданная команда IMAP: {command}")

    def logout(self) -> tuple[str, list[bytes]]:
        return "BYE", [b""]


def imap_settings() -> SimpleNamespace:
    """Настройки почты для подменённого IMAP-сервера."""
    return SimpleNamespace(
        MAIL_HOST="imap.example.test",
        MAIL_PORT=993,
        MAIL_USER="notary@example.test",
        MAIL_PASSWORD="secret",
        MAIL_FOLDER="INBOX",
    )


def test_fetch_downloads_link_and_marks_seen(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ссылка из письма скачивается, после чего письмо помечается прочитанным."""
    data = zip_bytes({"report.xml": SPRAVKA_XML.encode("utf-8")})
    raw = html_letter(
        '<a href="https://lk.rosreestr.ru/filestorage/download?token=abc">'
        "скачать</a>",
        "<m1@rosreestr.ru>",
    )
    FakeImap.letters = {b"7": raw}
    FakeImap.stored = []
    monkeypatch.setattr(mail_receiver.imaplib, "IMAP4_SSL", FakeImap)
    monkeypatch.setattr(mail_receiver, "get_settings", imap_settings)
    monkeypatch.setattr(
        mail_receiver,
        "_download_link",
        lambda url, subject, body, received_at=None: ("Уведомление.zip", data),
    )
    result = mail_receiver.fetch_attachments()
    assert result.scanned == 1
    assert result.errors == ()
    assert len(result.attachments) == 1
    assert result.attachments[0].file_name == "Уведомление.zip"
    assert result.attachments[0].message_id == "<m1@rosreestr.ru>#0"
    assert result.attachments[0].data == data
    assert FakeImap.stored == [b"7"]


def test_fetch_keeps_letter_unread_when_link_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Неудачное скачивание оставляет письмо непрочитанным для повтора."""
    raw = html_letter(
        '<a href="https://lk.rosreestr.ru/filestorage/download?token=abc">'
        "скачать</a>",
        "<m2@rosreestr.ru>",
    )
    FakeImap.letters = {b"8": raw}
    FakeImap.stored = []
    monkeypatch.setattr(mail_receiver.imaplib, "IMAP4_SSL", FakeImap)
    monkeypatch.setattr(mail_receiver, "get_settings", imap_settings)

    def fail(
        url: str, subject: str, body: str, received_at: object = None
    ) -> tuple[str, bytes]:
        raise mail_receiver.DownloadError("сервер ответил HTTP 403")

    monkeypatch.setattr(mail_receiver, "_download_link", fail)
    result = mail_receiver.fetch_attachments()
    assert result.attachments == ()
    assert any("HTTP 403" in error for error in result.errors)
    assert FakeImap.stored == []


def test_fetch_retries_whole_letter_after_partial_link_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Частичный сбой ссылок не отдаёт файлы: повтор импортирует письмо целиком."""
    raw = html_letter(
        '<a href="https://lk.rosreestr.ru/filestorage/download?token=a">A</a>'
        '<a href="https://lk.rosreestr.ru/filestorage/download?token=b">B</a>',
        "<m3@rosreestr.ru>",
    )
    FakeImap.letters = {b"9": raw}
    FakeImap.stored = []
    monkeypatch.setattr(mail_receiver.imaplib, "IMAP4_SSL", FakeImap)
    monkeypatch.setattr(mail_receiver, "get_settings", imap_settings)

    def flaky(
        url: str, subject: str, body: str, received_at: object = None
    ) -> tuple[str, bytes]:
        if url.endswith("token=b"):
            raise mail_receiver.DownloadError("сервер ответил HTTP 403")
        return "A.zip", b"PK\x03\x04a"

    monkeypatch.setattr(mail_receiver, "_download_link", flaky)
    first = mail_receiver.fetch_attachments()
    assert first.attachments == ()
    assert any("HTTP 403" in error for error in first.errors)
    assert FakeImap.stored == []

    monkeypatch.setattr(
        mail_receiver,
        "_download_link",
        lambda url, subject, body, received_at=None: (
            "A.zip" if url.endswith("token=a") else "B.zip",
            b"PK\x03\x04a" if url.endswith("token=a") else b"PK\x03\x04b",
        ),
    )
    second = mail_receiver.fetch_attachments()
    assert [item.file_name for item in second.attachments] == ["A.zip", "B.zip"]
    assert [item.message_id for item in second.attachments] == [
        "<m3@rosreestr.ru>#0",
        "<m3@rosreestr.ru>#1",
    ]
    assert FakeImap.stored == [b"9"]


def test_fetch_skips_letter_with_duplicate_link_in_batch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Два письма с одной ссылкой: документ скачивается один раз, оба прочитаны."""
    url = "https://lk.rosreestr.ru/filestorage/download?token=dup"
    FakeImap.letters = {
        b"20": html_letter(f'<a href="{url}">скачать</a>', "<m20@x>"),
        b"21": html_letter(f'<a href="{url}">скачать</a>', "<m21@x>"),
    }
    FakeImap.stored = []
    monkeypatch.setattr(mail_receiver.imaplib, "IMAP4_SSL", FakeImap)
    monkeypatch.setattr(mail_receiver, "get_settings", imap_settings)
    downloads: list[str] = []

    def download(
        url_: str, subject: str, body: str, received_at: object = None
    ) -> tuple[str, bytes]:
        downloads.append(url_)
        return "A.zip", b"PK\x03\x04"

    monkeypatch.setattr(mail_receiver, "_download_link", download)
    result = mail_receiver.fetch_attachments()
    assert result.scanned == 2
    assert result.errors == ()
    assert downloads == [url]
    assert [item.message_id for item in result.attachments] == ["<m20@x>#0"]
    assert result.used_links == (url,)
    assert result.duplicates == 1
    assert FakeImap.stored == [b"20", b"21"]


def test_fetch_skips_letter_with_recent_link(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Письмо со ссылкой из истории не скачивается, а только читается."""
    url = "https://lk.rosreestr.ru/filestorage/download?token=old"
    FakeImap.letters = {
        b"30": html_letter(f'<a href="{url}">скачать</a>', "<m30@x>")
    }
    FakeImap.stored = []
    monkeypatch.setattr(mail_receiver.imaplib, "IMAP4_SSL", FakeImap)
    monkeypatch.setattr(mail_receiver, "get_settings", imap_settings)
    downloads: list[str] = []

    def download(
        url_: str, subject: str, body: str, received_at: object = None
    ) -> tuple[str, bytes]:
        downloads.append(url_)
        return "A.zip", b"PK\x03\x04"

    monkeypatch.setattr(mail_receiver, "_download_link", download)
    result = mail_receiver.fetch_attachments(recent_links=(url,))
    assert result.attachments == ()
    assert result.errors == ()
    assert downloads == []
    assert result.duplicates == 1
    assert result.used_links == ()
    assert FakeImap.stored == [b"30"]


def test_fetch_remembers_links_only_after_complete_processing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ссылки письма с ошибкой не запоминаются: повтор скачает его снова."""
    first_url = "https://lk.rosreestr.ru/filestorage/download?token=a"
    second_url = "https://lk.rosreestr.ru/filestorage/download?token=b"
    FakeImap.letters = {
        b"40": html_letter(
            f'<a href="{first_url}">A</a>'
            f'<a href="{second_url}">B</a>',
            "<m40@x>",
        )
    }
    FakeImap.stored = []
    monkeypatch.setattr(mail_receiver.imaplib, "IMAP4_SSL", FakeImap)
    monkeypatch.setattr(mail_receiver, "get_settings", imap_settings)

    def flaky(
        url: str, subject: str, body: str, received_at: object = None
    ) -> tuple[str, bytes]:
        if url == second_url:
            raise mail_receiver.DownloadError("сервер ответил HTTP 403")
        return "A.zip", b"PK\x03\x04"

    monkeypatch.setattr(mail_receiver, "_download_link", flaky)
    failed = mail_receiver.fetch_attachments()
    assert failed.used_links == ()
    assert failed.duplicates == 0
    assert FakeImap.stored == []

    monkeypatch.setattr(
        mail_receiver,
        "_download_link",
        lambda url, subject, body, received_at=None: ("A.zip", b"PK\x03\x04"),
    )
    retried = mail_receiver.fetch_attachments()
    assert retried.used_links == (first_url, second_url)
    assert FakeImap.stored == [b"40"]


def test_fetch_skips_letter_with_duplicate_content(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Тот же PDF по новой ссылке: второе письмо пропускается и читается.

    Росреестр выдаёт на один ответ одноразовый ``token``, поэтому ссылки
    у писем разные, а документ внутри архива — тот же.
    """
    data = zip_bytes({"report.pdf": b"%PDF-1.5\n" + b"pdf-body" * 4})
    markup = (
        '<a href="https://lk.rosreestr.ru/filestorage/download'
        '?token={}">скачать</a>'
    )
    FakeImap.letters = {
        b"50": html_letter(markup.format("first"), "<m50@x>"),
        b"51": html_letter(markup.format("second"), "<m51@x>"),
    }
    FakeImap.stored = []
    monkeypatch.setattr(mail_receiver.imaplib, "IMAP4_SSL", FakeImap)
    monkeypatch.setattr(mail_receiver, "get_settings", imap_settings)
    monkeypatch.setattr(
        mail_receiver,
        "_download_link",
        lambda url, subject, body, received_at=None: ("Выписка.zip", data),
    )
    result = mail_receiver.fetch_attachments()
    assert result.errors == ()
    assert len(result.attachments) == 1
    assert result.duplicates == 1
    assert len(result.used_files) == 1
    assert result.used_files[0]["documents"][0]["kind"] == "pdf"
    assert sorted(FakeImap.stored) == [b"50", b"51"]


def test_fetch_skips_duplicate_file_inside_one_letter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Две ссылки письма на один документ: импортируется только один файл."""
    data = zip_bytes({"report.pdf": b"%PDF-1.5\n" + b"pdf-body" * 4})
    FakeImap.letters = {
        b"55": html_letter(
            '<a href="https://lk.rosreestr.ru/filestorage/download'
            '?token=a">A</a>'
            '<a href="https://lk.rosreestr.ru/filestorage/download'
            '?token=b">B</a>',
            "<m55@x>",
        )
    }
    FakeImap.stored = []
    monkeypatch.setattr(mail_receiver.imaplib, "IMAP4_SSL", FakeImap)
    monkeypatch.setattr(mail_receiver, "get_settings", imap_settings)
    monkeypatch.setattr(
        mail_receiver,
        "_download_link",
        lambda url, subject, body, received_at=None: ("Выписка.zip", data),
    )
    result = mail_receiver.fetch_attachments()
    assert len(result.attachments) == 1
    assert result.duplicates == 1
    assert len(result.used_files) == 1
    assert FakeImap.stored == [b"55"]


def test_fetch_skips_letter_known_by_file_history(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """История файлов: письмо с уже скачанным документом не импортируется."""
    data = zip_bytes({"report.pdf": b"%PDF-1.5\n" + b"pdf-body" * 4})
    record = rosreestr_fingerprint.make_record(
        rosreestr_fingerprint.describe_archive(data, "Выписка.zip"),
        file_name="Выписка.zip",
    )
    url = "https://lk.rosreestr.ru/filestorage/download?token=new"
    FakeImap.letters = {
        b"60": html_letter(f'<a href="{url}">скачать</a>', "<m60@x>")
    }
    FakeImap.stored = []
    monkeypatch.setattr(mail_receiver.imaplib, "IMAP4_SSL", FakeImap)
    monkeypatch.setattr(mail_receiver, "get_settings", imap_settings)
    monkeypatch.setattr(
        mail_receiver,
        "_download_link",
        lambda url, subject, body, received_at=None: ("Выписка.zip", data),
    )
    result = mail_receiver.fetch_attachments(recent_files=(record,))
    assert result.attachments == ()
    assert result.used_files == ()
    assert result.duplicates == 1
    assert FakeImap.stored == [b"60"]


def test_fetch_skips_letter_known_by_content_hashes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Отпечаток из базы (rosreestr_response_hashes) ловит дубль без истории.

    История файлов помнит только последние десять, а база — все
    импортированные ответы: письмо-дубль по новой ссылке пропускается,
    даже когда ``recent_files.json`` пуст.
    """
    data = zip_bytes({"report.pdf": b"%PDF-1.5\n" + b"pdf-body" * 4})
    known = rosreestr_fingerprint.describe_archive(
        data, "Выписка.zip"
    ).identity_hashes
    url = "https://lk.rosreestr.ru/filestorage/download?token=db"
    FakeImap.letters = {
        b"61": html_letter(f'<a href="{url}">скачать</a>', "<m61@x>")
    }
    FakeImap.stored = []
    monkeypatch.setattr(mail_receiver.imaplib, "IMAP4_SSL", FakeImap)
    monkeypatch.setattr(mail_receiver, "get_settings", imap_settings)
    monkeypatch.setattr(
        mail_receiver,
        "_download_link",
        lambda url, subject, body, received_at=None: ("Выписка.zip", data),
    )
    result = mail_receiver.fetch_attachments(known_hashes=known)
    assert result.attachments == ()
    assert result.used_files == ()
    assert result.duplicates == 1
    assert FakeImap.stored == [b"61"]


def test_fetch_remembers_files_only_after_complete_processing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Файл письма с ошибкой другой ссылки в историю не попадает."""
    data = zip_bytes({"report.pdf": b"%PDF-1.5\n" + b"pdf-body" * 4})
    first_url = "https://lk.rosreestr.ru/filestorage/download?token=a"
    second_url = "https://lk.rosreestr.ru/filestorage/download?token=b"
    FakeImap.letters = {
        b"70": html_letter(
            f'<a href="{first_url}">A</a>'
            f'<a href="{second_url}">B</a>',
            "<m70@x>",
        )
    }
    FakeImap.stored = []
    monkeypatch.setattr(mail_receiver.imaplib, "IMAP4_SSL", FakeImap)
    monkeypatch.setattr(mail_receiver, "get_settings", imap_settings)

    def flaky(
        url: str, subject: str, body: str, received_at: object = None
    ) -> tuple[str, bytes]:
        if url == second_url:
            raise mail_receiver.DownloadError("сервер ответил HTTP 403")
        return "Выписка.zip", data

    monkeypatch.setattr(mail_receiver, "_download_link", flaky)
    failed = mail_receiver.fetch_attachments()
    assert failed.attachments == ()
    assert failed.used_files == ()
    assert failed.duplicates == 0
    assert FakeImap.stored == []



@pytest.mark.parametrize(
    "subject",
    (
        "Уведомление о приеме запроса КУВД-001/2026-87129860",
        "Уведомление о приеме заявления № 1234567",
        "УВЕДОМЛЕНИЕ ОБ ИЗМЕНЕНИИ ПЛАНОВОЙ ДАТЫ",
    ),
)
def test_fetch_marks_notice_read_without_processing(
    monkeypatch: pytest.MonkeyPatch, subject: str
) -> None:
    """Письмо-уведомление помечается прочитанным, файлы не скачиваются."""
    raw = html_letter(
        '<a href="https://lk.rosreestr.ru/filestorage/download?token=abc">'
        "скачать</a>",
        "<m4@rosreestr.ru>",
        subject=subject,
    )
    FakeImap.letters = {b"10": raw}
    FakeImap.stored = []
    monkeypatch.setattr(mail_receiver.imaplib, "IMAP4_SSL", FakeImap)
    monkeypatch.setattr(mail_receiver, "get_settings", imap_settings)
    downloads: list[str] = []

    def download(
        url: str, subject_: str, body: str, received_at: object = None
    ) -> tuple[str, bytes]:
        downloads.append(url)
        return "A.zip", b"PK\x03\x04"

    monkeypatch.setattr(mail_receiver, "_download_link", download)
    result = mail_receiver.fetch_attachments()
    assert result.scanned == 1
    assert result.attachments == ()
    assert result.errors == ()
    assert downloads == []
    assert FakeImap.stored == [b"10"]


def test_modified_utf7_encodes_russian_folder() -> None:
    """Русское имя папки переводится в modified UTF-7 (RFC 3501, раздел 5.1.3)."""
    assert mail_receiver._modified_utf7("INBOX") == "INBOX"
    assert mail_receiver._modified_utf7("Росреестр") == (
        "&BCAEPgRBBEAENQQ1BEEEQgRA-"
    )
    assert mail_receiver._modified_utf7("Входящие") == (
        "&BBIERQQ+BDQETwRJBDgENQ-"
    )
    assert mail_receiver._modified_utf7("Росреестр/Ответы") == (
        "&BCAEPgRBBEAENQQ1BEEEQgRA-/&BB4EQgQyBDUEQgRL-"
    )
    # «&» в имени папки — литеральный амперсанд, в UTF-7 он пишется как «&-»
    assert mail_receiver._modified_utf7("A&B") == "A&-B"


def test_modified_utf7_matches_name_from_server() -> None:
    """Имя кодируется так же, как его отдаёт ``LIST`` imap.mail.ru.

    Сервер вернул ``&BCAEMAQxBD4EQgQw-/Rosreestr`` — с «&» в начале группы,
    поэтому и в команде ``SELECT`` группа начинается с «&», а не с «+».
    """
    assert mail_receiver._modified_utf7("Работа/Rosreestr") == (
        "&BCAEMAQxBD4EQgQw-/Rosreestr"
    )


def test_fetch_selects_russian_folder(monkeypatch: pytest.MonkeyPatch) -> None:
    """Папка «Росреестр» выбирается без UnicodeEncodeError: уходит UTF-7."""
    FakeImap.letters = {b"11": html_letter("<p>Ответ Росреестра</p>", "<m11@x>")}
    FakeImap.stored = []
    FakeImap.selected = []
    monkeypatch.setattr(mail_receiver.imaplib, "IMAP4_SSL", FakeImap)
    box = mail_receiver.Mailbox(
        host="imap.example.test",
        port=993,
        user="notary@example.test",
        password="secret",
        folder="Росреестр",
    )
    result = mail_receiver.fetch_attachments(box)
    assert result.scanned == 1
    assert result.errors == ()
    assert FakeImap.selected == ['"&BCAEPgRBBEAENQQ1BEEEQgRA-"']


def test_fetch_reports_unavailable_folder(monkeypatch: pytest.MonkeyPatch) -> None:
    """Недоступная папка — понятное сообщение MailError, а не падение."""

    class NoFolder(FakeImap):
        def select(
            self, folder: str | bytes, readonly: bool = False
        ) -> tuple[str, list[bytes]]:
            super().select(folder, readonly)
            return "NO", [b"[NONEXISTENT] Folder not exists"]

    monkeypatch.setattr(mail_receiver.imaplib, "IMAP4_SSL", NoFolder)
    box = mail_receiver.Mailbox(
        host="imap.example.test",
        port=993,
        user="notary@example.test",
        password="secret",
        folder="Росреестр",
    )
    with pytest.raises(mail_receiver.MailError) as error:
        mail_receiver.fetch_attachments(box)
    assert "папка «Росреестр» недоступна" in str(error.value)


def test_folder_candidates_try_utf7_then_utf8() -> None:
    """Кандидаты SELECT: сначала UTF-7, затем UTF-8; ASCII-имя — одна попытка."""
    assert mail_receiver._folder_candidates("INBOX") == ('"INBOX"',)
    assert mail_receiver._folder_candidates("Работа/Rosreestr") == (
        '"&BCAEMAQxBD4EQgQw-/Rosreestr"',
        b'"\xd0\xa0\xd0\xb0\xd0\xb1\xd0\xbe\xd1\x82\xd0\xb0/Rosreestr"',
    )


def test_fetch_retries_folder_as_utf8(monkeypatch: pytest.MonkeyPatch) -> None:
    """Сервер, отвергший UTF-7, открывает папку именем в UTF-8.

    Так ведёт себя ``imap.mail.ru``: в ``LIST`` имя приходит в UTF-7, а
    ``SELECT`` с UTF-7 отвечает ``NO [NONEXISTENT]``; папка «Работа/Rosreestr»
    открывается, только когда имя передано байтами UTF-8.
    """

    class Utf8OnlyImap(FakeImap):
        """UTF-7 (строка) — отказ, UTF-8 (байты) — успех."""

        def select(
            self, folder: str | bytes, readonly: bool = False
        ) -> tuple[str, list[bytes]]:
            status, data = super().select(folder, readonly)
            if isinstance(folder, str):
                return "NO", [b"[NONEXISTENT] Folder not exists"]
            return status, data

    FakeImap.letters = {b"12": html_letter("<p>Ответ Росреестра</p>", "<m12@x>")}
    FakeImap.stored = []
    FakeImap.selected = []
    monkeypatch.setattr(mail_receiver.imaplib, "IMAP4_SSL", Utf8OnlyImap)
    box = mail_receiver.Mailbox(
        host="imap.example.test",
        port=993,
        user="notary@example.test",
        password="secret",
        folder="Работа/Rosreestr",
    )
    result = mail_receiver.fetch_attachments(box)
    assert result.scanned == 1
    assert result.errors == ()
    assert FakeImap.selected == [
        '"&BCAEMAQxBD4EQgQw-/Rosreestr"',
        b'"\xd0\xa0\xd0\xb0\xd0\xb1\xd0\xbe\xd1\x82\xd0\xb0/Rosreestr"',
    ]


def test_sender_matches_ignores_case_and_display_name() -> None:
    """Адрес из поля сравнивается с адресом в From, а не с именем отправителя."""
    assert mail_receiver._sender_matches(
        "Росреестр <Noreply-Site@Rosreestr.ru>", "noreply-site@rosreestr.ru"
    )
    assert not mail_receiver._sender_matches(
        "Другой <other@example.ru>", "noreply-site@rosreestr.ru"
    )
    # Пустой фильтр — подходит любое письмо
    assert mail_receiver._sender_matches("Другой <other@example.ru>", "")


def test_fetch_reads_only_letters_from_sender_filter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Проверяются письма только от адресата: чужое не импортируется и не читается.

    Сервер получает критерий ``FROM``, а заголовок From проверяется ещё раз:
    даже если сервер вернул чужое письмо, в раздел оно не попадёт и останется
    непрочитанным.
    """
    own = html_letter(
        '<a href="https://lk.rosreestr.ru/filestorage/download?token=own">'
        "скачать</a>",
        "<own@rosreestr.ru>",
    )
    alien = html_letter(
        '<a href="https://lk.rosreestr.ru/filestorage/download?token=alien">'
        "скачать</a>",
        "<alien@example.test>",
        sender="Рассылка <spam@example.test>",
    )
    FakeImap.letters = {b"21": own, b"22": alien}
    FakeImap.stored = []
    FakeImap.searches = []
    monkeypatch.setattr(mail_receiver.imaplib, "IMAP4_SSL", FakeImap)
    monkeypatch.setattr(
        mail_receiver,
        "_download_link",
        lambda url, subject, body, received_at=None: ("Ответ.zip", b"PK\x03\x04"),
    )
    box = mail_receiver.Mailbox(
        host="imap.example.test",
        port=993,
        user="notary@example.test",
        password="secret",
        folder="INBOX",
        sender_filter="noreply-site@rosreestr.ru",
    )
    result = mail_receiver.fetch_attachments(box)
    assert result.scanned == 2
    assert result.errors == ()
    assert [item.message_id for item in result.attachments] == [
        "<own@rosreestr.ru>#0"
    ]
    assert FakeImap.stored == [b"21"]
    assert FakeImap.searches == [
        ("search", None, "UNSEEN", "FROM", '"noreply-site@rosreestr.ru"')
    ]


def test_fetch_without_sender_filter_searches_all_unread(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Пустое поле «Проверять письма от адресата» — читаются все письма папки."""
    FakeImap.letters = {
        b"31": html_letter("<p>Ответ</p>", "<any@rosreestr.ru>")
    }
    FakeImap.stored = []
    FakeImap.searches = []
    monkeypatch.setattr(mail_receiver.imaplib, "IMAP4_SSL", FakeImap)
    box = mail_receiver.Mailbox(
        host="imap.example.test",
        port=993,
        user="notary@example.test",
        password="secret",
        folder="INBOX",
    )
    result = mail_receiver.fetch_attachments(box)
    assert result.errors == ()
    assert FakeImap.searches == [("search", None, "UNSEEN")]


def mailbox_for_check(folder: str = "INBOX") -> mail_receiver.Mailbox:
    """Ящик для проверки доступа: те же данные, что нотариус вводит в форме."""
    return mail_receiver.Mailbox(
        host="imap.example.test",
        port=993,
        user="notary@example.test",
        password="secret",
        folder=folder,
    )


def test_check_mailbox_opens_folder_readonly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Проверка доступа открывает папку на чтение и отдаёт число писем."""

    class ReadOnlyImap(FakeImap):
        """Помнит, с каким признаком «только чтение» открывалась папка."""

        flags: list[bool] = []

        def select(
            self, folder: str | bytes, readonly: bool = False
        ) -> tuple[str, list[bytes]]:
            self.flags.append(readonly)
            return super().select(folder, readonly)

    ReadOnlyImap.selected = []
    ReadOnlyImap.flags = []
    monkeypatch.setattr(mail_receiver.imaplib, "IMAP4_SSL", ReadOnlyImap)
    status = mail_receiver.check_mailbox(mailbox_for_check("Работа/Rosreestr"))
    assert status.folder == "Работа/Rosreestr"
    assert status.messages == 1
    assert ReadOnlyImap.flags == [True]
    assert ReadOnlyImap.selected == ['"&BCAEMAQxBD4EQgQw-/Rosreestr"']


def test_check_mailbox_reports_bad_login(monkeypatch: pytest.MonkeyPatch) -> None:
    """Неверный пароль — понятное сообщение, и в нём нет самого пароля."""

    class BadLogin(FakeImap):
        def login(self, user: str, password: str) -> tuple[str, list[bytes]]:
            raise mail_receiver.imaplib.IMAP4.error(
                "AUTHENTICATIONFAILED Invalid credentials"
            )

    monkeypatch.setattr(mail_receiver.imaplib, "IMAP4_SSL", BadLogin)
    with pytest.raises(mail_receiver.MailError) as error:
        mail_receiver.check_mailbox(mailbox_for_check())
    text = str(error.value)
    assert "не удалось войти" in text
    assert "пароль приложения" in text
    assert "secret" not in text


def test_check_mailbox_reports_unavailable_folder(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Папки нет — сообщение то же, что у проверки почты в разделе."""

    class NoFolder(FakeImap):
        def select(
            self, folder: str | bytes, readonly: bool = False
        ) -> tuple[str, list[bytes]]:
            super().select(folder, readonly)
            return "NO", [b"[NONEXISTENT] Folder not exists"]

    monkeypatch.setattr(mail_receiver.imaplib, "IMAP4_SSL", NoFolder)
    with pytest.raises(mail_receiver.MailError) as error:
        mail_receiver.check_mailbox(mailbox_for_check("Росреестр"))
    assert "папка «Росреестр» недоступна" in str(error.value)


def test_check_mailbox_reports_unreachable_server(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Сервер не отвечает — причина без пароля и понятная нотариусу."""
    attempted: list[tuple[object, ...]] = []

    def refuse(*args: object, **kwargs: object) -> None:
        attempted.append(args)
        raise ConnectionRefusedError("connection refused")

    monkeypatch.setattr(mail_receiver.imaplib, "IMAP4_SSL", refuse)
    with pytest.raises(mail_receiver.MailError) as error:
        mail_receiver.check_mailbox(mailbox_for_check())
    text = str(error.value)
    assert "не отвечает" in text
    assert "secret" not in text
    assert attempted


async def test_sync_imports_and_skips_duplicates(
    storage: Path,
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Проверка почты импортирует вложение, повторная — пропускает."""
    data = zip_bytes({"report.xml": SPRAVKA_XML.encode("utf-8")})
    item = attachment(
        "Справка о правах отд. л._2026-01-15_Иванов Иван Иванович.zip",
        data,
        message_id="sync-1",
    )
    monkeypatch.setattr(
        mail_receiver,
        "fetch_attachments",
        lambda mailbox=None, recent_links=(), recent_files=(), known_hashes=(): (
            MailFetchResult(attachments=(item,), scanned=1)
        ),
    )
    first = (await client.post(f"{API}/sync")).json()
    assert first["configured"] is True
    assert first["scanned"] == 1
    assert first["added"] == 1
    assert first["skipped"] == 0
    assert first["linked"] == 0

    second = (await client.post(f"{API}/sync")).json()
    assert second["added"] == 0
    assert second["skipped"] == 1


async def test_sync_reports_busy_while_another_pass_runs(
    db_engine: AsyncEngine,
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Второй одновременный проход получает busy=true и не читает почту.

    Advisory-lock PostgreSQL занимает проход, который уже проверяет почту
    (другой экземпляр портала на этой базе или соседняя вкладка): JSON-API
    отвечает ``busy=true``, а страница раздела — баннером «Проверка почты
    уже идёт». После освобождения блокировки проход идёт как обычно.
    """
    calls: list[object] = []

    def fake_fetch(
        mailbox: object = None,
        recent_links: object = (),
        recent_files: object = (),
        known_hashes: object = (),
    ) -> MailFetchResult:
        calls.append(mailbox)
        return MailFetchResult(configured=True)

    monkeypatch.setattr(mail_receiver, "fetch_attachments", fake_fetch)
    async with db_engine.connect() as conn:
        await conn.execute(
            text("SELECT pg_advisory_lock(:key)"),
            {"key": rosreestr_response_service.MAIL_SYNC_LOCK_KEY},
        )
        busy = (await client.post(f"{API}/sync")).json()
        page = await client.post("/rosreestr/sync")
    assert busy["busy"] is True
    assert busy["added"] == 0
    assert page.status_code == 303
    location = page.headers["location"]
    assert "synced=1" not in location
    assert "повторите" in unquote(location)
    assert calls == []

    ok = (await client.post(f"{API}/sync")).json()
    assert ok["busy"] is False
    assert calls


async def test_import_broken_file_keeps_error(
    storage: Path, session_maker: async_sessionmaker
) -> None:
    """Битый XML сохраняется с причиной: архив остаётся в разделе."""
    async with session_maker() as db:
        response, created = await rosreestr_response_service.import_attachment(
            db, attachment("bad.zip", b"not-a-zip", message_id="bad-1")
        )
        assert created is True
        assert response.doc_type is None
        assert response.error
        assert response.stored_path
        assert Path(response.stored_path).is_file()


async def test_import_pdf_only_archive_names_by_print_form(
    storage: Path, session_maker: async_sessionmaker
) -> None:
    """Архив без XML: имя — по печатной форме, «Получено» — дата создания PDF."""
    data = zip_bytes(
        {"Справка о выплате пая.pdf": b"%PDF-1.7"}, date_time=PDF_ZIP_DATE
    )
    async with session_maker() as db:
        response, created = await rosreestr_response_service.import_attachment(
            db,
            attachment(
                "Уведомление о завершении обработки запроса.zip",
                data,
                message_id="pdf-only-1",
            ),
        )
        assert created is True
        assert response.doc_type is None
        # Причина отказа от разбора остаётся в карточке (в списке её не видно)
        assert response.error
        assert response.display_name == (
            "Уведомление о получении ответа: Справка о выплате пая"
        )
        assert response.received_at == datetime(2026, 12, 11, tzinfo=timezone.utc)


async def test_unlink_keeps_other_properties(
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
) -> None:
    """Отвязка удаляет только строки ответа; ручной объект и архив остаются."""
    case = await create_case(client)
    async with session_maker() as db:
        response, _ = await import_xml(db, SPRAVKA_XML)
        await repository.add_property(
            db,
            {
                "case_id": case["id"],
                "cadastral_number": "manual:1",
                "object_type": "Помещение",
                "source": "manual",
            },
        )
        await db.commit()
        response_id = response.id
    await client.post(f"{API}/{response_id}/unlink")
    async with session_maker() as db:
        properties = await repository.list_properties(db, case["id"])
        assert [item.cadastral_number for item in properties] == ["manual:1"]


# ------------------------------------------------------------ HTML ---


async def test_html_list_detail_and_case_tab(
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
) -> None:
    """Список, карточка ответа и вкладка «Росреестр» карточки дела."""
    case = await create_case(client)
    async with session_maker() as db:
        response, _ = await import_xml(db, SPRAVKA_XML)
        response_id = response.id

    page = await client.get("/rosreestr/")
    assert page.status_code == 200
    assert "Ответы из Росреестра" in page.text
    # В списке ФИО справки полностью, без сокращения до инициалов
    assert "Справка о правах отдельного лица Иванов Иван Иванович" in page.text
    assert "Иванов И.И." not in page.text
    # Пункт меню ведёт в раздел (base.html)
    assert 'action="/rosreestr/"' in page.text
    assert "Связано" not in page.text or "12/2026" in page.text
    # Фильтр «Тип документа»: стандартные подписи в заданном порядке,
    # в value — видимые пункты фильтра
    filter_html = page.text.split('id="filter-doc-type"', 1)[1].split("</select>")[0]
    titles = [
        "Выписка из ЕГРН об объекте",
        "Выписка из ЕГРН о правах",
        "Справка о правах отдельного лица",
        "Справка о стоимости",
        "Справка о содержании документов",
    ]
    positions = [filter_html.index(title) for title in titles]
    assert positions == sorted(positions)
    assert 'value="Кадастр"' in filter_html
    assert 'value="Выписка рег. прав."' in filter_html
    assert "\u0043правка" not in filter_html
    # «Выписка после регистрации» — один пункт фильтра для обоих форматов,
    # внутреннего ключа с «:» в списке нет
    assert filter_html.count('value="Выписка после регистрации"') == 1
    assert 'value="Выписка после регистрации:"' not in filter_html

    detail = await client.get(f"/rosreestr/{response_id}")
    assert detail.status_code == 200
    # «Назад» возвращает по истории браузера (data-back, app.js), href остаётся
    # запасным адресом для браузера без скрипта и открытия в новой вкладке
    assert '<a class="btn btn--ghost" href="/rosreestr/" data-back>Назад</a>' in detail.text
    # Блок «Объекты недвижимости» из карточки ответа убран: объекты остаются
    # в карточке дела, а в ответе видны только реквизиты документа
    assert "Объекты недвижимости" not in detail.text
    assert "02:59:000000:1" in detail.text
    assert "Отвязать" in detail.text
    # Поле «Тип документа» из карточки убрано: тип остаётся в БД и в списке,
    # в карточке его нет — ни стандартным названием, ни внутренним ключом
    assert "Тип документа" not in detail.text
    assert 'value="Справка о правах отдельного лица"' not in detail.text
    # Заголовок карточки — заголовок типа и ФИО полностью
    assert (
        '<h1 class="panel__title">'
        "Справка о правах отдельного лица Иванов Иван Иванович</h1>"
    ) in detail.text
    assert "Иванов И.И." not in detail.text

    case_tab = await client.get(f"/cases/{case['id']}?tab=rosreestr")
    assert case_tab.status_code == 200
    assert "Справка о правах отдельного лица Иванов Иван Иванович" in case_tab.text
    # Первый столбец таблицы ответов — без подписи: в нём кнопки просмотра
    # и скачивания, как в списке («Просмотр» для чтения с экрана); дальше
    # «Дата», «Документ», «Объект»; столбцов «Получено» и «Тип» нет
    answers = case_tab.text.split(
        '<div class="case-card__title">Ответы из Росреестра</div>', 1
    )[1]
    head = answers.split("<thead>", 1)[1].split("</thead>", 1)[0]
    ths = [
        text.strip()
        for _, text in re.findall(r"<th([^>]*)>(.*?)</th>", head, re.S)
    ]
    assert ths == ["", "Дата", "Документ", "Объект"]
    assert 'aria-label="Просмотр"' in head
    # Внутреннего ключа «Справка о правах отд. л.» на экране нет
    assert "Справка о правах отд. л." not in case_tab.text
    assert "Объекты недвижимости" in case_tab.text
    assert 'aria-current="page"' in case_tab.text


async def test_filter_after_registration_returns_both_formats(
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
) -> None:
    """Фильтр «Выписка после регистрации» ищет оба формата в HTML и API.

    Старый и новый форматы остаются разными внутренними типами (их правила
    разбора и переименования архива не меняются), но в фильтре это один
    пункт: он возвращает документы обоих типов и не задевает другие.
    """
    old_name = (
        "Выписка после регистрации_2026-01-15_Квартира_"
        "Респ.Башкортостан, г.о. город Салават, г. Салават, "
        "ул. Уфимская, д. 84, кв. 40.zip"
    )
    new_name = (
        "Выписка после регистрации-2026-01-15_Помещение_"
        "Респ.Башкортостан, г.о. город Салават, г. Салават, "
        "ул. Хирургическая, д. 4, кв. 74.zip"
    )
    async with session_maker() as db:
        old_response, created = await rosreestr_response_service.import_attachment(
            db,
            attachment(
                old_name,
                zip_bytes(
                    after_reg_files(
                        with_recipient(AFTER_REG_OLD_XML, "Фомина Нина Федоровна")
                    )
                ),
                "merged-old",
            ),
        )
        assert created is True
        assert old_response.doc_type == DOC_TYPE_RIGHTS_AFTER_REG
        new_response, created = await rosreestr_response_service.import_attachment(
            db,
            attachment(
                new_name,
                zip_bytes(
                    after_reg_new_files(
                        with_recipient(AFTER_REG_NEW_XML, APPLICANT_RECIPIENT)
                    )
                ),
                "merged-new",
            ),
        )
        assert created is True
        assert new_response.doc_type == DOC_TYPE_RIGHTS_AFTER_REG_NEW
        # Внутренние ключи разные, а имя на экране — без «:» у обоих
        assert old_response.display_name.startswith("Выписка после регистрации ")
        assert new_response.display_name.startswith("Выписка после регистрации ")
        assert ":" not in (new_response.display_name or "")
        # Посторонний документ не попадает под фильтр выписки после регистрации
        other, _ = await import_xml(db, SPRAVKA_XML, message_id="merged-other")
        assert other.doc_type == DOC_TYPE_PERSON_RIGHTS

    page = await client.get(
        "/rosreestr/", params={"doc_type": DOC_TYPE_RIGHTS_AFTER_REG}
    )
    assert page.status_code == 200
    filter_html = page.text.split('id="filter-doc-type"', 1)[1].split("</select>")[0]
    assert 'value="Выписка после регистрации" selected' in filter_html
    assert "ул. Уфимская, д. 84, кв. 40" in page.text
    assert "ул. Хирургическая, д. 4, кв. 74" in page.text
    assert (
        "Справка о правах отдельного лица Иванов Иван Иванович"
        not in page.text
    )

    # Старая ссылка с «:» — тот же объединённый пункт фильтра
    legacy = await client.get(
        "/rosreestr/", params={"doc_type": DOC_TYPE_RIGHTS_AFTER_REG_NEW}
    )
    assert legacy.status_code == 200
    legacy_filter = (
        legacy.text.split('id="filter-doc-type"', 1)[1].split("</select>")[0]
    )
    assert 'value="Выписка после регистрации" selected' in legacy_filter
    assert 'value="Выписка после регистрации:"' not in legacy.text
    assert "ул. Уфимская, д. 84, кв. 40" in legacy.text
    assert "ул. Хирургическая, д. 4, кв. 74" in legacy.text
    assert (
        "Справка о правах отдельного лица Иванов Иван Иванович"
        not in legacy.text
    )

    # JSON-API: оба внутренних ключа дают объединённый фильтр, а в строках
    # ответа doc_type остаётся внутренним ключом
    for value in (DOC_TYPE_RIGHTS_AFTER_REG, DOC_TYPE_RIGHTS_AFTER_REG_NEW):
        answer = await client.get(API, params={"doc_type": value})
        assert answer.status_code == 200
        body = answer.json()
        assert body["total"] == 2
        assert {item["doc_type"] for item in body["items"]} == {
            DOC_TYPE_RIGHTS_AFTER_REG,
            DOC_TYPE_RIGHTS_AFTER_REG_NEW,
        }
        assert all(
            ":" not in (item["display_name"] or "") for item in body["items"]
        )
    # Другие типы и неизвестный ключ фильтр не подменяют
    cadastral = await client.get(API, params={"doc_type": DOC_TYPE_CADASTRAL})
    assert cadastral.json()["total"] == 0


async def test_links_to_case_open_rosreestr_tab(
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
) -> None:
    """Переходы из раздела «Ответы из Росреестра» открывают вкладку «Росреестр».

    Столбец «Дело» в списке и кнопка «Открыть дело» в карточке ответа ведут
    на /cases/{id}?tab=rosreestr, поэтому в карточке дела активна вкладка
    «Росреестр», а не «Подробно».
    """
    case = await create_case(
        client,
        case_number="77/2026",
        deceased_last_name="Сидоров",
        deceased_first_name="Сидор",
        deceased_middle_name="Сидорович",
        deceased_birth_date="1990-01-01",
    )
    async with session_maker() as db:
        response, _ = await import_xml(db, VYPISKA_XML)
        response_id = response.id
        assert response.case_id is None

    reply = await client.post(
        f"/rosreestr/{response_id}/link", data={"case_number": "77/2026"}
    )
    assert reply.status_code == 303

    case_link = f'href="/cases/{case["id"]}?tab=rosreestr"'

    # Список ответов: номер дела в столбце «Дело» ведёт на вкладку «Росреестр»
    page = await client.get("/rosreestr/")
    assert page.status_code == 200
    assert f'<a class="table__link" {case_link}>77/2026</a>' in page.text
    assert f'href="/cases/{case["id"]}"' not in page.text

    # Карточка ответа: кнопка «Открыть дело» ведёт туда же
    detail = await client.get(f"/rosreestr/{response_id}")
    assert detail.status_code == 200
    assert (
        f'<a class="btn btn--primary" {case_link}>Открыть дело</a>'
        in detail.text
    )
    assert f'href="/cases/{case["id"]}"' not in detail.text

    # Сама ссылка открывает карточку дела с активной вкладкой «Росреестр»
    case_page = await client.get(f"/cases/{case['id']}?tab=rosreestr")
    assert case_page.status_code == 200
    assert "Ответы из Росреестра" in case_page.text


async def test_case_rosreestr_tab_columns(
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
) -> None:
    """Вкладка «Росреестр» карточки дела: кнопки, «Дата», «Документ», «Объект».

    Первый столбец — без подписи, как в списке ответов: кнопки просмотра
    и скачивания («Просмотр» для чтения с экрана). В столбце «Объект» —
    только кадастровый номер, без адреса под ним и без типа объекта;
    столбцов «Получено» и «Тип» в таблице ответов нет. Дата берётся по тем
    же правилам, что дата получения ответа в столбце «Дата и документ»
    списка ответов (/rosreestr/): момент получения ответа в формате
    ДД.ММ.ГГГГ. Блок «Объекты недвижимости»
    не менялся: кадастровый номер, тип, адрес, доля и кнопка удаления.
    """
    case = await create_case(client)
    async with session_maker() as db:
        response, _ = await import_xml(db, SPRAVKA_XML)
        response_id = response.id

    tab = await client.get(f"/cases/{case['id']}?tab=rosreestr")
    assert tab.status_code == 200

    title = '<div class="case-card__title">'
    answers = tab.text.split(
        title + "Ответы из Росреестра</div>", 1
    )[1].split(title + "Объекты недвижимости</div>", 1)[0]
    head = answers.split("<thead>", 1)[1].split("</thead>", 1)[0]
    ths = [
        text.strip()
        for _, text in re.findall(r"<th([^>]*)>(.*?)</th>", head, re.S)
    ]
    assert ths == ["", "Дата", "Документ", "Объект"]
    assert 'aria-label="Просмотр"' in head
    assert "Получено" not in head
    assert "Тип" not in head

    body = answers.split("</thead>", 1)[1]
    rows = re.findall(r"<tr>(.*?)</tr>", body, re.S)
    cells = [re.findall(r"<td[^>]*>(.*?)</td>", row, re.S) for row in rows]
    cells = [row for row in cells if row]
    assert [len(row) for row in cells] == [4]
    actions_cell, date_cell, doc_cell, object_cell = cells[0]
    # В первой ячейке — кнопки, как в списке: у архива без PDF только
    # скачивание, глаза нет (он вёл бы в 404)
    assert 'title="Скачать архив"' in actions_cell
    assert f'href="/rosreestr/{response_id}/download"' in actions_cell
    assert "/files/archive-pdf" not in actions_cell
    assert re.fullmatch(r"\d\d\.\d\d\.\d{4}", date_cell.strip())
    assert "/rosreestr/" in doc_cell
    # Кадастровый номер есть, адреса и вида объекта в столбце «Объект» нет
    assert "02:59:000000:1" in object_cell
    assert "Салават" not in object_cell
    assert "ул. Ленина" not in object_cell
    assert "Помещение" not in object_cell

    # Дата в карточке дела — та же, что дата получения ответа в столбце
    # «Дата и документ» списка ответов (перед разделителем « | »; в «Получено»
    # стоит момент создания записи, он может отличаться)
    listing = await client.get("/rosreestr/")
    assert listing.status_code == 200
    list_date = re.search(
        r'<span class="mono">(\d\d\.\d\d\.\d{4})</span> \|', listing.text
    ).group(1)
    assert date_cell.strip() == list_date

    # Блок «Объекты недвижимости» остался прежним
    props = tab.text.split(title + "Объекты недвижимости</div>", 1)[1]
    props_head = props.split("<thead>", 1)[1].split("</thead>", 1)[0]
    props_ths = [
        text.strip()
        for _, text in re.findall(r"<th([^>]*)>(.*?)</th>", props_head, re.S)
    ]
    assert props_ths == [
        "Кадастровый номер",
        "Тип",
        "Адрес",
        "Доля",
        "Удалить",
    ]
    assert "Помещение" in props
    assert "ул. Ленина" in props


async def test_case_rosreestr_tab_preview_buttons(
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
) -> None:
    """Вкладка «Росреестр» карточки дела: кнопки, как в списке ответов.

    Глаз открывает общий маршрут /files/archive-pdf в новой вкладке и отдаёт
    PDF из ZIP, за ним — кнопка «Скачать архив» (/rosreestr/{id}/download).
    У архива без PDF остаётся только скачивание, у ответа без сохранённого
    архива — тире.
    """
    case = await create_case(client)
    pdf = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"
    data = zip_bytes(
        {
            "report.xml": SPRAVKA_XML.encode("utf-8"),
            "Документ 02-59-0000000-1 ЭП.pdf": pdf,
        }
    )
    async with session_maker() as db:
        with_pdf, _ = await rosreestr_response_service.import_attachment(
            db,
            attachment(
                "Справка о правах отд. л._2026-01-15_Иванов Иван Иванович.zip",
                data,
            ),
        )
        xml_only, _ = await import_xml(db, SPRAVKA_XML, message_id="test-message-2")
        lost, _ = await import_xml(db, SPRAVKA_XML, message_id="test-message-3")
        with_pdf_id, without_pdf_id, lost_id = with_pdf.id, xml_only.id, lost.id
        lost.stored_path = None
        await db.commit()

    tab = await client.get(f"/cases/{case['id']}?tab=rosreestr")
    assert tab.status_code == 200
    title = '<div class="case-card__title">'
    answers = tab.text.split(
        title + "Ответы из Росреестра</div>", 1
    )[1].split(title + "Объекты недвижимости</div>", 1)[0]
    body = answers.split("</thead>", 1)[1]
    rows = re.findall(r"<tr>(.*?)</tr>", body, re.S)
    cells = [re.findall(r"<td[^>]*>(.*?)</td>", row, re.S) for row in rows]
    cells = [row for row in cells if row]
    assert [len(row) for row in cells] == [4, 4, 4]
    # Строку узнаём по ссылке документа: в ней id ответа
    by_id = {}
    for row in cells:
        found = re.search(r'href="/rosreestr/(\d+)"', row[2])
        by_id[int(found.group(1))] = row

    actions = by_id[with_pdf_id][0]
    assert 'title="Просмотр документа (PDF файл из ответа)"' in actions
    assert 'target="_blank" rel="noopener"' in actions
    assert 'aria-label="Просмотр документа: ' in actions
    assert f'href="/rosreestr/{with_pdf_id}/download"' in actions
    assert 'title="Скачать архив"' in actions
    assert 'aria-label="Скачать архив: ' in actions
    assert actions.count('class="btn btn--ghost btn--icon"') == 2
    # Сначала глаз, затем скачивание архива
    assert (
        actions.index("/files/archive-pdf?token=")
        < actions.index(f"/rosreestr/{with_pdf_id}/download")
    )
    token = actions.split("/files/archive-pdf?token=", 1)[1].split('"', 1)[0]
    opened = await client.get(f"/files/archive-pdf?token={token}")
    assert opened.status_code == 200
    assert opened.headers["content-type"] == "application/pdf"
    assert opened.content == pdf

    # Архив без PDF: глаза нет, скачивание остаётся
    no_preview = by_id[without_pdf_id][0]
    assert "/files/archive-pdf" not in no_preview
    assert f'href="/rosreestr/{without_pdf_id}/download"' in no_preview

    # Ответ без сохранённого архива: ни одной кнопки, тире
    assert by_id[lost_id][0].strip() == "—"

    # Один PDF в архиве — окна выбора файла нет: глаз открывает файл сразу
    assert "data-pdf-list=" not in tab.text


async def test_html_detail_pdf_preview_button(
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
) -> None:
    """В первой строке блока «Документ»: кнопки просмотра PDF и скачивания архива.

    Глаз открывает общий маршрут /files/archive-pdf в новой вкладке и отдаёт
    PDF из ZIP; стрелка скачивания — та же кнопка «Скачать архив», что в
    списке ответов и в шапке карточки (маршрут /rosreestr/{id}/download).
    У архива без PDF остаётся только скачивание (глаз вёл бы в 404), у ответа
    без сохранённого архива нет ни одной кнопки.
    """

    def doc_row_of(text: str) -> str:
        """Первая строка блока «Документ»: от .case-row с «Датой» до «Адреса объекта».

        Следующей строки .case-row у ответа без привязанного дела нет (блок
        «Наследственное дело» пуст), поэтому границу строки задаёт идущее
        следом поле «Адрес объекта».
        """
        date_at = text.index("<span>&nbsp;&nbsp;Дата</span>")
        row_at = text.rindex('class="case-row"', 0, date_at)
        return text[row_at:text.index("Адрес объекта", date_at)]

    pdf = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"
    data = zip_bytes(
        {
            "report.xml": SPRAVKA_XML.encode("utf-8"),
            "Документ 02-59-0000000-1 ЭП.pdf": pdf,
        }
    )
    async with session_maker() as db:
        with_pdf, _ = await rosreestr_response_service.import_attachment(
            db,
            attachment(
                "Справка о правах отд. л._2026-01-15_Иванов Иван Иванович.zip", data
            ),
        )
        xml_only, _ = await import_xml(db, SPRAVKA_XML, message_id="test-message-2")
        lost, _ = await import_xml(db, SPRAVKA_XML, message_id="test-message-3")
        with_pdf_id, without_pdf_id, lost_id = with_pdf.id, xml_only.id, lost.id
        lost.stored_path = None
        await db.commit()
        # В поле «Дата» — только дата, без времени (как столбец «Дата» списка)
        date_shown = with_pdf.received_at.strftime("%d.%m.%Y")

    page = await client.get(f"/rosreestr/{with_pdf_id}")
    assert page.status_code == 200
    # Поле «Тип документа» из карточки убрано: тип остаётся в БД и в списке
    assert "Тип документа" not in page.text
    assert 'title="Просмотр документа (PDF файл из ответа)"' in page.text
    assert 'target="_blank"' in page.text
    # Один PDF в архиве — окна выбора файла нет: глаз открывает файл сразу
    assert "data-pdf-list=" not in page.text
    assert 'id="pdf-list-detail"' not in page.text
    # Кнопки — в колонке подписи «Дата», перед надписью: сначала глаз, затем
    # скачивание; в той же строке за «Датой» идут «Кадастровый номер» и
    # «Тип объекта». Поле «Дата» уже на 25% — case-field--date (118px вместо
    # 152px у case-field--doc), «Кадастровый номер» — case-field--doc,
    # «Тип объекта» — тот же --grow; отдельными элементами строки кнопки
    # не стоят и поля не сдвигают
    doc_row = doc_row_of(page.text)
    assert 'class="case-field__label case-field__label--action"' in doc_row
    assert 'class="case-field case-field--date"' in doc_row
    assert 'class="case-field case-field--doc"' in doc_row
    assert 'class="case-field case-field--grow"' in doc_row
    assert "case-card__actions" not in doc_row
    assert f'class="mono" value="{date_shown}"' in doc_row
    assert (
        doc_row.index('class="case-field case-field--date"')
        < doc_row.index('title="Просмотр документа (PDF файл из ответа)"')
        < doc_row.index(f'href="/rosreestr/{with_pdf_id}/download"')
        < doc_row.index("<span>&nbsp;&nbsp;Дата</span>")
        < doc_row.index("Кадастровый номер")
        < doc_row.index("Тип объекта")
    )
    assert doc_row.count('class="btn btn--ghost btn--icon"') == 2
    assert 'title="Скачать архив"' in doc_row
    assert 'aria-label="Скачать архив: ' in doc_row
    token = page.text.split("/files/archive-pdf?token=", 1)[1].split('"', 1)[0]

    opened = await client.get(f"/files/archive-pdf?token={token}")
    assert opened.status_code == 200
    assert opened.headers["content-type"] == "application/pdf"
    assert opened.content == pdf

    # Архив без PDF: глаз не показывается, скачивание остаётся
    empty = await client.get(f"/rosreestr/{without_pdf_id}")
    assert empty.status_code == 200
    assert "Просмотр документа (PDF файл из ответа)" not in empty.text
    empty_doc_row = doc_row_of(empty.text)
    assert f'href="/rosreestr/{without_pdf_id}/download"' in empty_doc_row
    assert 'title="Скачать архив"' in empty_doc_row
    assert "<span>&nbsp;&nbsp;Дата</span>" in empty_doc_row

    # Без сохранённого архива кнопок в подписи «Дата» нет
    lost_page = await client.get(f"/rosreestr/{lost_id}")
    assert lost_page.status_code == 200
    lost_doc_row = doc_row_of(lost_page.text)
    assert "/download" not in lost_doc_row
    assert "btn--icon" not in lost_doc_row
    assert "<span>&nbsp;&nbsp;Дата</span>" in lost_doc_row


def test_zip_members_lists_files_without_directories(tmp_path: Path) -> None:
    """Список файлов архива: только элементы, каталоги пропущены.

    Битый файл и отсутствие пути — пустой список: карточка покажет подсказку
    вместо списка, а не упадёт с ошибкой.
    """
    archive = tmp_path / "archive.zip"
    archive.write_bytes(
        zip_bytes(
            {
                "report.xml": b"<xml/>",
                "folder/": b"",
                "folder/readme.txt": b"text",
            }
        )
    )
    assert rosreestr_files.zip_members(archive) == [
        "report.xml",
        "folder/readme.txt",
    ]
    assert rosreestr_files.zip_members(None) == []
    broken = tmp_path / "broken.zip"
    broken.write_bytes(b"not a zip")
    assert rosreestr_files.zip_members(broken) == []


def test_resolve_path_finds_archive_by_name_in_storage(
    storage: Path, tmp_path: Path
) -> None:
    """Путь из базы — из другой папки, а файл лежит в STORAGE_DIR: найден.

    Так бывает, когда база велась в папке репозитория (в ``stored_path`` —
    абсолютный путь той машины) или её перенесли. Имя архива на диске —
    случайный UUID, поэтому совпадение имени и есть тот же файл. Поиск идёт
    только внутри STORAGE_DIR: файл с чужим именем не отдаётся.
    """
    archive = rosreestr_files.save_archive(b"PK\x03\x04data", "report.zip")
    foreign = str(tmp_path / "repo" / "config" / "rosreestr" / archive.name)
    assert not Path(foreign).exists()
    assert rosreestr_files.resolve_path(foreign) == archive.resolve()

    # Файла с таким именем в хранилище нет — None: за пределы каталога не идём
    other = str(tmp_path / "repo" / "config" / "rosreestr" / "deadbeef.zip")
    assert rosreestr_files.resolve_path(other) is None
    # Каталог вместо файла и «..» запасной поиск не подхватывает
    assert rosreestr_files.resolve_path(str(tmp_path)) is None
    assert rosreestr_files.resolve_path("..") is None


def test_remove_file_by_name_touches_only_storage_copy(
    storage: Path, tmp_path: Path
) -> None:
    """Удаление по «чужому» пути стирает файл из STORAGE_DIR, а не рядом с ним."""
    archive = rosreestr_files.save_archive(b"PK\x03\x04data", "report.zip")
    foreign_dir = tmp_path / "repo" / "config" / "rosreestr"
    foreign_dir.mkdir(parents=True)
    outside = foreign_dir / archive.name
    outside.write_bytes(b"PK\x03\x04outside")

    assert rosreestr_files.remove_file(str(outside)) is True
    assert not archive.exists()
    assert outside.read_bytes() == b"PK\x03\x04outside"


async def test_html_preview_button_when_stored_path_from_another_folder(
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
    tmp_path: Path,
) -> None:
    """Глаз есть и у ответа, чей ``stored_path`` указывает на другую папку.

    В ``stored_path`` — абсолютный путь машины, где велась база (папка
    репозитория), архив лежит в STORAGE_DIR портала. Файл находится по имени:
    список и карточка показывают «Просмотр документа», а /files/archive-pdf
    отдаёт PDF из архива.
    """
    pdf = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"
    data = zip_bytes(
        {
            "report.xml": SPRAVKA_XML.encode("utf-8"),
            "Документ 02-59-0000000-1 ЭП.pdf": pdf,
        }
    )
    async with session_maker() as db:
        response, _ = await rosreestr_response_service.import_attachment(
            db,
            attachment(
                "Справка о правах отд. л._2026-01-15_Иванов Иван Иванович.zip", data
            ),
        )
        response_id = response.id
        name = Path(response.stored_path or "").name
        foreign = tmp_path / "repo" / "config" / "rosreestr" / name
        response.stored_path = str(foreign)
        await db.commit()

    assert not foreign.exists()
    page = await client.get("/rosreestr/")
    assert page.status_code == 200
    rows = re.findall(r"<tr>(.*?)</tr>", page.text, re.S)
    row = next(
        item for item in rows if f"/rosreestr/{response_id}/download" in item
    )
    assert "/files/archive-pdf?token=" in row
    token = row.split("/files/archive-pdf?token=", 1)[1].split('"', 1)[0]
    opened = await client.get(f"/files/archive-pdf?token={token}")
    assert opened.status_code == 200
    assert opened.headers["content-type"] == "application/pdf"
    assert opened.content == pdf

    detail = await client.get(f"/rosreestr/{response_id}")
    assert detail.status_code == 200
    assert "/files/archive-pdf?token=" in detail.text


async def test_html_detail_archive_files_list(
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
) -> None:
    """Блока «Файлы архива» в карточке нет: список файлов архива не выводится.

    Проверяются все три случая — ZIP, «голый» XML и ответ без сохранённого
    файла. Данные ответа, сохранённый архив и кнопки скачивания не менялись:
    скрыт только вывод списка в карточке.
    """
    pdf = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"
    members = [
        "report-1234-Vedomstvo-2026-01-15-398296-02-01[0].xml",
        "report-1234-Vedomstvo-2026-01-15-398296-02-01[0].xml.sig",
        "report-1234-Vedomstvo-2026-01-15-398296-02-01[0] ЭП.pdf",
        "report-1234-Vedomstvo-2026-01-15-398296-02-01[0] ЭП.pdf.sig",
    ]
    data = zip_bytes(
        {
            members[0]: SPRAVKA_XML.encode("utf-8"),
            members[1]: b"sig-xml",
            members[2]: pdf,
            members[3]: b"sig-pdf",
        }
    )
    raw_name = "report-5678-Vedomstvo-2026-01-16-398296-02-01[0].xml"
    async with session_maker() as db:
        zipped, _ = await rosreestr_response_service.import_attachment(
            db,
            attachment(
                "Справка о правах отд. л._2026-01-15_Иванов Иван Иванович.zip", data
            ),
        )
        # «Голый» XML: архив — сам файл, список из одного имени
        raw, _ = await rosreestr_response_service.import_attachment(
            db,
            attachment(
                raw_name,
                land_extract("extract_about_property_land").encode("utf-8"),
                "test-message-raw",
            ),
        )
        lost, _ = await import_xml(db, SPRAVKA_XML, message_id="test-message-lost")
        zipped_id, raw_id, lost_id = zipped.id, raw.id, lost.id
        lost.stored_path = None
        await db.commit()

    title = '<div class="case-card__title">Файлы архива</div>'
    page = await client.get(f"/rosreestr/{zipped_id}")
    assert page.status_code == 200
    assert title not in page.text

    raw_page = await client.get(f"/rosreestr/{raw_id}")
    assert raw_page.status_code == 200
    assert title not in raw_page.text

    lost_page = await client.get(f"/rosreestr/{lost_id}")
    assert lost_page.status_code == 200
    assert title not in lost_page.text


async def test_html_list_pdf_preview_column(
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
) -> None:
    """В списке первый столбец — кнопки просмотра и скачивания, без заголовка.

    Столбец стоит перед «Дата» и подписи не выводит (пустая ячейка th
    с aria-label); кнопка-глаз открывает тот же общий маршрут
    /files/archive-pdf в новой вкладке и отдаёт PDF из ZIP. У ответа без PDF
    остаётся только кнопка скачивания архива — её проверяет отдельный тест.
    """
    pdf = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"
    data = zip_bytes(
        {
            "report.xml": SPRAVKA_XML.encode("utf-8"),
            "Документ 02-59-0000000-1 ЭП.pdf": pdf,
        }
    )
    async with session_maker() as db:
        with_pdf, _ = await rosreestr_response_service.import_attachment(
            db,
            attachment(
                "Справка о правах отд. л._2026-01-15_Иванов Иван Иванович.zip", data
            ),
        )
        xml_only, _ = await import_xml(db, SPRAVKA_XML, message_id="test-message-2")
        with_pdf_id = with_pdf.id
        xml_only_id = xml_only.id

    page = await client.get("/rosreestr/")
    assert page.status_code == 200
    head = page.text.split("<thead>", 1)[1].split("</thead>", 1)[0]
    ths = re.findall(r"<th([^>]*)>(.*?)</th>", head, re.S)
    # Видимого текста у первого столбца нет — только aria-label для чтения
    # с экрана; «Просмотр» заголовком не выводится
    assert ths[0][0].strip() == 'aria-label="Просмотр"'
    assert ths[0][1].strip() == ""
    # У «Получено» заголовок — ссылка сортировки с иконкой (как в реестре
    # дел), поэтому видимый текст th берём без разметки
    assert [re.sub(r"<[^>]+>", "", text).strip() for _, text in ths] == [
        "",
        "Получено",
        "Дата и документ",
        "Объект",
        "Дело",
    ]
    assert 'class="table__sort"' in ths[1][1]
    assert 'class="table__sort"' in ths[2][1]

    # Строки таблицы: кнопка — в первом столбце, перед «Получено»
    rows = re.findall(r"<tr>(.*?)</tr>", page.text, re.S)
    cells = [re.findall(r"<td[^>]*>(.*?)</td>", row, re.S) for row in rows]
    cells = [row for row in cells if row]
    assert [len(row) for row in cells] == [5, 5]
    with_button = [row for row in cells if "/files/archive-pdf?token=" in row[0]]
    assert len(with_button) == 1
    # За кнопкой идут дата, документ и кадастровый номер
    assert re.search(r"\d\d\.\d\d\.\d{4}", with_button[0][1])
    assert "/rosreestr/" in with_button[0][2]
    assert "02:59:000000:1" in with_button[0][3]
    # У ответа с архивом без PDF остаётся только кнопка скачивания архива
    without_button = [row for row in cells if "/files/archive-pdf?token=" not in row[0]]
    assert len(without_button) == 1
    assert f'href="/rosreestr/{xml_only_id}/download"' in without_button[0][0]
    assert "—" not in without_button[0][0]
    # Кнопка скачивания есть и у строки с PDF — после кнопки-глаза
    assert f'href="/rosreestr/{with_pdf_id}/download"' in with_button[0][0]

    assert 'title="Просмотр документа (PDF файл из ответа)"' in page.text
    assert 'target="_blank"' in page.text
    # Один PDF в архиве — окна выбора файла нет: глаз открывает файл сразу
    assert "data-pdf-list=" not in page.text
    token = page.text.split("/files/archive-pdf?token=", 1)[1].split('"', 1)[0]

    opened = await client.get(f"/files/archive-pdf?token={token}")
    assert opened.status_code == 200
    assert opened.headers["content-type"] == "application/pdf"
    assert opened.content == pdf


async def test_pdf_list_popup_for_several_pdfs(
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
) -> None:
    """Архив с двумя PDF: глаз открывает окно со списком файлов у кнопки.

    Кнопка несёт data-pdf-list с id скрытого списка, в котором по ссылке
    на каждый PDF архива — документ раньше уведомления (тот же порядок,
    что у списка файлов). Ссылки ведут на общий маршрут и отдают именно
    свой PDF. Окно #pdf-list-dialog одно на страницу, строки в него
    переносит js/pdf-list.js. То же в списке ответов, в карточке ответа
    и на вкладке «Росреестр» карточки дела.
    """
    case = await create_case(client)
    doc = b"%PDF-1.4\ndocument\n%%EOF\n"
    notice = b"%PDF-1.4\nnotice\n%%EOF\n"
    labels = [
        "Документ 02-59-0000000-1 ЭП",
        "Уведомление о получении ответа 15.01.2026 ЭП",
    ]
    data = zip_bytes(
        {
            "report.xml": SPRAVKA_XML.encode("utf-8"),
            f"{labels[0]}.pdf": doc,
            f"{labels[1]}.pdf": notice,
        }
    )
    async with session_maker() as db:
        response, _ = await rosreestr_response_service.import_attachment(
            db,
            attachment(
                "Справка о правах отд. л._2026-01-15_Иванов Иван Иванович.zip", data
            ),
        )
        response_id = response.id

    def links_of(text: str, list_id: str) -> list[tuple[str, str]]:
        """Ссылки скрытого списка PDF: пары «адрес, подпись»."""
        hidden = text.split(f' id="{list_id}" hidden>', 1)[1].split("</ul>", 1)[0]
        return re.findall(
            r'<a class="table__link" href="([^"]+)" target="_blank" rel="noopener">'
            r"([^<]+)</a>",
            hidden,
        )

    # Список ответов: кнопка-глаз, скрытый список и окно на странице
    listing = await client.get("/rosreestr/")
    assert listing.status_code == 200
    list_id = f"pdf-list-{response_id}"
    assert f'data-pdf-list="{list_id}"' in listing.text
    assert 'id="pdf-list-dialog"' in listing.text
    assert 'data-pdf-list-items' in listing.text
    assert "js/pdf-list.js?v=1" in listing.text
    links = links_of(listing.text, list_id)
    assert [label for _, label in links] == labels
    assert f'href="{links[0][0]}"' in listing.text
    opened = []
    for url, _ in links:
        assert url.startswith("/files/archive-pdf?token=")
        page = await client.get(url)
        assert page.status_code == 200
        opened.append(page.content)
    assert opened == [doc, notice]

    # Карточка ответа: свой скрытый список, то же окно
    detail = await client.get(f"/rosreestr/{response_id}")
    assert detail.status_code == 200
    assert 'data-pdf-list="pdf-list-detail"' in detail.text
    assert 'id="pdf-list-dialog"' in detail.text
    assert "js/pdf-list.js?v=1" in detail.text
    detail_links = links_of(detail.text, "pdf-list-detail")
    assert [label for _, label in detail_links] == labels
    assert f'href="{detail_links[0][0]}"' in detail.text

    # Вкладка «Росреестр» карточки дела: строки ответа — тот же список
    tab = await client.get(f"/cases/{case['id']}?tab=rosreestr")
    assert tab.status_code == 200
    assert f'data-pdf-list="{list_id}"' in tab.text
    assert 'id="pdf-list-dialog"' in tab.text
    assert "js/pdf-list.js?v=1" in tab.text
    tab_links = links_of(tab.text, list_id)
    assert [label for _, label in tab_links] == labels

    # Токен подписан заново со свежей меткой времени, поэтому адреса строк
    # не совпадают буквально — сверяем, на какой файл и запись архива ведёт
    # каждая ссылка: вкладка дела показывает те же PDF, что и список ответов
    def targets(pairs: list[tuple[str, str]]) -> list[tuple[Path, str] | None]:
        return [
            file_preview.verify_target(url.split("token=", 1)[1])
            for url, _ in pairs
        ]

    assert targets(tab_links) == targets(links)
    assert all(targets(tab_links))


async def test_html_list_download_button(
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
) -> None:
    """В списке за кнопкой просмотра — кнопка «Скачать архив».

    Она ведёт на тот же маршрут /rosreestr/{id}/download, что кнопка
    «Скачать архив» в карточке ответа: браузер сохраняет файл под коротким
    именем. Кнопка есть у каждого ответа с сохранённым файлом (в том числе
    у XML без PDF), а у ответа без файла в первом столбце тире.
    """
    pdf = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"
    data = zip_bytes(
        {
            "report.xml": SPRAVKA_XML.encode("utf-8"),
            "Документ 02-59-0000000-1 ЭП.pdf": pdf,
        }
    )
    async with session_maker() as db:
        with_pdf, _ = await rosreestr_response_service.import_attachment(
            db,
            attachment(
                "Справка о правах отд. л._2026-01-15_Иванов Иван Иванович.zip", data
            ),
        )
        xml_only, _ = await import_xml(db, SPRAVKA_XML, message_id="download-2")
        lost, _ = await import_xml(db, SPRAVKA_XML, message_id="download-3")
        with_pdf_id, xml_only_id, lost_id = with_pdf.id, xml_only.id, lost.id
        lost.stored_path = None
        await db.commit()

    page = await client.get("/rosreestr/")
    assert page.status_code == 200
    rows = re.findall(r"<tr>(.*?)</tr>", page.text, re.S)
    cells = [re.findall(r"<td[^>]*>(.*?)</td>", row, re.S) for row in rows]
    cells = [row for row in cells if row]
    assert [len(row) for row in cells] == [5, 5, 5]

    def _first_cell(response_id: int) -> str:
        for row in cells:
            if f'href="/rosreestr/{response_id}"' in row[2]:
                return row[0]
        raise AssertionError(f"строка ответа {response_id} не найдена в списке")

    # Архив с PDF: глаз, затем скачивание с подсказкой «Скачать архив»
    cell = _first_cell(with_pdf_id)
    preview_at = cell.index("/files/archive-pdf?token=")
    download_at = cell.index(f'href="/rosreestr/{with_pdf_id}/download"')
    assert preview_at < download_at
    assert 'class="btn btn--ghost btn--icon"' in cell
    assert 'title="Скачать архив"' in cell
    assert 'aria-label="Скачать архив: ' in cell

    # XML без PDF: остаётся только скачивание, тире нет
    cell = _first_cell(xml_only_id)
    assert "/files/archive-pdf" not in cell
    assert f'href="/rosreestr/{xml_only_id}/download"' in cell
    assert "—" not in cell

    # Нет сохранённого файла — кнопок нет, в ячейке тире
    cell = _first_cell(lost_id)
    assert "/download" not in cell
    assert cell.strip() == "—"

    # Нажатие отдаёт тот же архив, что «Скачать архив» в карточке
    download = await client.get(f"/rosreestr/{with_pdf_id}/download")
    assert download.status_code == 200
    assert download.headers["content-type"] == "application/zip"
    assert "attachment" in download.headers["content-disposition"]
    assert download.content == data


async def test_html_list_received_and_doc_columns(
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
) -> None:
    """Список ответов: «Получено» — дата и время записи, «Дата и документ» —
    дата получения ответа, разделитель « | » и имя документа.

    «Получено» повторяет «Запись создана» карточки ответа (created_at)
    в часовом поясе компьютера: в БД момент с поясом (PostgreSQL отдаёт UTC),
    поэтому для показа он переводится в местное (astimezone). Дата в .mono,
    как кадастровый номер, под ней время в .panel__hint, как вид объекта.
    В «Дата и документ» дата — та, что раньше стояла в столбце «Дата»
    (received_at, дата файла в архиве), затем ссылка на карточку.
    """
    pdf = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"
    data = zip_bytes(
        {
            "report.xml": SPRAVKA_XML.encode("utf-8"),
            "Документ 02-59-0000000-1 ЭП.pdf": pdf,
        },
        date_time=(2025, 9, 11, 11, 7, 6),
    )
    async with session_maker() as db:
        response, _ = await rosreestr_response_service.import_attachment(
            db, attachment("result.zip", data)
        )
        response_id = response.id
        display = response.display_name or response.file_name
        received = response.received_at.strftime("%d.%m.%Y")
        local_created = response.created_at.astimezone()
        created_date = local_created.strftime("%d.%m.%Y")
        created_time = local_created.strftime("%H:%M")
        created_card = local_created.strftime("%d.%m.%Y %H:%M")

    page = await client.get("/rosreestr/")
    assert page.status_code == 200
    rows = re.findall(r"<tr>(.*?)</tr>", page.text, re.S)
    cells = [re.findall(r"<td[^>]*>(.*?)</td>", row, re.S) for row in rows]
    cells = [row for row in cells if row]
    row = next(
        row for row in cells if f'href="/rosreestr/{response_id}"' in row[2]
    )

    # «Получено»: дата в .mono, под ней время в .panel__hint — две строки
    assert f'<span class="mono">{created_date}</span>' in row[1]
    assert f'<div class="panel__hint">{created_time}</div>' in row[1]
    assert row[1].index('class="mono"') < row[1].index('class="panel__hint"')
    # «Дата и документ»: дата получения ответа, « | » и прежняя ссылка
    assert f'<span class="mono">{received}</span> |' in row[2]
    assert (
        f'<a class="table__link" href="/rosreestr/{response_id}">{display}</a>'
        in row[2]
    )
    # «Запись создана» карточки показывает то же местное время, что «Получено»
    card = await client.get(f"/rosreestr/{response_id}")
    assert card.status_code == 200
    assert f"Запись создана: {created_card}" in card.text


async def test_html_list_sort_by_received(
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
) -> None:
    """Список отсортирован по столбцу «Получено» (created_at), новые сверху.

    Порядок — по дате и времени создания записи (created_at), а не по дате
    получения (received_at) и не по id: три ответа получают время создания
    намеренно не по порядку номеров. Ссылка в заголовке «Получено» меняет
    направление (order=asc/desc) и сохраняет фильтры; активный столбец
    помечен is-sorted и aria-sort; мусорные sort/order дают умолчания;
    форма фильтров несёт sort/order скрытыми полями.
    """
    async with session_maker() as db:
        first, _ = await import_xml(db, SPRAVKA_XML, message_id="sort-1")
        second, _ = await import_xml(db, SPRAVKA_XML, message_id="sort-2")
        third, _ = await import_xml(db, SPRAVKA_XML, message_id="sort-3")
        created = {
            first.id: datetime(2026, 2, 2, 12, 0, tzinfo=timezone.utc),
            second.id: datetime(2026, 2, 2, 8, 30, tzinfo=timezone.utc),
            third.id: datetime(2026, 2, 2, 10, 45, tzinfo=timezone.utc),
        }
        for response_id, moment in created.items():
            await db.execute(
                update(RosreestrResponse)
                .where(RosreestrResponse.id == response_id)
                .values(created_at=moment)
            )
        await db.commit()
        newest_first = [first.id, third.id, second.id]
        oldest_first = [second.id, third.id, first.id]

    def listed(html: str) -> list[int]:
        """Номера ответов в порядке строк таблицы (ссылка на документ)."""
        return [
            int(value)
            for value in re.findall(
                r'class="table__link" href="/rosreestr/(\d+)"', html
            )
        ]

    page = await client.get("/rosreestr/")
    assert page.status_code == 200
    assert listed(page.text) == newest_first
    head = page.text.split("<thead>", 1)[1].split("</thead>", 1)[0]
    assert 'class="is-sorted" aria-sort="descending"' in head
    assert 'href="/rosreestr/?sort=received&amp;order=asc"' in head
    # Форма фильтров несёт сортировку скрытыми полями
    assert '<input type="hidden" name="sort" value="received">' in page.text
    assert '<input type="hidden" name="order" value="desc">' in page.text

    asc = await client.get("/rosreestr/?sort=received&order=asc")
    assert asc.status_code == 200
    assert listed(asc.text) == oldest_first
    head = asc.text.split("<thead>", 1)[1].split("</thead>", 1)[0]
    assert 'class="is-sorted" aria-sort="ascending"' in head
    assert 'href="/rosreestr/?sort=received&amp;order=desc"' in head
    assert '<input type="hidden" name="order" value="asc">' in asc.text

    # Ссылка заголовка сохраняет фильтр поиска
    filtered = await client.get("/rosreestr/?search=Иванов&order=asc")
    assert filtered.status_code == 200
    head = filtered.text.split("<thead>", 1)[1].split("</thead>", 1)[0]
    assert 'class="table__sort"' in head
    sort_href = head.split('class="table__sort" href="', 1)[1].split('"', 1)[0]
    assert "order=desc" in sort_href and "search=" in sort_href

    # Мусорные значения в адресе заменяются умолчаниями
    broken = await client.get("/rosreestr/?sort=foo&order=up")
    assert broken.status_code == 200
    assert listed(broken.text) == newest_first


async def test_html_list_sort_by_document(
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
) -> None:
    """Сортировка списка по столбцу «Дата и документ» (дата документа).

    Дата документа — ``received_at`` (то, что показано в столбце): три
    ответа получают даты документа в порядке, отличном от «Получено»
    (created_at) и номеров записей. По умолчанию список идёт по «Получено»
    (новые сверху), ссылка «Дата и документ» включает её по убыванию,
    повторный клик — по возрастанию; активный столбец помечен is-sorted
    и aria-sort, ссылки сохраняют фильтры, форма несёт sort/order
    скрытыми полями, мусорные значения дают умолчания.
    """
    async with session_maker() as db:
        first, _ = await import_xml(db, SPRAVKA_XML, message_id="doc-1")
        second, _ = await import_xml(db, SPRAVKA_XML, message_id="doc-2")
        third, _ = await import_xml(db, SPRAVKA_XML, message_id="doc-3")
        # «Получено» (created_at): 12:00, 8:30, 10:45 → desc: [first, third, second]
        created = {
            first.id: datetime(2026, 2, 2, 12, 0, tzinfo=timezone.utc),
            second.id: datetime(2026, 2, 2, 8, 30, tzinfo=timezone.utc),
            third.id: datetime(2026, 2, 2, 10, 45, tzinfo=timezone.utc),
        }
        # «Дата и документ» (received_at): 15, 20, 10 января →
        # desc: [second, first, third], asc: [third, first, second] —
        # ни один не совпадает с порядком «Получено» и с номерами записей
        received = {
            first.id: datetime(2026, 1, 15, tzinfo=timezone.utc),
            second.id: datetime(2026, 1, 20, tzinfo=timezone.utc),
            third.id: datetime(2026, 1, 10, tzinfo=timezone.utc),
        }
        for response_id, moment in created.items():
            await db.execute(
                update(RosreestrResponse)
                .where(RosreestrResponse.id == response_id)
                .values(created_at=moment, received_at=received[response_id])
            )
        await db.commit()
        newest_first = [first.id, third.id, second.id]
        document_desc = [second.id, first.id, third.id]
        document_asc = [third.id, first.id, second.id]

    def listed(html: str) -> list[int]:
        """Номера ответов в порядке строк таблицы (ссылка на документ)."""
        return [
            int(value)
            for value in re.findall(
                r'class="table__link" href="/rosreestr/(\d+)"', html
            )
        ]

    def headers(html: str) -> list[tuple[str, str]]:
        """Атрибуты и содержимое th шапки таблицы по порядку столбцов."""
        return re.findall(
            r"<th([^>]*)>(.*?)</th>",
            html.split("<thead>", 1)[1].split("</thead>", 1)[0],
            re.S,
        )

    page = await client.get("/rosreestr/")
    assert page.status_code == 200
    assert listed(page.text) == newest_first
    ths = headers(page.text)
    assert 'class="is-sorted" aria-sort="descending"' in ths[1][0]
    assert "is-sorted" not in ths[2][0]
    # Клик по неактивному столбцу включает его по убыванию — свежие сверху
    assert 'href="/rosreestr/?sort=document&amp;order=desc"' in ths[2][1]
    assert 'href="/rosreestr/?sort=received&amp;order=asc"' in ths[1][1]

    document = await client.get("/rosreestr/?sort=document")
    assert document.status_code == 200
    assert listed(document.text) == document_desc
    ths = headers(document.text)
    assert 'class="is-sorted" aria-sort="descending"' in ths[2][0]
    assert "is-sorted" not in ths[1][0]
    assert 'href="/rosreestr/?sort=received&amp;order=desc"' in ths[1][1]
    assert 'href="/rosreestr/?sort=document&amp;order=asc"' in ths[2][1]
    assert '<input type="hidden" name="sort" value="document">' in document.text
    assert '<input type="hidden" name="order" value="desc">' in document.text

    ascending = await client.get("/rosreestr/?sort=document&order=asc")
    assert ascending.status_code == 200
    assert listed(ascending.text) == document_asc
    ths = headers(ascending.text)
    assert 'class="is-sorted" aria-sort="ascending"' in ths[2][0]
    assert 'href="/rosreestr/?sort=document&amp;order=desc"' in ths[2][1]

    # Ссылка заголовка сохраняет поиск, порядок остаётся по дате документа
    filtered = await client.get("/rosreestr/?search=Иванов&sort=document&order=asc")
    assert filtered.status_code == 200
    assert listed(filtered.text) == document_asc
    ths = headers(filtered.text)
    sort_href = ths[2][1].split('class="table__sort" href="', 1)[1]
    sort_href = sort_href.split('"', 1)[0]
    assert "order=desc" in sort_href and "search=" in sort_href

    # Мусорные значения в адресе заменяются умолчаниями
    broken = await client.get("/rosreestr/?sort=unknown&order=sideways")
    assert broken.status_code == 200
    assert listed(broken.text) == newest_first
    ths = headers(broken.text)
    assert 'class="is-sorted" aria-sort="descending"' in ths[1][0]


def test_created_at_local_converts_utc_to_computer_time() -> None:
    """«Получено» показывает время в часовом поясе компьютера.

    В БД created_at — момент с часовым поясом (PostgreSQL отдаёт UTC),
    наивное значение считается UTC. Местное время сверяется с astimezone():
    на машине с поясом, отличным от UTC, оно отличается от хранимого.
    """
    moment = datetime(2026, 12, 17, 4, 37, tzinfo=timezone.utc)
    response = RosreestrResponse(created_at=moment)
    assert response.created_at_local == moment.astimezone()
    assert (
        response.created_at_local.strftime("%H:%M")
        == moment.astimezone().strftime("%H:%M")
    )

    naive = RosreestrResponse(created_at=datetime(2026, 12, 17, 4, 37))
    assert naive.created_at_local == moment.astimezone()


async def test_html_link_form_by_number(
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
) -> None:
    """Форма карточки связывает ответ по номеру дела и возвращает 303."""
    case = await create_case(
        client,
        case_number="55/2026",
        deceased_last_name="Сидоров",
        deceased_first_name="Сидор",
        deceased_middle_name="Сидорович",
        deceased_birth_date="1990-01-01",
    )
    async with session_maker() as db:
        response, _ = await import_xml(db, VYPISKA_XML)
        response_id = response.id
        assert response.case_id is None

    # До привязки: подходящих дел по ФИО нет — подсказка во всю ширину
    # карточки (12 колонок сетки), а не в одной колонке
    unlinked_page = await client.get(f"/rosreestr/{response_id}")
    assert unlinked_page.status_code == 200
    assert (
        "По ФИО наследодателя подходящих дел не найдено" in unlinked_page.text
    )
    assert 'class="panel__hint case-field--12"' in unlinked_page.text

    reply = await client.post(
        f"/rosreestr/{response_id}/link", data={"case_number": "55/2026"}
    )
    assert reply.status_code == 303
    assert reply.headers["location"].startswith(
        f"/rosreestr/{response_id}?linked=1"
    )
    # Папка дела не задана: привязка состоялась, но файл скопировать некуда
    assert "file_error=" in reply.headers["location"]
    async with session_maker() as db:
        linked = await repository.get_response(db, response_id)
        assert linked is not None
        assert linked.case_id == case["id"]
    page = await client.get(reply.headers["location"])
    assert "не скопирован в папку дела" in page.text
    # «№ дела» в карточке ответа шире на 40% (152 → 213px) — только здесь,
    # в карточке и форме наследственного дела поле прежнее
    assert "case-field case-field--num case-field--num-40" in page.text
    assert 'case-field case-field--num">' not in page.text

    missing = await client.post(
        f"/rosreestr/{response_id}/link", data={"case_number": "нет-такого"}
    )
    assert missing.status_code == 303
    assert "error=" in missing.headers["location"]


async def test_link_copies_archive_to_case_folder(
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
    tmp_path: Path,
) -> None:
    """При привязке архив копируется в папку наследственного дела."""
    case = await create_case(
        client,
        case_number="56/2026",
        deceased_last_name="Сидоров",
        deceased_first_name="Сидор",
        deceased_middle_name="Сидорович",
        deceased_birth_date="1990-01-01",
    )
    folder = tmp_path / "НД 2026-56 Сидоров С.С"
    folder.mkdir()
    async with session_maker() as db:
        row = await db.get(Case, case["id"])
        assert row is not None
        row.case_folder = str(folder)
        await db.commit()
        response, _ = await import_xml(db, VYPISKA_XML)
        assert response.case_id is None
        response_id = response.id
        file_name = response.file_name
        source = Path(response.stored_path or "")
        assert source.is_file()

    reply = await client.post(
        f"/rosreestr/{response_id}/link", data={"case_id": case["id"]}
    )
    assert reply.status_code == 303
    query = parse_qs(urlparse(reply.headers["location"]).query)
    assert query["linked"] == ["1"]
    assert "file_error" not in query
    copied = Path(query["file_copied"][0])
    assert copied == folder / file_name
    assert copied.read_bytes() == source.read_bytes()

    page = await client.get(reply.headers["location"])
    assert "Файл скопирован в папку дела" in page.text
    assert str(copied) in page.text

    # Повторная привязка не создаёт второй файл с тем же содержимым
    again = await client.post(
        f"/rosreestr/{response_id}/link", data={"case_id": case["id"]}
    )
    assert again.status_code == 303
    assert "file_copied=" in again.headers["location"]
    assert [item.name for item in folder.iterdir()] == [file_name]


def test_copy_to_case_folder_does_not_overwrite(
    storage: Path, tmp_path: Path
) -> None:
    """Одинаковые имена в папке дела получают суффикс, тот же файл — нет дубля."""
    first = rosreestr_files.save_archive(b"PK\x03\x04first", "report.zip")
    second = rosreestr_files.save_archive(b"PK\x03\x04second", "report.zip")
    folder = tmp_path / "case"
    folder.mkdir()

    target = rosreestr_files.copy_to_case_folder(
        str(first), str(folder), "..\\..\\report.zip"
    )
    assert target == folder / "report.zip"
    assert target.read_bytes() == b"PK\x03\x04first"

    same = rosreestr_files.copy_to_case_folder(str(first), str(folder), "report.zip")
    assert same == target

    other = rosreestr_files.copy_to_case_folder(str(second), str(folder), "report.zip")
    assert other == folder / "report (2).zip"
    assert other.read_bytes() == b"PK\x03\x04second"

    # Повторная привязка второго ответа находит свою копию по содержимому
    again = rosreestr_files.copy_to_case_folder(str(second), str(folder), "report.zip")
    assert again == other
    assert {item.name for item in folder.iterdir()} == {
        "report.zip",
        "report (2).zip",
    }


async def test_html_sync_and_upload_forms(
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """«Проверить почту» и «Загрузить ZIP»: почта по кнопке, файлы из формы."""
    page = await client.get("/rosreestr/")
    assert page.status_code == 200
    text = page.text
    assert "Проверить почту" in text
    assert "Загрузить ZIP" in text
    # Индикатор проверки почты: спиннер слева от кнопки, место под него
    # зарезервировано в разметке (styles.css), поэтому кнопки не сдвигаются
    assert 'class="registry-sync"' in text
    assert "data-sync-form" in text
    assert 'class="sync-loader"' in text
    assert "data-sync-loader" in text
    assert text.index("data-sync-loader") < text.index("Проверить почту")
    assert "js/form-sync.js" in text
    # Автопривязка осталась в JSON-API и в импорте, кнопки в разделе нет
    assert "Автопривязка" not in text
    assert 'enctype="multipart/form-data"' in text
    assert 'name="files"' in text

    data = zip_bytes({"report.xml": SPRAVKA_XML.encode("utf-8")})
    item = attachment("spravka.zip", data, message_id="html-sync-1")
    monkeypatch.setattr(
        mail_receiver,
        "fetch_attachments",
        lambda mailbox=None, recent_links=(), recent_files=(), known_hashes=(): (
            MailFetchResult(attachments=(item,), scanned=1)
        ),
    )
    synced = await client.post("/rosreestr/sync")
    assert synced.status_code == 303
    assert "synced=1" in synced.headers["location"]
    assert "added=1" in synced.headers["location"]


async def test_html_upload_imports_and_renames(
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
) -> None:
    """Загрузка ZIP идёт тем же путём, что письмо: имя по правилам и связь."""
    await create_case(client)
    data = zip_bytes({"report.xml": SPRAVKA_XML.encode("utf-8")})
    uploaded = await client.post(
        "/rosreestr/upload",
        files=[("files", ("result.zip", data, "application/zip"))],
    )
    assert uploaded.status_code == 303
    location = uploaded.headers["location"]
    assert "uploaded=1" in location
    assert "added=1" in location
    assert "linked=1" in location

    listed = (await client.get(API)).json()
    assert listed["total"] == 1
    item = listed["items"][0]
    # Имя — по шаблону раздела 11, а не имя файла из окна выбора
    assert item["file_name"] != "result.zip"
    assert item["file_name"].startswith("Справка о правах отд. л._")
    assert item["file_name"].endswith(".zip")
    assert item["case_number"] == "12/2026"


async def test_upload_received_at_is_document_date(
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
) -> None:
    """«Получено» при загрузке — дата создания файла в архиве, как у письма."""
    data = zip_bytes(
        {
            "report-1234-Vedomstvo-2025-09-11-398296-02-01[0].xml": (
                SPRAVKA_XML.encode("utf-8")
            )
        },
        date_time=(2025, 9, 11, 11, 7, 6),
    )
    uploaded = await client.post(
        "/rosreestr/upload",
        files=[("files", ("result.zip", data, "application/zip"))],
    )
    assert uploaded.status_code == 303
    assert "added=1" in uploaded.headers["location"]

    item = (await client.get(API)).json()["items"][0]
    assert item["received_at"].startswith("2025-09-11T00:00:00")

    page = await client.get("/rosreestr/")
    assert page.status_code == 200
    # В списке дата получения ответа — в столбце «Дата и документ»
    assert '<span class="mono">11.09.2025</span> |' in page.text


async def test_upload_pdf_only_archive_shows_notice_without_error(
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
) -> None:
    """Список: имя по печатной форме, дата PDF и без метки «Ошибка разбора»."""
    data = zip_bytes(
        {"Справка о выплате пая.pdf": b"%PDF-1.7"}, date_time=PDF_ZIP_DATE
    )
    uploaded = await client.post(
        "/rosreestr/upload",
        files=[("files", ("result.zip", data, "application/zip"))],
    )
    assert uploaded.status_code == 303
    assert "added=1" in uploaded.headers["location"]

    item = (await client.get(API)).json()["items"][0]
    display = "Уведомление о получении ответа: Справка о выплате пая"
    short = "Документ_2026-12-11 Справка о выплате пая.zip"
    assert item["display_name"] == display
    assert item["received_at"].startswith("2026-12-11T00:00:00")

    page = await client.get("/rosreestr/")
    assert display in page.text
    assert "11.12.2026" in page.text
    assert "Ошибка разбора" not in page.text

    detail = await client.get(f"/rosreestr/{item['id']}")
    assert display in detail.text
    # Причина отказа от разбора остаётся в карточке
    assert "Документ не разобран" in detail.text
    assert f'value="{short}"' in detail.text

    download = await client.get(f"/rosreestr/{item['id']}/download")
    assert download.status_code == 200
    disposition = download.headers["content-disposition"]
    assert unquote(disposition.split("utf-8''")[-1]) == short


async def test_html_upload_skips_duplicates(
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
) -> None:
    """Один и тот же файл в пачке и при повторе пропускается (dedupe по байтам)."""
    data = zip_bytes({"report.xml": SPRAVKA_XML.encode("utf-8")})
    first = await client.post(
        "/rosreestr/upload",
        files=[
            ("files", ("result.zip", data, "application/zip")),
            ("files", ("copy.zip", data, "application/zip")),
        ],
    )
    assert first.status_code == 303
    assert "added=1" in first.headers["location"]
    assert "skipped=1" in first.headers["location"]

    again = await client.post(
        "/rosreestr/upload",
        files=[("files", ("copy.zip", data, "application/zip"))],
    )
    assert again.status_code == 303
    assert "added=0" in again.headers["location"]
    assert "skipped=1" in again.headers["location"]
    async with session_maker() as db:
        assert await repository.count_responses(db) == 1


async def test_html_upload_rejects_foreign_file(
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
) -> None:
    """Не ZIP/XML не импортируется, а пустой выбор возвращает предупреждение."""
    rejected = await client.post(
        "/rosreestr/upload",
        files=[("files", ("report.txt", b"hello", "text/plain"))],
    )
    assert rejected.status_code == 303
    location = rejected.headers["location"]
    assert "uploaded=1" in location
    assert "added=0" in location
    assert "errors=1" in location
    async with session_maker() as db:
        assert await repository.count_responses(db) == 0

    empty = await client.post("/rosreestr/upload")
    assert empty.status_code == 303
    assert "error=" in empty.headers["location"]


async def test_html_upload_reports_busy_while_import_runs(
    db_engine: AsyncEngine,
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
) -> None:
    """Загрузка, пришедшая на идущий импорт, получает баннер и не пишет ответ.

    Advisory-lock PostgreSQL общий для проверки почты и загрузки ZIP/XML:
    пока импорт ведёт другой проход (планировщик, соседняя вкладка или
    загрузка в соседней вкладке), «Загрузить ZIP» файлы не обрабатывает —
    раздел показывает баннер «Загрузка файлов уже идёт», сервис отдаёт
    ``busy=True``. После освобождения блокировки тот же файл импортируется.
    """
    data = zip_bytes({"report.xml": SPRAVKA_XML.encode("utf-8")})
    files = [("files", ("result.zip", data, "application/zip"))]
    async with db_engine.connect() as conn:
        await conn.execute(
            text("SELECT pg_advisory_lock(:key)"),
            {"key": rosreestr_response_service.MAIL_SYNC_LOCK_KEY},
        )
        busy = await client.post("/rosreestr/upload", files=files)
        async with session_maker() as db:
            direct = await rosreestr_response_service.import_files(
                db, [("result.zip", data)]
            )
    assert direct.busy is True
    assert direct.scanned == 0
    assert direct.added == 0
    assert busy.status_code == 303
    location = busy.headers["location"]
    assert "uploaded=1" not in location
    assert "added=" not in location
    assert "Загрузка файлов уже идёт" in unquote_plus(location)
    assert "повторите" in unquote_plus(location)
    async with session_maker() as db:
        assert await repository.count_responses(db) == 0

    ok = await client.post("/rosreestr/upload", files=files)
    assert ok.status_code == 303
    assert "added=1" in ok.headers["location"]
    async with session_maker() as db:
        assert await repository.count_responses(db) == 1
