"""Модели раздела «Нотариальная контора» (пакет app/models).

Модули портала исторически лежат в app/modules/<модуль>/models.py; раздел
наследственных дел вынесен в отдельные слои (app/models, app/schemas,
app/repositories, app/services) по требованиям задачи. Импорт Case нужен
там, где метаданные собираются целиком: alembic/env.py.
"""
from app.models.case import CASES_SCHEMA, Case

__all__ = ["CASES_SCHEMA", "Case"]
