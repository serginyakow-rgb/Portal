"""Полные имена файлов у сохранённых ответов с фразой об ориентире.

Прежний импорт записывал в ``rosreestr_responses.file_name`` имя по шаблону
``<тип>_<дата>_<объект>_<адрес>.zip``, но служебная фраза об ориентире
съедала лимит 180 символов — адрес обрезался
(«…_респ Башкортоста.zip»). Миграция ``0010_rosreestr_address_prefix``
очистила адрес и ``display_name``, а сохранённое ``file_name`` не меняла:
фразу из старого имени вырезает ``rosreestr_files.download_name``. Теперь
имена строк с фразой собираются заново по тем же правилам, что и при новом
импорте (``mail_receiver._template_file_name`` + ``_finalize_name``):

* заголовок типа и дата — как ``_typed_head`` (у типа с «:» дата через
  дефис); дата берётся из прежнего имени (в нём дата выдачи XML);
* хвост — ``<тип объекта>_<адрес>``, где адрес уже без «Российская
  Федерация», «Республика» → «Респ.» (как ``_short_address``);
* пробелы схлопываются, запрещённые в Windows символы (включая «/» в
  «з/у» и «с/с.») заменяются на «-», краевые « .-» снимаются, длина —
  не больше 180 символов вместе с прежним расширением (``.zip``/``.xml``).

Тип документа берётся из ``doc_type`` строки — тот же, по которому собран
``display_name``. Если типа или объекта для имени нет, фраза просто
вырезается из ``file_name``. Повторный запуск безопасен: строки без фразы
не затрагиваются. Расширение архива сохраняется прежнее.

``downgrade`` ничего не делает: прежние имена были обрезаны лимитом.

Идентификатор ревизии короче 32 символов: ``alembic_version.version_num``
имеет тип ``varchar(32)``, более длинный id роняет запись версии.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011_rosreestr_file_name_prefix"
down_revision: str | None = "0010_rosreestr_address_prefix"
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

# Начало фразы: по нему узнаётся имя, записанное прежним импортом
START = r"Местоположение\s+установлено\s+относительно\s+ориентира"

# Адрес для имени: как _short_address — без «Российская Федерация»,
# «Республика» → «Респ.», пробелы схлопнуты, краевые « ,;» сняты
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

# Длина имени без расширения: MAX_FILE_NAME_LEN (180) минус «.zip»/«.xml»
MAX_STEM_LENGTH = 176


def _forbidden(column: str) -> str:
    """Запрещённые в Windows символы → «-», как mail_receiver._sanitize_name."""
    expr = f"regexp_replace({column}, '[[:cntrl:]]', '-', 'g')"
    for literal in (
        "chr(92)",
        "'/'",
        "':'",
        "'*'",
        "'?'",
        "chr(34)",
        "'<'",
        "'>'",
        "'|'",
    ):
        expr = f"replace({expr}, {literal}, '-')"
    return expr


def _queries() -> list[sa.sql.ClauseElement]:
    """Запросы миграции: пересборка имён с фразой и чистка остатка."""
    rebuild = sa.text(
        f"""
        WITH source AS (
            SELECT id,
                   doc_type,
                   object_type,
                   {SHORT_ADDRESS} AS short_address,
                   substring(
                       file_name from '[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}'
                   ) AS issued_on,
                   CASE WHEN file_name ~* '[.]zip$'
                        THEN '.zip' ELSE '.xml' END AS extension
            FROM {SCHEMA}.rosreestr_responses
            WHERE file_name ~* :start
              AND doc_type IS NOT NULL
              AND btrim(doc_type) <> ''
        ),
        parts AS (
            SELECT id,
                   extension,
                   CASE WHEN right(btrim(doc_type), 1) = ':'
                        THEN left(btrim(doc_type), length(btrim(doc_type)) - 1)
                             || '-' || issued_on
                        ELSE btrim(doc_type) || '_' || issued_on END AS head,
                   concat_ws(
                       '_',
                       nullif(btrim(coalesce(object_type, '')), ''),
                       nullif(btrim(short_address), '')
                   ) AS tail
            FROM source
            WHERE issued_on IS NOT NULL
        ),
        candidates AS (
            SELECT id,
                   extension,
                   regexp_replace(
                       head || '_' || tail, '\\s+', ' ', 'g'
                   ) AS candidate
            FROM parts
            WHERE tail <> ''
        ),
        cleaned AS (
            SELECT id,
                   extension,
                   btrim({_forbidden("candidate")}, ' .-') AS stem
            FROM candidates
        )
        UPDATE {SCHEMA}.rosreestr_responses AS r
        SET file_name = left(c.stem, {MAX_STEM_LENGTH}) || c.extension
        FROM cleaned AS c
        WHERE r.id = c.id
          AND c.stem <> ''
        """
    ).bindparams(start=START)
    fallback = sa.text(
        f"UPDATE {SCHEMA}.rosreestr_responses "
        f"SET file_name = {CLEAN.format(column='file_name')} "
        "WHERE file_name ~* :prefix"
    ).bindparams(prefix=PREFIX)
    return [rebuild, fallback]


def upgrade() -> None:
    """Пересобирает имена сохранённых ответов с фразой об ориентире."""
    for query in _queries():
        op.execute(query)


def downgrade() -> None:
    """Прежний вид не восстанавливается: имена были обрезаны лимитом."""
