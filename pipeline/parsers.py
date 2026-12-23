"""Turn an RFQ file into one normalized text view.

Non-image formats use the standard library only. Images go through pipeline/ocr.py.
Anything that cannot be read is reported in `warnings`, never guessed.
"""

import base64
import email
import re
import zipfile
import zlib
from email import policy
from pathlib import Path
from xml.etree import ElementTree

from pipeline.ocr import ocr_image

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
CELL = " | "


def xlsx_sheets(path):
    """Cell text per sheet, as a list of rows."""
    with zipfile.ZipFile(path) as z:
        def xml(name):
            return ElementTree.fromstring(z.read(name))

        def text_of(node):
            return "".join(t.text or "" for t in node.iter(f"{{{NS['m']}}}t"))

        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            shared = [text_of(si) for si in xml("xl/sharedStrings.xml").findall("m:si", NS)]
        names = [n for n in z.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)]
        sheets = []
        for name in sorted(names, key=lambda n: int(re.findall(r"\d+", n)[-1])):
            rows = []
            for row in xml(name).iterfind(".//m:row", NS):
                cells = []
                for c in row.findall("m:c", NS):
                    col = 0
                    for ch in re.match(r"[A-Z]*", c.get("r", "")).group():
                        col = col * 26 + ord(ch) - 64
                    cells.extend([""] * (col - 1 - len(cells)))
                    kind = c.get("t")
                    if kind == "inlineStr":
                        value = text_of(c)
                    else:
                        value = c.findtext("m:v", "", NS)
                        if kind == "s" and value:
                            value = shared[int(value)]
                    cells.append(value)
                rows.append(cells)
            sheets.append(rows)
        return sheets


# --- PDF -------------------------------------------------------------------
# Python has no PDF module, so this reads the common case: text-based PDFs with
# Flate / ASCII85 streams and single-byte fonts. Anything else comes back empty
# and is flagged for a person.

_TOKEN = re.compile(
    rb"\((?:\\.|[^\\()])*\)|\[|\]|<<|>>|<[0-9A-Fa-f\s]*>|/[^\s\[\]()<>/]*|[^\s\[\]()<>/]+", re.S)
_ESCAPES = {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b", b"f": b"\f"}


def _pdf_string(token):
    def unescape(m):
        s = m.group(1)
        if s[:1].isdigit():
            return bytes([int(s, 8) & 255])
        return _ESCAPES.get(s, s)

    return re.sub(rb"\\([0-7]{1,3}|.)", unescape, token[1:-1], flags=re.S).decode("cp1252", "replace")


def _pdf_streams(data):
    for m in re.finditer(rb"<<((?:(?!endobj).)*?)>>\s*stream\r?\n(.*?)endstream", data, re.S):
        head, body = m.group(1), m.group(2).strip()
        try:
            if b"ASCII85Decode" in head:
                body = base64.a85decode(body.removeprefix(b"<~").removesuffix(b"~>"))
            if b"FlateDecode" in head:
                body = zlib.decompressobj().decompress(body)
        except (ValueError, zlib.error):
            continue
        if b"BT" in body:
            yield body


def pdf_text(path):
    """Text in reading order: fragments on the same baseline become one row."""
    pages = []
    for stream in _pdf_streams(Path(path).read_bytes()):
        fragments, operands, stack = [], [], []
        ox = oy = x = y = leading = 0.0
        for token in _TOKEN.findall(stream):
            if token[:1] in b"(/<[]" or re.fullmatch(rb"[+-]?(\d+\.?\d*|\.\d+)", token):
                operands.append(token)
                continue
            nums = [float(t) for t in operands if re.fullmatch(rb"[+-]?(\d+\.?\d*|\.\d+)", t)]
            if token == b"q":
                stack.append((ox, oy))
            elif token == b"Q" and stack:
                ox, oy = stack.pop()
            elif token == b"cm" and len(nums) >= 6:
                ox, oy = ox + nums[-2], oy + nums[-1]
            elif token == b"BT":
                x = y = 0.0
            elif token == b"Tm" and len(nums) >= 6:
                x, y = nums[-2], nums[-1]
            elif token in (b"Td", b"TD") and len(nums) >= 2:
                x, y = x + nums[-2], y + nums[-1]
                if token == b"TD":
                    leading = -nums[-1]
            elif token == b"TL" and nums:
                leading = nums[-1]
            elif token == b"T*":
                y -= leading
            elif token in (b"Tj", b"TJ", b"'", b'"'):
                if token in (b"'", b'"'):
                    y -= leading
                text = "".join(_pdf_string(t) for t in operands if t[:1] == b"(")
                if text.strip():
                    fragments.append((round(oy + y), ox + x, len(fragments), text.strip()))
            operands = []
        rows = {}
        for row_y, col_x, order, text in fragments:
            key = next((k for k in rows if abs(k - row_y) <= 2), row_y)
            rows.setdefault(key, []).append((col_x, order, text))
        pages.append("\n".join(
            CELL.join(t for _, _, t in sorted(rows[k])) for k in sorted(rows, reverse=True)))
    return "\n".join(pages)


def normalize(path):
    path = Path(path)
    doc = {"rfq_id": path.stem, "source_file": path.name, "source_type": path.suffix.lstrip("."),
           "sender": None, "arrival_date": None, "text": "", "warnings": []}
    try:
        if path.suffix == ".txt":
            message = email.message_from_bytes(path.read_bytes(), policy=policy.default)
            doc["sender"] = str(message["From"]) if message["From"] else None
            if message["Date"] and message["Date"].datetime:
                doc["arrival_date"] = message["Date"].datetime.date().isoformat()
            body = message.get_body(preferencelist=("plain",))
            headers = "".join(f"{k}: {message[k]}\n" for k in ("From", "Subject") if message[k])
            doc["text"] = headers + "\n" + (body.get_content() if body else "")
        elif path.suffix == ".xlsx":
            doc["text"] = "\n".join(
                CELL.join(row).rstrip(" |") for sheet in xlsx_sheets(path) for row in sheet if any(row))
        elif path.suffix == ".pdf":
            doc["text"] = pdf_text(path)
        elif path.suffix.lower() in (".png", ".jpg", ".jpeg", ".tif", ".tiff"):
            doc.update(ocr_image(path))
        else:
            doc["warnings"].append(f"unsupported_format: {path.suffix}")
    except Exception as exc:  # a new or broken layout must flag the RFQ, not stop the batch
        doc["warnings"].append(f"parse_failed: {type(exc).__name__}: {exc}")
    sent = re.search(r"\bDate:\s*(\d{2})/(\d{2})/(\d{4})", doc["text"])
    if not doc["arrival_date"] and sent:
        doc["arrival_date"] = f"{sent[3]}-{sent[1]}-{sent[2]}"
    if not doc["text"].strip():
        doc["warnings"].append("no_text_extracted")
    return doc
