"""Адрес без служебной фразы об ориентире: поле ответа, объекты и имена.

Росреестр для земельных участков пишет перед адресом «Местоположение
установлено относительно ориентира, расположенного в границах участка.
Почтовый адрес ориентира:». Фраза попадала в поле «Адрес объекта»
(``rosreestr_responses.address``), в объекты дел (``properties.address``)
и в имя документа (``display_name``), съедая лимит имени файла в 180
символов. Теперь её вырезает ``rosreestr_rules.strip_address_prefix`` —
и при разборе XML, и при сборке имён; миграция чистит уже сохранённые
строки.

Порядок: сначала ``address`` ответов и объектов дел (фраза вырезается,
пробелы схлопываются, краевые запятые и точки с запятой снимаются), затем
``display_name``. Где тип известен и адрес есть, имя собирается заново как
«заголовок типа + адрес» — так восстанавливается адрес, обрезанный прежним
лимитом; сокращение адреса то же, что у нового импорта («Российская
Федерация» убирается, «Республика» → «Респ.»). Остальным строкам фраза
вырезается прямо из имени. ``file_name`` не меняется: короткое имя при
скачивании строится по XML, а сохранённое имя чистит
``rosreestr_files.download_name``. Повторный запуск безопасен: строки без
фразы не затрагиваются.

``downgrade`` ничего не делает: прежние имена были обрезаны лимитом, а
адрес с фразой восстанавливать незачем.

Идентификатор ревизии короче 32 символов: ``alembic_version.version_num``
имеет тип ``varchar(32)``, более длинный id роняет запись версии.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010_rosreestr_address_prefix"
down_revision: str | None = "0009_person_rights_fio"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Схема раздела «Нотариальная контора»
SCHEMA = "notary_probate"

# Служебная фраза об ориентире — та же, что ADDRESS_PREFIX_RE в
# app/adapters/rosreestr_rules.py (PostgreSQL, флаг 'gi' — без регистра).
PREFIX = (
    r"Местоположение\s+установлено\s+относительно\s+ориентира"
    r"(?:\s*,\s*расположенного\s+[^.]*?)?"
    r"\s*[.:-]\s*"
    r"Почтовый\s+адрес\s+ориентира\s*[.:-]?\s*"
)

# Начало фразы: по нему узнаётся display_name, собранный прежним импортом
START = r"Местоположение\s+установлено\s+относительно\s+ориентира"

# Заголовок типа для display_name — как DISPLAY_TITLES в rosreestr_rules.py
TITLE = (
    "CASE doc_type "
    "WHEN 'Выписка' THEN 'Выписка из ЕГРН об объекте' "
    "WHEN 'Выписка рег. прав.' THEN 'Выписка из ЕГРН о правах' "
    "WHEN 'Выписка после регистрации' THEN 'Выписка после регистрации' "
    "WHEN 'Выписка после регистрации:' THEN 'Выписка после регистрации:' "
    "WHEN 'Справка о правах отд. л.' THEN 'Справка о правах отдельного лица' "
    "WHEN 'Кадастр' THEN 'Справка о стоимости' "
    "WHEN 'Справка о содержании документов' "
    "THEN 'Справка о содержании документов' "
    "END"
)

# Адрес для display_name: как _short_address — без «Российская Федерация»,
# «Республика» → «Респ.», пробелы схлопнуты, краевые , и ; сняты
SHORT_ADDRESS = (
    "btrim(regexp_replace(regexp_replace(regexp_replace(address, "
    r"'Российская\s+Федерация\s*[,;]?\s*', '', 'gi'), "
    r"'Республика\s+', 'Респ.', 'gi'), '\s+', ' ', 'g'), ' ,;')"
)

# Чистка текста от фразы: вырезать, схлопнуть пробелы, снять края
CLEAN = (
    "btrim(regexp_replace(regexp_replace({column}, :prefix, '', 'gi'), "
    r"'\s+', ' ', 'g'), ' ,;')"
)


def upgrade() -> None:
    """Чистит адрес и имена сохранённых ответов от фразы об ориентире."""
    for table in ("rosreestr_responses", "properties"):
        op.execute(
            sa.text(
                f"UPDATE {SCHEMA}.{table} "
                f"SET address = {CLEAN.format(column='address')} "
                "WHERE address ~* :prefix"
            ).bindparams(prefix=PREFIX)
        )
    op.execute(
        sa.text(
            f"UPDATE {SCHEMA}.rosreestr_responses "
            f"SET display_name = {TITLE} || ' ' || {SHORT_ADDRESS} "
            f"WHERE {TITLE} IS NOT NULL "
            "AND address IS NOT NULL AND btrim(address) <> '' "
            "AND display_name ~* :start"
        ).bindparams(start=START)
    )
    op.execute(
        sa.text(
            f"UPDATE {SCHEMA}.rosreestr_responses "
            f"SET display_name = {CLEAN.format(column='display_name')} "
            "WHERE display_name ~* :prefix"
        ).bindparams(prefix=PREFIX)
    )


def downgrade() -> None:
    """Прежний вид не восстанавливается: имена были обрезаны лимитом."""
