"""Offline renderers sharing the exact normalized cells of each frozen report."""

import csv
import json
import unicodedata
from io import BytesIO, StringIO
from pathlib import Path
from threading import Lock

from .report_data import Snapshot

NULL = "Not available"
_EMPTY = "No data in this selection"
_FONT = "ReportVera"
_BOLD = "ReportVeraBold"
_FONT_LOCK = Lock()


def version(fmt: str) -> str:
    if fmt == "csv":
        return "python-csv/1"
    import reportlab

    return f"reportlab/{reportlab.Version}/2"


def render_file(snapshot: Snapshot, fmt: str) -> bytes:
    if fmt == "pdf":
        return _pdf(snapshot)
    if fmt == "csv":
        return _csv(snapshot)
    raise ValueError("Unsupported report format")


def cell(value):
    """Keep typed numbers intact. JSON keys are canonical in both formats."""
    if value is None:
        return NULL
    if isinstance(value, (dict, list, bool)):
        return json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
        )
    return value


def _safe(value):
    value = cell(value)
    if isinstance(value, str):
        for ch in value:
            if ch.isspace() or unicodedata.category(ch) in {"Cf", "Cc"}:
                continue
            if unicodedata.normalize("NFKC", ch) in ("=", "+", "-", "@"):
                return "'" + value
            break
    return value


def _csv(snapshot):
    buffer = StringIO(newline="")
    writer = csv.writer(buffer)
    meta, rows, totals = snapshot["meta"], snapshot["rows"], snapshot["totals"]
    headers = dict.fromkeys(key for row in rows for key in row)
    writer.writerow([*meta, "record_type", *headers, *["total_" + k for k in totals]])
    prefix = [_safe(value) for value in meta.values()]
    suffix = [_safe(value) for value in totals.values()]
    for row in rows:
        writer.writerow([*prefix, "detail", *[_safe(row.get(k)) for k in headers], *suffix])
    if not rows:
        writer.writerow([*prefix, _EMPTY, *suffix])
    return buffer.getvalue().encode("utf-8")


def _fonts():
    import reportlab
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    # Register the local fonts once. ReportLab allocates separate subsets per document.
    with _FONT_LOCK:
        fonts = Path(reportlab.__file__).parent / "fonts"
        for name, file in ((_FONT, "Vera.ttf"), (_BOLD, "VeraBd.ttf")):
            if name not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont(name, str(fonts / file)))
    return pdfmetrics.getFont(_FONT).face.charWidths


def _lines(value, width, metrics):
    """Fold by glyph width, including tokens longer than the entire column."""
    for line in str(cell(value)).expandtabs(4).splitlines() or [""]:
        if line.isprintable():
            # Almost all reading lines fit. Check the actual bundled font's
            # widths before falling back to per-glyph wrapping and escaping.
            try:
                if sum(map(metrics.__getitem__, map(ord, line))) <= width:
                    yield line
                    continue
            except KeyError:
                pass
        buffer = []
        used = 0
        for ch in line:
            for glyph in ch if ord(ch) in metrics else ascii(ch)[1:-1]:
                amount = metrics[ord(glyph)]
                if used + amount > width and buffer:
                    yield "".join(buffer)
                    buffer = []
                    used = 0
                used += amount
                buffer.append(glyph)
        yield "".join(buffer)


