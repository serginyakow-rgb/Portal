"""Модели раздела «Нотариальная контора» (пакет app/models).

Модули портала исторически лежат в app/modules/<модуль>/models.py; раздел
наследственных дел вынесен в отдельные слои (app/models, app/schemas,
app/repositories, app/services) по требованиям задачи. Импорт моделей нужен
там, где метаданные собираются целиком: alembic/env.py и тестовая база.

Ответы из Росреестра импортируются здесь же: таблицы rosreestr_responses,
rosreestr_response_hashes и properties регистрируются в Base.metadata вместе
с делами.
"""
from app.models.case import CASES_SCHEMA, Case
from app.models.rosreestr import (
    Property,
    RosreestrResponse,
    RosreestrResponseHash,
)

__all__ = [
    "CASES_SCHEMA",
    "Case",
    "Property",
    "RosreestrResponse",
    "RosreestrResponseHash",
]
