"""Отпечаток скачанного документа: сравнение по содержимому, а не по ссылке.

Росреестр выдаёт на один и тот же ответ новую ссылку с одноразовым ``token``:
два письма об одном документе дают два разных адреса, поэтому история ссылок
их не отсекает. Сам документ внутри архива не меняется — PDF, который приходит
в ZIP, совпадает байт в байт. Модуль считает SHA-256 каждого PDF (если PDF нет —
каждого XML) и по нему узнаёт повторную выгрузку.

Архив Росреестра — конверт: в нём лежат ``.xml`` с данными, PDF выписки и
подписи ``.sig``. Подписи от одной выгрузки к другой не меняются вместе с
документом и в отпечаток не входят: сравниваются только данные. Служебный
префикс имени ``report-<uuid>-`` отбрасывается — он свой у каждой выгрузки,
а имя документа после него нет.

Правило раздела: письмо-дубль пропускается, если совпал хотя бы один
документ. Архив из нескольких комплектов (Росреестр присылает до одиннадцати
в одном ZIP) считается дублем целиком, даже если остальные документы новые:
так исключается повторный импорт того же ответа.

Испорченный ZIP или архив без PDF/XML сравнивается по SHA-256 всего файла —
такие ответы (Росреестр иногда присылает данные, которые не разбираются) тоже
не скачиваются дважды.

Модуль не читает файлы и не ходит в сеть: на вход — байты скачанного файла,
на выход — запись для истории скачанных файлов (``recent_files.json``).
"""
from __future__ import annotations

import hashlib
import io
import re
import zipfile
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone

# Служебный префикс Росреестра в именах файлов внутри архива
REPORT_PREFIX_RE = re.compile(r"report-[0-9a-f-]{36}-", re.IGNORECASE)
# Метаданные PDF (HexaPDF 0.28.0): /ModDate(D:20261214035836) и число страниц
MOD_DATE_RE = re.compile(rb"/ModDate\s*\(([^)]{0,64})\)")
PAGE_COUNT_RE = re.compile(rb"/Type\s*/Pages\b[^>]*?/Count\s+(\d+)")
PDF_SUFFIX = ".pdf"
XML_SUFFIX = ".xml"
SIGNATURE_SUFFIX = ".sig"
KIND_PDF = "pdf"
KIND_XML = "xml"
KIND_FILE = "file"
ZIP_MAGIC = b"PK"
# Пределы полей записи истории: имена файлов и темы писем приходят извне
MAX_NAME_LEN = 500
MAX_LINK_LEN = 2000


@dataclass(frozen=True)
class DocumentFingerprint:
    """Документ внутри архива: имя, размер и SHA-256 содержимого.

    ``normalized_name`` — имя без служебного префикса Росреестра, в нижнем
    регистре: по нему записи истории читаются глазами, на сравнение он не
    влияет. ``mod_date`` и ``pages`` заполняются для PDF, если метаданные
    нашлись: они помогают различить две выписки по одному объекту.
    """

    name: str
    normalized_name: str
    size: int
    sha256: str
    kind: str
    mod_date: str = ""
    pages: int | None = None

    def as_record(self) -> dict[str, object]:
        """Запись документа для JSON-истории скачанных файлов."""
        return {
            "name": self.name,
            "normalized_name": self.normalized_name,
            "size": self.size,
            "sha256": self.sha256,
            "kind": self.kind,
            "mod_date": self.mod_date,
            "pages": self.pages,
        }


@dataclass(frozen=True)
class ArchiveFingerprint:
    """Отпечаток скачанного файла: SHA-256 всего файла и документы внутри.

    ``documents`` пуст, если архив не читается (``error``) или в нём нет
    PDF/XML: тогда повтор узнаётся по SHA-256 самого файла.
    """

    sha256: str
    size: int
    documents: tuple[DocumentFingerprint, ...] = ()
    error: str | None = None

    @property
    def identity_hashes(self) -> tuple[str, ...]:
        """Хэши, по которым файл сравнивается с историей.

        Основной ключ — PDF: XML-часть Росреестр может пересобрать, а PDF
        выписки остаётся тем же. Если PDF нет, сравниваются XML, а если и их
        нет — сам файл.
        """
        pdf = [item.sha256 for item in self.documents if item.kind == KIND_PDF]
        if pdf:
            return tuple(pdf)
        xml = [item.sha256 for item in self.documents if item.kind == KIND_XML]
        if xml:
            return tuple(xml)
        return (self.sha256,)


