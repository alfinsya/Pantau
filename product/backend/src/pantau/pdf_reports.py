"""Bounded, offline PDF rendering of the already-authorized immutable report export."""

import csv
import io
import json
from pathlib import Path
from threading import Lock
from xml.sax.saxutils import escape

import reportlab
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer

from pantau.errors import ApiError

FONT_DIR = Path(reportlab.__file__).parent / "fonts"
FONT = TTFont("PantauVera", str(FONT_DIR / "Vera.ttf"))
pdfmetrics.registerFont(FONT)
pdfmetrics.registerFont(TTFont("PantauVeraBold", str(FONT_DIR / "VeraBd.ttf")))
PDF_RENDER_LOCK = Lock()
LABELS = {
    "overview": "Ringkasan",
    "trend": "Tren",
    "sentiment": "Sentimen",
    "sources": "Sumber",
    "mentions": "Mention",
    "coverage": "Cakupan sumber",
}
FIELDS = {
    "total": "Total mention",
    "positive": "Positif",
    "negative": "Negatif",
    "neutral": "Netral",
    "unknown": "Belum diketahui",
    "date": "Tanggal",
    "timezone": "Zona waktu",
    "text": "Teks",
    "published_at": "Dipublikasikan",
    "label": "Sentimen",
    "method": "Metode",
    "name": "Sumber",
    "count": "Jumlah",
    "opinionated": "Beropini",
    "reach": "Reach",
    "status": "Status",
}


def _lines(value, prefix=""):
    if isinstance(value, dict):
        for key, child in value.items():
            if key in {"kind", "schema_version"}:
                continue
            label = FIELDS.get(key, key.replace("_", " ").capitalize())
            yield from _lines(child, f"{prefix}{label}: ")
    elif isinstance(value, list):
        if not value:
            yield prefix + "Tidak ada"
        for index, child in enumerate(value, 1):
            yield from _lines(child, f"{prefix}{index}. ")
    else:
        yield prefix + ("Tidak tersedia" if value is None else str(value))


def _safe_text(value: str) -> str:
    value = "".join(c if c in "\n\t" or ord(c) >= 32 else " " for c in value).replace("\t", " ")
    if any(ord(c) not in FONT.face.charWidths for c in value if c != "\n"):
        raise ApiError(
            422, "PDF_UNSUPPORTED_CHARACTER", "PDF belum mendukung beberapa karakter dalam laporan."
        )
    return escape(value).replace("\n", "<br/>")


def render_report_pdf(csv_content: bytes) -> bytes:
    rows = list(csv.reader(io.StringIO(csv_content.decode("utf-8-sig"))))
    if not rows or rows[0] != ["bagian", "kolom", "nilai"] or any(len(r) != 3 for r in rows):
        raise ApiError(409, "INVALID_REPORT_DATA", "Data laporan tidak valid.")
    rows = rows[1:]
    metadata = {field: value for kind, field, value in rows if kind == "provenance"}
    mention_ids = {kind for kind, _, _ in rows if kind.startswith("mention_")}
    if len(mention_ids) > 200:
        raise ApiError(413, "EXPORT_TOO_LARGE", "PDF dibatasi 200 mention; gunakan ekspor CSV bila tersedia.")
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "PantauTitle",
        parent=styles["Title"],
        fontName="PantauVeraBold",
        fontSize=20,
        leading=26,
        textColor=colors.HexColor("#16483b"),
        alignment=0,
        spaceAfter=12,
    )
    heading_style = ParagraphStyle(
        "PantauHeading",
        fontName="PantauVeraBold",
        fontSize=12,
        leading=17,
        textColor=colors.HexColor("#16483b"),
        spaceBefore=14,
        spaceAfter=6,
    )
    body_style = ParagraphStyle(
        "PantauBody",
        fontName="PantauVera",
        fontSize=8.5,
        leading=13,
        textColor=colors.HexColor("#243c34"),
        wordWrap="CJK",
        spaceAfter=4,
    )
    small_style = ParagraphStyle("PantauSmall", parent=body_style, fontSize=7, leading=10)
    story = [
        Paragraph(_safe_text(metadata.get("judul", "Laporan Pantau")), title_style),
        Paragraph("Laporan berdasarkan snapshot tersimpan", body_style),
    ]
    for key, label in [
        ("revisi_laporan", "Revisi laporan"),
        ("snapshot_id", "Snapshot"),
        ("dataset_revision_id", "Revisi dataset"),
        ("metric_version", "Versi metrik"),
        ("timezone", "Zona waktu"),
        ("as_of", "Data per"),
        ("filter", "Filter"),
    ]:
        if key in metadata:
            story.append(Paragraph(_safe_text(f"{label}: {metadata[key]}"), small_style))
    current = ""
    pending_mention = []
    previous_kind = ""
    for kind, field, value in rows:
        if kind == "provenance":
            continue
        section = "mentions" if kind.startswith("mention_") else kind
        if pending_mention and kind != previous_kind:
            story.append(KeepTogether(pending_mention))
            pending_mention = []
        if section != current:
            current = section
            story.append(Paragraph(_safe_text(LABELS.get(section, section)), heading_style))
        lines = [f"{FIELDS.get(field, field.capitalize())}: {value}"]
        if field in {"data", "sources"}:
            try:
                lines = list(_lines(json.loads(value)))
            except (ValueError, TypeError):
                pass
        target = pending_mention if kind.startswith("mention_") else story
        if kind.startswith("mention_") and field == "text":
            target.append(Spacer(1, 4 * mm))
        target.extend(Paragraph(_safe_text(line), body_style) for line in lines)
        previous_kind = kind
    if pending_mention:
        story.append(KeepTogether(pending_mention))
    story.append(
        Paragraph(
            "Definisi: total adalah jumlah mention snapshot. Positif dan negatif menggunakan "
            "denominator sentimen beropini; unknown ditampilkan terpisah. Reach tidak dihitung.",
            small_style,
        )
    )
    output = io.BytesIO()
    doc = SimpleDocTemplate(
        output,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=19 * mm,
        bottomMargin=18 * mm,
        title=metadata.get("judul", "Laporan Pantau"),
    )

    def footer(canvas, document):
        canvas.setFont("PantauVera", 8)
        canvas.setFillColor(colors.HexColor("#526960"))
        canvas.drawString(18 * mm, 10 * mm, "Pantau - laporan snapshot")
        canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, f"Halaman {document.page}")

    # ReportLab's registered TrueType fonts carry mutable per-document state.
    with PDF_RENDER_LOCK:
        doc.build(story, onFirstPage=footer, onLaterPages=footer)
    data = output.getvalue()
    if len(data) > 8_000_000:
        raise ApiError(413, "EXPORT_TOO_LARGE", "PDF melebihi batas ukuran lokal.")
    return data
