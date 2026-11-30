"""Offline, bounded PDF reports from the authorized saved-dashboard export payload."""

import io
import json
import math
from datetime import datetime, timezone

from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.graphics.charts.piecharts import Pie
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import LongTable, PageBreak, Paragraph, SimpleDocTemplate, Spacer, TableStyle

from pantau.pdf_reports import PDF_RENDER_LOCK, _safe_text


def render(data):
    style = ParagraphStyle("dashboard", fontName="PantauVera", fontSize=9, leading=13, wordWrap="CJK")
    heading = ParagraphStyle(
        "dashboard_heading", parent=style, fontName="PantauVeraBold", fontSize=15, leading=20, spaceAfter=10
    )
    story = []

    def paragraph(value, title=False):
        story.append(Paragraph(_safe_text(str(value)), heading if title else style))

    def table(rows, widths=None):
        cells = [[Paragraph(_safe_text(str(value)), style) for value in row] for row in rows]
        result = LongTable(cells, colWidths=widths, repeatRows=1, hAlign="LEFT")
        result.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e3f0e8")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#cbd5ce")),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        story.append(result)

    summary, config = data["computed"], data["configuration"]
    paragraph(data["title"], True)
    paragraph(
        "DATA SINTETIS — demonstrasi, bukan pengukuran empiris"
        if summary["is_synthetic"]
        else "Data pengguna — pemrosesan mengikuti izin pemilik dataset"
    )
    paragraph("Versi dashboard: " + str(data["dashboard_version"]))
    paragraph("Dibuat: " + datetime.now(timezone.utc).isoformat())
    paragraph("Dataset: " + str(config["dataset_id"]) + " · Revisi: " + str(config["revision_id"]))
    paragraph("Checksum: " + summary["checksum"])
    paragraph("Filter tersimpan: " + json.dumps(config.get("filters", {}), ensure_ascii=False))
    if "text" in config["widgets"] and config.get("text_content"):
        paragraph("Catatan dashboard", True)
        for line in config["text_content"].splitlines():
            paragraph(line)
    paragraph(
        "Jumlah record berbeda dari unique social mention; unknown tetap terpisah. NSS "
        "menggunakan positive + negative + neutral sebagai denominator."
    )
    story.append(Spacer(1, 10))
    table(
        [["Metrik", "Nilai"]]
        + [[key, "N/A" if value is None else str(value)] for key, value in summary["counts"].items()],
        [260, 250],
    )
    for field, groups in summary["groups"].items():
        story.append(Spacer(1, 12))
        paragraph("Distribusi " + field, True)
        table(
            [[field, "Record"]]
            + [[row["name"] if row["name"] is not None else "Unknown", row["value"]] for row in groups],
            [350, 160],
        )
    if summary["trend"]:
        story.append(PageBreak())
        paragraph("Tren harian — maksimum seratus hari terakhir pada PDF", True)
        table(
            [["Tanggal", "Total", "Positif", "Negatif", "Netral"]]
            + [
                [row[key] for key in ("date", "total", "positive", "negative", "neutral")]
                for row in summary["trend"][-100:]
            ],
            [150, 90, 90, 90, 90],
        )
    for identifier, chart in data.get("charts", {}).items():
        story.append(PageBreak())
        spec = config["chart_specs"][identifier]
        paragraph(spec.get("title") or identifier, True)
        paragraph("Jenis: " + spec["type"] + " · Agregasi: " + spec.get("aggregation", "count"))
        paragraph(
            "Dataset: "
            + spec.get("dataset_id", config["dataset_id"])
            + " · Revisi: "
            + str(chart["revision_id"])
        )
        paragraph("Checksum: " + chart["checksum"] + " · Record terfilter: " + str(chart["filtered_rows"]))
        groups = (chart["histogram"] if spec["type"] == "histogram" else chart["groups"])[:30]
        if chart["groups_truncated"] or len(chart["groups"]) > 30:
            paragraph(
                "PDF menampilkan tiga puluh grup pertama; gunakan ekspor JSON untuk data "
                "grafik yang lebih lengkap."
            )
        values = [row["value"] for row in groups]
        if groups and all(
            isinstance(value, (float, int)) and math.isfinite(value) and abs(value) < 1e15 for value in values
        ):
            drawing = Drawing(510, 210)
            if spec["type"] in {"pie", "donut"} and min(values) >= 0 and sum(values) > 0:
                chart_image = Pie()
                chart_image.x, chart_image.y, chart_image.width, chart_image.height = 160, 15, 170, 170
                chart_image.data = values
                chart_image.labels = [str(row["name"])[:24] for row in groups]
                drawing.add(chart_image)
                story.append(drawing)
            elif spec["type"] in {"bar", "horizontal_bar", "histogram"}:
                chart_image = VerticalBarChart()
                chart_image.x, chart_image.y, chart_image.width, chart_image.height = 60, 55, 430, 145
                chart_image.data = [values]
                chart_image.categoryAxis.categoryNames = [str(i + 1) for i in range(len(values))]
                chart_image.bars[0].fillColor = colors.HexColor("#16845b")
                drawing.add(chart_image)
                story.append(drawing)
        paragraph(
            "Tabel agregasi berikut berasal dari revisi terpin. Diagram interaktif dan peta "
            "dapat diekspor terpisah melalui antarmuka grafik."
        )
        table(
            [["Grup", "Kategori", "Nilai"]]
            + [
                [row["name"], row.get("group", ""), "N/A" if row["value"] is None else row["value"]]
                for row in groups
            ],
            [240, 150, 120],
        )
    for forecast in data.get("forecasts", []):
        story.append(PageBreak())
        paragraph("Forecast terpin: " + str(forecast["id"]), True)
        paragraph("Status: " + forecast["status"] + " · Revisi training: " + str(forecast["revision_id"]))
        result = forecast.get("result") or {}
        if result.get("predictions"):
            paragraph(
                "Algoritma: "
                + result["algorithm"]
                + " · "
                + result.get("interval_method", "Interval tidak tersedia")
            )
            table(
                [["Tanggal", "Prediksi", "Bawah", "Atas"]]
                + [
                    [point.get(key, "N/A") for key in ("date", "value", "lower", "upper")]
                    for point in result["predictions"]
                ],
                [150, 120, 120, 120],
            )
            paragraph("Metrik evaluasi: " + json.dumps(result["metrics"]))
            for limitation in result.get("limitations", []):
                paragraph(limitation)
    output = io.BytesIO()
    with PDF_RENDER_LOCK:
        SimpleDocTemplate(
            output,
            pagesize=A4,
            leftMargin=40,
            rightMargin=40,
            topMargin=35,
            bottomMargin=35,
            title="Pantau dashboard report",
            author="Pantau",
        ).build(story)
    return output.getvalue()
