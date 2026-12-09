"""Дочитывание Memo-полей базы Access, которые теряет ``access-parser`` 0.0.6.

В записи таблицы Jet 3 (Access 97) конец последней переменной колонки
записан одним байтом (``var_len_count``), а у записей длиннее 255 байт
старшие биты адреса переносятся через jump-таблицу. Библиотека складывает
перенос только с началом колонки, поэтому у «длинных» записей последняя
переменная колонка получает пустой срез: в ``AddTestatorInfo`` вместо
документа наследодателя оказываются пустые байты. На базе нотариуса это
210 дел из 23 024 — в том числе дела, где документ заполнен.

Здесь библиотека не правится: один метод ``AccessTable`` оборачивается
так, что после её разбора дозаполняется последняя переменная колонка —
её конец считается от начала метаданных записи, а не от байта длины.
Функция ``enable_memo_fix()`` идемпотентна и вызывается перед чтением
файла (``reader._parse_table``).
"""
import logging
from typing import Any

from construct.core import ConstructError

from access_parser import access_parser as parser_module

logger = logging.getLogger(__name__)

# Виды значений, которые читаются через Memo: текст и OLE-объект
MEMO_TYPES = (parser_module.TYPE_MEMO, parser_module.TYPE_OLE)
# Шаг адреса при переносе через jump-таблицу записей Jet 3
JUMP_STEP = 0x100
# Метка на обёрнутом методе: повторный вызов не ставит вторую обёртку
PATCHED_FLAG = "_portal_memo_fixed"
# Значения, при которых поле осталось непрочитанным
UNREAD_VALUES = (b"", "")


def _last_column_start(metadata: Any, version: int) -> int:
    """Начало последней переменной колонки в записи: смещение + перенос."""
    addition = 0
    for index in range(len(metadata.variable_length_field_offsets)):
        if version == 3 and index in metadata.variable_length_jump_table:
            addition += JUMP_STEP
    return metadata.variable_length_field_offsets[-1] + addition


def _read_last_column(table: Any, record: bytes, metadata: Any,
                      column_map: dict[int, Any]) -> None:
    """Дочитывает последнюю переменную колонку, если библиотека вернула пусто.

    ``table`` — разбираемая таблица ``AccessTable``: у неё есть уже собранные
    значения (``parsed_table``) и разбор Memo (``_parse_memo``). Пустое
    значение последней колонки означает, что библиотека неверно посчитала её
    конец; настоящий конец — начало метаданных записи, которые идут сразу
    за данными строки.
    """
    column = column_map[sorted(column_map)[-1]]
    if column.type not in MEMO_TYPES:
        return
    values = table.parsed_table.get(column.col_name_str)
    if not values or values[-1] not in UNREAD_VALUES:
        return

    start = _last_column_start(metadata, table.version)
    end = len(record) - metadata.relative_metadata_end
    if not 0 <= start < end:
        return
    try:
        value = table._parse_memo(record[start:end])
    except ConstructError:
        # Не разобралось — лучше байты, чем молча потерянный документ
        value = record[start:end]
    if value is None:
        return
    values[-1] = value
    logger.debug("Дозаполнено Memo-поле %s", column.col_name_str)


def enable_memo_fix() -> None:
    """Включает дочитывание Memo-полей: обёртка ``_parse_dynamic_length_data``."""
    table_class = parser_module.AccessTable
    original = table_class._parse_dynamic_length_data
    if getattr(original, PATCHED_FLAG, False):
        return

    def parse_dynamic_length_data(
        self: Any, record: bytes, metadata: Any, column_map: dict[int, Any],
        null_table: list[bool],
    ) -> None:
        original(self, record, metadata, column_map, null_table)
        _read_last_column(self, record, metadata, column_map)

    setattr(parse_dynamic_length_data, PATCHED_FLAG, True)
    table_class._parse_dynamic_length_data = parse_dynamic_length_data
