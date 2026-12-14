"""Тесты опознания повторно скачанных файлов Росреестра.

Проверяется ключ сравнения: SHA-256 PDF внутри ZIP, а не ссылка и не имя
файла. Синтетические архивы повторяют поведение выгрузок: XML и подписи
``.sig`` у нового письма другие, PDF приходит тот же.
"""
import io
import zipfile

from app.adapters import rosreestr_fingerprint as fingerprint


def pdf_bytes(
    marker: str = "выписка",
    mod_date: str = "D:20261214035836",
    pages: int = 2,
) -> bytes:
    """Минимальный PDF с метаданными HexaPDF: ``/ModDate`` и ``/Count``."""
    return (
        f"%PDF-1.5\n1 0 obj\n<< /Type /Pages /Count {pages} >>\nendobj\n"
        f"trailer\n<< /ModDate ({mod_date}) >>\n%%EOF\n{marker}\n"
    ).encode("utf-8")


def zip_bytes(files: dict[str, bytes]) -> bytes:
    """ZIP с указанными элементами — конверт выгрузки Росреестра."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def archive(
    pdf: bytes,
    *,
    report_id: str = "11111111-1111-1111-1111-111111111111",
    xml: bytes = b"<extract/>",
    signature: bytes = b"signature",
) -> bytes:
    """Архив Росреестра: XML, PDF выписки и подпись ``.sig``."""
    prefix = f"report-{report_id}-Vedomstvo-2026-12-14-098226-02-01[0]"
    return zip_bytes(
        {
            f"{prefix}.xml": xml,
            f"{prefix}.xml.sig": signature,
            f"{prefix} Вып.pdf": pdf,
            f"{prefix} Вып.pdf.sig": signature,
        }
    )


def test_same_pdf_in_another_envelope_is_duplicate() -> None:
    """Один PDF в архивах с разными XML, подписями и префиксами — дубль."""
    first = fingerprint.describe_archive(
        archive(pdf_bytes(), xml=b"<first/>", signature=b"sig-1")
    )
    second = fingerprint.describe_archive(
        archive(
            pdf_bytes(),
            report_id="22222222-2222-2222-2222-222222222222",
            xml=b"<second/>",
            signature=b"sig-2",
        )
    )
    assert first.sha256 != second.sha256
    assert first.identity_hashes == second.identity_hashes
    known = fingerprint.history_hashes(
        [fingerprint.make_record(first, file_name="Выписка.zip")]
    )
    assert fingerprint.is_duplicate(second, known) is True


def test_describe_archive_skips_signatures_and_service_prefix() -> None:
    """В отпечаток входят только PDF и XML, префикс report-<uuid>- снят."""
    described = fingerprint.describe_archive(
        archive(pdf_bytes(), xml=b"<extract/>")
    )
    assert described.error is None
    assert [item.kind for item in described.documents] == ["xml", "pdf"]
    for item in described.documents:
        assert "report-" not in item.normalized_name
    assert described.documents[1].normalized_name.startswith("vedomstvo-")


def test_different_pdf_is_new() -> None:
    """Другой документ (иные байты PDF) дублем не считается."""
    known = fingerprint.history_hashes(
        [
            fingerprint.make_record(
                fingerprint.describe_archive(archive(pdf_bytes("первый"))),
                file_name="Выписка.zip",
            )
        ]
    )
    fresh = fingerprint.describe_archive(archive(pdf_bytes("второй")))
    assert fingerprint.is_duplicate(fresh, known) is False


def test_archive_with_any_known_document_is_duplicate() -> None:
    """Архив из нескольких комплектов пропускается, если совпал один PDF."""
    first_pdf = pdf_bytes("первый")
    second_pdf = pdf_bytes("второй")
    known = fingerprint.history_hashes(
        [
            fingerprint.make_record(
                fingerprint.describe_archive(archive(first_pdf)),
                file_name="Выписка.zip",
            )
        ]
    )
    multi = fingerprint.describe_archive(
        zip_bytes({"a.pdf": first_pdf, "b.pdf": second_pdf})
    )
    assert fingerprint.is_duplicate(multi, known) is True
    assert len(multi.identity_hashes) == 2


def test_archive_without_pdf_is_compared_by_xml() -> None:
    """Без PDF ключом становится XML: тот же XML — тот же ответ."""
    xml = b"<extract_rights_individ_available_real_estate_objects/>"
    first = fingerprint.describe_archive(zip_bytes({"report.xml": xml}))
    second = fingerprint.describe_archive(
        zip_bytes({"report-22222222-2222-2222-2222-222222222222.xml": xml})
    )
    known = fingerprint.history_hashes(
        [fingerprint.make_record(first, file_name="Справка.zip")]
    )
    assert fingerprint.is_duplicate(second, known) is True


def test_broken_zip_is_compared_by_whole_file() -> None:
    """Нечитаемый архив узнаётся по SHA-256 файла: данные не разобрать."""
    data = b"PK\x03\x04 broken archive"
    described = fingerprint.describe_archive(data)
    assert described.error is not None
    assert described.identity_hashes == (described.sha256,)
    known = fingerprint.history_hashes(
        [fingerprint.make_record(described, file_name="result-d.zip")]
    )
    assert fingerprint.is_duplicate(fingerprint.describe_archive(data), known)
    assert not fingerprint.is_duplicate(
        fingerprint.describe_archive(b"PK\x03\x04 other"), known
    )


def test_single_xml_gets_name_of_downloaded_file() -> None:
    """XML без ZIP: документ называется так же, как скачанный файл."""
    described = fingerprint.describe_archive(
        b'<?xml version="1.0"?>', "Ответ.xml"
    )
    assert described.documents[0].name == "Ответ.xml"
    assert described.documents[0].kind == "xml"
    assert described.identity_hashes == (described.sha256,)


def test_make_record_keeps_pdf_metadata() -> None:
    """Запись истории годится для JSON: имена, размеры, /ModDate и страницы."""
    described = fingerprint.describe_archive(
        archive(pdf_bytes(mod_date="D:20261214035836", pages=6))
    )
    record = fingerprint.make_record(
        described, file_name="Выписка.zip", link="https://lk.rosreestr.ru/x"
    )
    assert record["file_name"] == "Выписка.zip"
    assert record["sha256"] == described.sha256
    assert record["size"] == described.size
    document = record["documents"][1]
    assert document["kind"] == "pdf"
    assert document["mod_date"] == "D:20261214035836"
    assert document["pages"] == 6
    assert record["link"] == "https://lk.rosreestr.ru/x"


def test_history_hashes_ignores_broken_records() -> None:
    """Испорченная запись истории не ломает сравнение остальных."""
    records = [
        {"sha256": "archive", "documents": [{"sha256": "pdf"}, "junk", {}]},
        {"documents": "не список"},
        "junk",
    ]
    assert fingerprint.history_hashes(records) == {"archive", "pdf"}