def _document(name: str, content: bytes, kind: str) -> DocumentFingerprint:
    """Отпечаток одного документа: хэш содержимого и метаданные PDF."""
    mod_date = ""
    pages: int | None = None
    if kind == KIND_PDF:
        match = MOD_DATE_RE.search(content)
        if match:
            mod_date = match.group(1).decode("latin-1", "replace")
        page_match = PAGE_COUNT_RE.search(content)
        if page_match:
            pages = int(page_match.group(1))
    return DocumentFingerprint(
        name=name,
        normalized_name=REPORT_PREFIX_RE.sub("", name).strip().lower(),
        size=len(content),
        sha256=hashlib.sha256(content).hexdigest(),
        kind=kind,
        mod_date=mod_date,
        pages=pages,
    )


def describe_archive(data: bytes, file_name: str = "") -> ArchiveFingerprint:
    """Отпечаток скачанного файла: ZIP разбирается, одиночный XML — как есть.

    Файл не проверяется на то, что это ответ Росреестра: разбор документа
    делает парсер, а отпечатку достаточно содержимого. ``file_name`` нужен
    только файлу без архива — в ZIP имена берутся из него.
    """
    archive_sha = hashlib.sha256(data).hexdigest()
    if not data.startswith(ZIP_MAGIC):
        kind = KIND_XML if data.lstrip().startswith(b"<") else KIND_FILE
        return ArchiveFingerprint(
            sha256=archive_sha,
            size=len(data),
            documents=(_document(file_name, data, kind),),
        )
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            documents: list[DocumentFingerprint] = []
            for info in archive.infolist():
                if info.is_dir():
                    continue
                lowered = info.filename.lower()
                if lowered.endswith(SIGNATURE_SUFFIX):
                    continue
                if lowered.endswith(PDF_SUFFIX):
                    kind = KIND_PDF
                elif lowered.endswith(XML_SUFFIX):
                    kind = KIND_XML
                else:
                    continue
                documents.append(_document(info.filename, archive.read(info), kind))
    except (zipfile.BadZipFile, OSError, RuntimeError, ValueError) as exc:
        # Битый или зашифрованный архив: сравнивать можно только файл целиком
        return ArchiveFingerprint(
            sha256=archive_sha,
            size=len(data),
            error=f"архив не читается: {exc}",
        )
    return ArchiveFingerprint(
        sha256=archive_sha,
        size=len(data),
        documents=tuple(documents),
    )


def history_hashes(records: Iterable[Mapping[str, object]]) -> set[str]:
    """Хэши из истории скачанных файлов для сравнения с новой выгрузкой.

    Для каждой записи берутся SHA-256 документов и SHA-256 самого файла:
    первое ловит тот же PDF в другом конверте, второе — повторно скачанный
    архив, который не читается.
    """
    hashes: set[str] = set()
    for record in records:
        if not isinstance(record, Mapping):
            continue
        documents = record.get("documents")
        if isinstance(documents, list):
            for item in documents:
                if not isinstance(item, Mapping):
                    continue
                value = item.get("sha256")
                if isinstance(value, str) and value:
                    hashes.add(value)
        value = record.get("sha256")
        if isinstance(value, str) and value:
            hashes.add(value)
    return hashes


def is_duplicate(fingerprint: ArchiveFingerprint, known: set[str]) -> bool:
    """Совпал ли хотя бы один документ файла с уже скачанными."""
    return bool(set(fingerprint.identity_hashes) & known)


def make_record(
    fingerprint: ArchiveFingerprint,
    *,
    file_name: str,
    link: str = "",
    subject: str = "",
    received_at: datetime | None = None,
) -> dict[str, object]:
    """Запись истории о скачанном файле.

    ``link`` остаётся для разбора спорных случаев: по нему видно, из какого
    письма пришёл файл, хотя для поиска дублей он больше не используется.
    """
    return {
        "file_name": file_name[:MAX_NAME_LEN],
        "size": fingerprint.size,
        "sha256": fingerprint.sha256,
        "link": link[:MAX_LINK_LEN],
        "subject": subject[:MAX_NAME_LEN],
        "received_at": received_at.isoformat() if received_at else "",
        "saved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "error": fingerprint.error or "",
        "documents": [item.as_record() for item in fingerprint.documents],
    }