def _pdf(snapshot):
    from reportlab.lib.colors import HexColor, white
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen.canvas import Canvas

    meta, rows, totals = snapshot["meta"], snapshot["rows"], snapshot["totals"]
    out = BytesIO()
    width, height = A4
    doc = Canvas(out, pagesize=A4, pageCompression=1, invariant=1)
    metrics = _fonts()
    doc.setTitle(f"{meta['kind'].title()} | {meta['label']}")
    doc.setAuthor("Predictive Maintenance")
    navy = HexColor("#13283C")
    ink = HexColor("#183D55")
    accent = HexColor("#006D60")
    background = HexColor("#E6F3F1")
    margin = 32
    value_x = 173
    size = 8
    y = 0
    section = ""

    def page():
        nonlocal y
        if y:
            doc.showPage()
        doc.setFillColor(navy)
        doc.rect(0, height - 66, width, 66, stroke=0, fill=1)
        doc.setFillColor(white)
        doc.setFont(_BOLD, 15)
        doc.drawString(margin, height - 29, meta["kind"].title() + " report")
        doc.setFont(_BOLD, 9)
        doc.drawRightString(width - margin, height - 28, meta["label"])
        doc.setFont(_FONT, 8)
        doc.drawString(margin, height - 49, "As of " + meta["as_of"])
        doc.drawRightString(
            width - margin,
            height - 49,
            f"{totals['count']} detail rows   /   Run " + meta["run_id"],
        )
        doc.setFillColor(ink)
        doc.drawString(margin, 21, "Generated " + meta["generated_at"] + "   /   " + meta["label"])
        doc.drawRightString(width - margin, 21, "Page " + str(doc.getPageNumber()))
        y = height - 83

    def heading(title):
        nonlocal y
        if y < 81:
            page()
        doc.setFillColor(background)
        doc.rect(margin, y - 6, width - margin * 2, 18, stroke=0, fill=1)
        doc.setFillColor(accent)
        doc.setFont(_BOLD, 9)
        doc.drawString(margin + 6, y, title)
        y -= 21

    def column(x, lines, font, points, color):
        text = doc.beginText(x, y)
        text.setFillColor(color)
        text.setFont(font, points, leading=11)
        text.textLines(lines, trim=0)
        doc.drawText(text)

    def fields(data, minimum_lines=1):
        nonlocal y
        labels = []
        values = []

        def flush():
            nonlocal y
            if labels:
                column(margin + 6, labels, _BOLD, 7.5, ink)
                column(value_x, values, _FONT, size, navy)
                y -= len(labels) * 11
                labels.clear()
                values.clear()

        for label, value in data.items():
            key = label[:1].upper() + label[1:].replace("_", " ")
            repeat = True
            for line in _lines(value, (width - margin - value_x - 3) * 1000 / size, metrics):
                reserve = minimum_lines - 1 if repeat else 0
                if y - (len(labels) + reserve) * 11 < 42:
                    flush()
                    page()
                    heading(section + " (continued)")
                    repeat = True
                labels.append(key if repeat else "")
                values.append(line)
                repeat = False
        flush()
        y -= 8

    channels = {}
    batches = {}

    def reading(row):
        # Print stable IDs once in the source key. Keep the reading itself,
        # both clocks and the context together even on dense multi-day runs.
        nonlocal y
        remaining = row.copy()
        lines = []

        def add(*parts):
            content = "   ·   ".join(parts)
            lines.extend(_lines(content, (width - margin * 2 - 12) * 1000 / size, metrics))

        def take(name):
            return str(cell(remaining.pop(name, None)))

        channel = tuple(
            take(k) for k in ("group_id", "asset_id", "component_id", "signal_id", "time_zone")
        )
        ref = channels.setdefault(channel, len(channels) + 1)
        batch = remaining.pop("batch_id", None)
        batch_ref = f"B{batches.setdefault(batch, len(batches) + 1)}" if batch else NULL
        add(
            f"{section}   /   ID {take('row_id')}",
            f"{take('parent_tag')} {take('component')} {take('profile')} r{take('revision')}",
            f"{take('signal')} {take('value')} {take('unit')}",
            take("basis"),
        )
        if remaining.get("observed_at") == remaining.get("event_time"):
            remaining.pop("event_time", None)
        add(
            f"Observed {take('observed_at')}",
            f"Received {take('received_at')}",
            f"Channel C{ref}   /   Batch {batch_ref}",
        )
        if "context" in remaining:
            add(
                f"Usage {take('usage_reading')} {take('usage_unit')}",
                f"Epoch {take('service_epoch')}",
                take("context"),
            )
        if remaining.get("missing_reason") is None:
            remaining.pop("missing_reason", None)
        if y - 11 * len(lines) < 42:
            page()
        while lines:
            n = max(1, int((y - 42) // 11) + 1)
            chunk, lines = lines[:n], lines[n:]
            column(margin + 6, chunk, _FONT, size, navy)
            y -= len(chunk) * 11
            if lines:
                page()
                heading(section + " (continued)")
        if remaining:
            fields(remaining)
        else:
            y -= 8

    page()
    section = "Snapshot"
    heading(section)
    fields(meta)
    section = "Totals" if rows else _EMPTY
    heading(section)
    fields(totals)
    for number, row in enumerate(rows, 1):
        section = f"Detail {number} of {len(rows)}"
        if meta["kind"] == "sensors":
            reading(row)
        else:
            heading(section)
            fields(row)
    if channels:
        section = "Reading sources"
        heading(section)
        fields(
            {
                f"Channel C{ref}": (
                    f"Group {group}   ·   Zone {zone}\nAsset {asset}\nComponent {component}\nSignal {signal}"
                )
                for (group, asset, component, signal, zone), ref in channels.items()
            },
            minimum_lines=4,
        )
        if batches:
            section = "Import batches"
            heading(section)
            fields({f"Batch B{ref}": batch for batch, ref in batches.items()})
    doc.save()
    return out.getvalue()
