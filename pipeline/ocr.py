"""Image RFQs: upscale to 400 DPI, then OCR.

Tesseract runs locally first. When it is unsure (typical for handwriting), the same
400 DPI image is transcribed by the vision model, if one is configured.
"""

import io
import shutil
import subprocess

from pipeline import llm
from pipeline.config import CONFIG

DPI = 400
PAGE_WIDTH_INCHES = 8.5  # assumption: the photo shows a letter-width page
MIN_CONFIDENCE = CONFIG["ocr_min_confidence"]  # mean Tesseract word confidence, 0-100


def to_400_dpi(path):
    from PIL import Image  # only images need it, so the review UI runs without installs

    image = Image.open(path).convert("L")
    width = int(DPI * PAGE_WIDTH_INCHES)
    image = image.resize((width, round(image.height * width / image.width)), Image.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", dpi=(DPI, DPI))
    return buffer.getvalue()


def tesseract(png):
    """(text, mean word confidence). Raises if Tesseract is not installed."""
    if not shutil.which("tesseract"):
        raise RuntimeError("tesseract is not installed")
    tsv = subprocess.run(
        ["tesseract", "stdin", "stdout", "--dpi", str(DPI), "--psm", "6", "tsv"],
        input=png, capture_output=True, check=True, timeout=120).stdout.decode("utf-8", "replace")
    lines, scores = {}, []
    for row in tsv.splitlines()[1:]:
        cells = row.split("\t")
        if len(cells) == 12 and cells[0] == "5" and cells[11].strip():
            lines.setdefault(tuple(cells[1:5]), []).append(cells[11])
            scores.append(float(cells[10]))
    return "\n".join(" ".join(words) for words in lines.values()), sum(scores) / len(scores) if scores else 0.0


def ocr_image(path):
    png = to_400_dpi(path)
    warnings = ["ocr_source: verify against the original image"]
    text, confidence = "", 0.0
    try:
        text, confidence = tesseract(png)
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        warnings.append(f"tesseract_failed: {exc}")
    engine = "tesseract"
    if confidence < MIN_CONFIDENCE:
        try:
            text, engine = llm.transcribe(png), "vision_model"
        except llm.LLMUnavailable as exc:
            warnings.append(f"low_ocr_confidence ({confidence:.0f}/100), vision fallback unavailable: {exc}")
    return {"text": text, "ocr_engine": engine, "tesseract_confidence": round(confidence), "warnings": warnings}
