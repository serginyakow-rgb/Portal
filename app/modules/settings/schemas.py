"""Схемы (Pydantic) модуля «Настройки»: тарифы, шаблоны карточек и почта.

Пределы полей ящика Росреестра берутся из ``app.services.mail_settings``:
форма и файл настроек проверяют одни и те же значения, поэтому разойтись
они не могут.
"""
from typing import Any

from pydantic import BaseModel, field_validator, model_validator

from app.services import mail_settings

# Границы поля «Вид имущества»
MAX_ASSET_TYPE = 200

# Шаблон карточки раздела «Задачи»: длина названия и число пунктов проверки
MAX_TEMPLATE_TITLE = 200
MAX_TEMPLATE_CHECKS = 10


class InheritanceTariffInput(BaseModel):
    """Данные формы строки справочника: вид имущества и региональный тариф."""

    asset_type: str = ""
    rate: int

    @field_validator("asset_type")
    @classmethod
    def validate_asset_type(cls, value: str) -> str:
        """Схлопывает пробелы и требует непустой вид имущества."""
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("Вид имущества обязателен")
        if len(cleaned) > MAX_ASSET_TYPE:
            raise ValueError(f"Вид имущества слишком длинный (максимум {MAX_ASSET_TYPE} символов)")
        return cleaned

    @field_validator("rate", mode="before")
    @classmethod
    def prepare_rate(cls, value: Any) -> Any:
        """Принимает число из формы: убирает пробелы, пустое значение — ошибка."""
        if isinstance(value, str):
            cleaned = value.replace("\u00a0", " ").replace(" ", "").strip()
            if not cleaned:
                raise ValueError("Региональный тариф обязателен")
            try:
                return int(cleaned)
            except ValueError as exc:
                raise ValueError("Региональный тариф должен быть целым числом") from exc
        return value

    @field_validator("rate")
    @classmethod
    def validate_rate(cls, value: int) -> int:
        """Тариф — целое число больше нуля."""
        if value <= 0:
            raise ValueError("Региональный тариф должен быть больше 0")
        return value


class CardTemplateInput(BaseModel):
    """Данные окна «Добавить шаблон»: название и описания отмеченных пунктов.

    Пункты приходят уже отобранными: маршрут берёт описание только из тех
    строк формы, где стоит чек-бокс, поэтому неотмеченные поля сюда
    не попадают. Пустой список разрешён — шаблон может быть без пунктов.
    """

    title: str = ""
    checks: list[str] = []

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        """Схлопывает пробелы и требует непустое название шаблона."""
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("Название шаблона обязательно")
        if len(cleaned) > MAX_TEMPLATE_TITLE:
            raise ValueError(
                f"Название шаблона слишком длинное (максимум {MAX_TEMPLATE_TITLE} символов)"
            )
        return cleaned

    @field_validator("checks")
    @classmethod
    def validate_checks(cls, value: list[str]) -> list[str]:
        """Схлопывает пробелы, выбрасывает пустые описания и держит предел в 10."""
        cleaned = [" ".join(item.split()) for item in value]
        cleaned = [item for item in cleaned if item]
        if len(cleaned) > MAX_TEMPLATE_CHECKS:
            raise ValueError(
                f"Пунктов проверки слишком много (максимум {MAX_TEMPLATE_CHECKS})"
            )
        return cleaned


class MailAccountInput(BaseModel):
    """Данные формы ящика Росреестра: сервер, вход, папка и фильтр отправителя.

    ``sender_filter`` — поле «Проверять письма от адресата»: заполненное поле
    ограничивает чтение почты письмами этого адреса, пустое — читаются все
    письма в папке. Новый ящик открывается со значением по умолчанию
    (``noreply-site@rosreestr.ru``).

    Настройки обработки ответов (автопривязка, копия в папку дела и др.)
    общие для раздела — их проверяет ``MailProcessingInput``.
    """

    host: str = ""
    port: int = mail_settings.DEFAULT_PORT
    login: str = ""
    password: str = ""
    folder_kind: str = mail_settings.FOLDER_INBOX
    folder: str = ""
    sender_filter: str = mail_settings.DEFAULT_SENDER_FILTER

    @field_validator("host")
    @classmethod
    def validate_host(cls, value: str) -> str:
        """Сервер IMAP: имя хоста или адрес без пробелов внутри."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Сервер почты обязателен")
        if len(cleaned) > mail_settings.MAX_HOST_LEN:
            raise ValueError(
                "Адрес сервера слишком длинный "
                f"(максимум {mail_settings.MAX_HOST_LEN} символов)"
            )
        if " " in cleaned:
            raise ValueError("В адресе сервера не должно быть пробелов")
        return cleaned

    @field_validator("port", mode="before")
    @classmethod
    def prepare_port(cls, value: Any) -> Any:
        """Принимает порт из формы: пустое значение и мусор — ошибка."""
        if isinstance(value, str):
            cleaned = value.strip()
            if not cleaned:
                raise ValueError("Порт обязателен")
            try:
                return int(cleaned)
            except ValueError as exc:
                raise ValueError("Порт должен быть целым числом") from exc
        return value

    @field_validator("port")
    @classmethod
    def validate_port(cls, value: int) -> int:
        """Порт — целое число в допустимых пределах."""
        if not mail_settings.MIN_PORT <= value <= mail_settings.MAX_PORT:
            raise ValueError(
                f"Порт должен быть от {mail_settings.MIN_PORT} "
                f"до {mail_settings.MAX_PORT}"
            )
        return value

    @field_validator("login")
    @classmethod
    def validate_login(cls, value: str) -> str:
        """Логин почтового ящика обязателен."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Логин обязателен")
        if len(cleaned) > mail_settings.MAX_LOGIN_LEN:
            raise ValueError(
                "Логин слишком длинный "
                f"(максимум {mail_settings.MAX_LOGIN_LEN} символов)"
            )
        return cleaned

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: str) -> str:
        """Пароль не обрезается: пробелы по краям могут быть его частью."""
        if len(value) > mail_settings.MAX_PASSWORD_LEN:
            raise ValueError(
                "Пароль слишком длинный "
                f"(максимум {mail_settings.MAX_PASSWORD_LEN} символов)"
            )
        return value

    @field_validator("folder_kind")
    @classmethod
    def validate_folder_kind(cls, value: str) -> str:
        """Вид папки: входящие или своя; неизвестное значение — входящие."""
        cleaned = value.strip().casefold()
        if cleaned not in mail_settings.FOLDER_KINDS:
            return mail_settings.FOLDER_INBOX
        return cleaned

    @field_validator("folder")
    @classmethod
    def validate_folder(cls, value: str) -> str:
        """Имя своей папки: без кавычки — она ломает выбор папки в IMAP."""
        cleaned = value.strip()
        if len(cleaned) > mail_settings.MAX_FOLDER_LEN:
            raise ValueError(
                "Имя папки слишком длинное "
                f"(максимум {mail_settings.MAX_FOLDER_LEN} символов)"
            )
        if '"' in cleaned:
            raise ValueError("В имени папки нельзя использовать кавычку")
        return cleaned

    @field_validator("sender_filter")
    @classmethod
    def validate_sender_filter(cls, value: str) -> str:
        """Адрес отправителя: пусто — все письма, иначе почтовый адрес.

        Фильтр попадает в команду ``SEARCH FROM`` IMAP, поэтому одиночная
        кавычка и пробелы в адресе ломали бы запрос к папке.
        """
        cleaned = value.strip()
        if len(cleaned) > mail_settings.MAX_SENDER_FILTER_LEN:
            raise ValueError(
                "Адрес отправителя слишком длинный "
                f"(максимум {mail_settings.MAX_SENDER_FILTER_LEN} символов)"
            )
        if not cleaned:
            return ""
        if '"' in cleaned or any(char.isspace() for char in cleaned):
            raise ValueError("Адрес отправителя не должен содержать кавычек и пробелов")
        if "@" not in cleaned:
            raise ValueError("Адрес отправителя должен содержать «@»")
        return cleaned

    @model_validator(mode="after")
    def normalize_folder(self) -> "MailAccountInput":
        """Согласует папку: для «входящих» имя не нужно, для своей — обязательно."""
        if self.folder_kind == mail_settings.FOLDER_CUSTOM:
            if not self.folder:
                raise ValueError("Укажите папку с письмами Росреестра")
        else:
            self.folder = ""
        return self


class MailProcessingInput(BaseModel):
    """Данные формы «Обработка ответов»: общие настройки раздела.

    Чек-боксы приходят строкой «1» или не приходят вовсе (снятая галка).
    «Скачивать файл ответа в папку дела» действует только вместе с
    автопривязкой: без привязки архиву некуда попасть, поэтому отметка второй
    галки без первой снимается.

    ``auto_check_minutes`` — поле «минут»: пустая строка (галка автопроверки
    снята, поле заблокировано и не отправляется) означает «не менять» —
    маршрут подставит сохранённый интервал. Нецифровые символы отклоняются:
    в поле принимается только целое число минут.
    """

    auto_link: bool = False
    auto_copy_to_case: bool = False
    rename_archive_members: bool = False
    auto_check: bool = False
    auto_check_minutes: str = ""

    @field_validator("auto_check_minutes")
    @classmethod
    def validate_minutes(cls, value: str) -> str:
        """Минуты — целое число в допустимых пределах; пустое поле разрешено."""
        cleaned = value.strip()
        if not cleaned:
            return ""
        if not cleaned.isascii() or not cleaned.isdigit():
            raise ValueError("Минуты должны быть целым числом")
        number = int(cleaned)
        if not (
            mail_settings.MIN_POLL_MINUTES
            <= number
            <= mail_settings.MAX_POLL_MINUTES
        ):
            raise ValueError(
                f"Минут должно быть от {mail_settings.MIN_POLL_MINUTES} "
                f"до {mail_settings.MAX_POLL_MINUTES}"
            )
        return str(number)

    @model_validator(mode="after")
    def normalize_flags(self) -> "MailProcessingInput":
        """Отметка «скачивать в папку дела» без автопривязки снимается."""
        if not self.auto_link:
            self.auto_copy_to_case = False
        return self
