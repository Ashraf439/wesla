"""See the files WESLA makes without leaving it: slides, PDFs and Word documents as page pictures, sheets as tables.

- PDF: each page drawn with PyMuPDF.
- PowerPoint and Word: turned into a PDF first, by Microsoft Office when it is installed (PowerPoint or Word,
  through COM, with no window), else by LibreOffice (soffice --headless) when it is installed; then drawn
  like a PDF. With neither, the slides' or pages' text is shown instead.
- Excel: the first sheets as tables, read with openpyxl.

The pictures are kept next to the file (in a .preview folder), so a second look is instant.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import threading
from pathlib import Path

from .log import get_logger

log = get_logger(__name__)
MAX_PAGES = 60
_lock = threading.Lock()            # one Office conversion at a time

_POWERPOINT = r"""
$ErrorActionPreference = 'Stop'
$app = New-Object -ComObject PowerPoint.Application
$already = $app.Presentations.Count
$deck = $app.Presentations.Open($env:WESLA_IN, $true, $false, $false)
$deck.SaveAs($env:WESLA_OUT, 32)
$deck.Close()
if ($already -eq 0) { $app.Quit() }
"""
_WORD = r"""
$ErrorActionPreference = 'Stop'
$app = New-Object -ComObject Word.Application
$app.Visible = $false
$app.DisplayAlerts = 0
$doc = $app.Documents.Open($env:WESLA_IN, $false, $true)
$doc.ExportAsFixedFormat($env:WESLA_OUT, 17)
$doc.Close($false)
if ($app.Documents.Count -eq 0) { $app.Quit() }
"""


class PreviewError(RuntimeError):
    pass


def _office_pdf(source: Path, out: Path) -> bool:
    if os.name != "nt" or not shutil.which("powershell"):
        return False
    script = _POWERPOINT if source.suffix.lower() == ".pptx" else _WORD
    env = {**os.environ, "WESLA_IN": str(source.resolve()), "WESLA_OUT": str(out.resolve())}
    try:
        run = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], env=env,
                             capture_output=True, text=True, timeout=120,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as exc:
        log.info("office conversion failed: %s", exc)
        return False
    if run.returncode != 0 or not out.exists():
        log.info("office conversion failed: %s", (run.stderr or run.stdout)[-300:])
        return False
    return True


def _libreoffice_pdf(source: Path, out: Path) -> bool:
    soffice = shutil.which("soffice") or next((str(p) for p in [
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "LibreOffice/program/soffice.exe",
        Path("/usr/bin/soffice"), Path("/Applications/LibreOffice.app/Contents/MacOS/soffice")] if p.exists()), None)
    if not soffice:
        return False
    try:
        subprocess.run([soffice, "--headless", "--convert-to", "pdf", "--outdir", str(out.parent), str(source)],
                       capture_output=True, timeout=180, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired):
        return False
    made = out.parent / (source.stem + ".pdf")
    if made.exists() and made != out:
        made.replace(out)
    return out.exists()


def _draw(pdf: Path, folder: Path, dpi: int) -> list[Path]:
    import pymupdf
    pages = []
    with pymupdf.open(pdf) as doc:
        for number, page in enumerate(doc, 1):
            if number > MAX_PAGES:
                break
            target = folder / f"page-{number}.png"
            page.get_pixmap(dpi=dpi).save(target)
            pages.append(target)
    return pages


def _text_fallback(source: Path) -> list[dict]:
    """The text of each slide or section, when there is nothing to draw the pages with."""
    if source.suffix.lower() == ".pptx":
        from pptx import Presentation
        out = []
        for slide in Presentation(source).slides:
            texts = [s.text_frame.text.strip() for s in slide.shapes if s.has_text_frame and s.text_frame.text.strip()]
            out.append({"title": texts[0] if texts else "", "lines": texts[1:]})
        return out
    import docx
    document = docx.Document(source)
    out, section = [], None
    for p in document.paragraphs:
        if not p.text.strip():
            continue
        if p.style.name.lower().startswith(("heading", "title")) or section is None:
            section = {"title": p.text.strip(), "lines": []}
            out.append(section)
        else:
            section["lines"].append(p.text.strip())
    return out


def _sheets(source: Path) -> list[dict]:
    import openpyxl
    book = openpyxl.load_workbook(source, read_only=True, data_only=True)
    sheets = []
    for sheet in book.worksheets[:5]:
        rows = []
        for row in sheet.iter_rows(values_only=True, max_row=200):
            rows.append(["" if v is None else str(v) for v in row[:30]])
        sheets.append({"name": sheet.title, "rows": rows})
    book.close()
    return sheets


def preview(source: Path) -> dict:
    """What to show for a made file: {"kind": "pages", "pages": [...]} or tables or text."""
    kind = source.suffix.lower().lstrip(".")
    folder = source.parent / ".preview"
    if kind == "xlsx":
        return {"kind": "sheets", "sheets": _sheets(source)}
    if kind not in {"pdf", "pptx", "docx"}:
        raise PreviewError(f"WESLA can't show {kind} files")
    done = sorted(folder.glob("page-*.png"), key=lambda p: int(p.stem.split("-")[1])) if folder.exists() else []
    if done:
        return {"kind": "pages", "pages": [p.name for p in done], "how": (folder / "how.txt").read_text(encoding="utf-8")
                if (folder / "how.txt").exists() else ""}
    with _lock:
        folder.mkdir(exist_ok=True)
        if kind == "pdf":
            pdf, how = source, "PDF"
        else:
            pdf = folder / "converted.pdf"
            how = "Microsoft Office"
            if not _office_pdf(source, pdf):
                how = "LibreOffice"
                if not _libreoffice_pdf(source, pdf):
                    log.info("no Office or LibreOffice to draw %s; showing its text", source.name)
                    return {"kind": "text", "sections": _text_fallback(source),
                            "note": "Install Microsoft Office or LibreOffice to see the real pages here."}
        pages = _draw(pdf, folder, dpi=96 if kind == "pptx" else 110)
        (folder / "how.txt").write_text(how, encoding="utf-8")
        log.info("preview of %s: %d pages via %s", source.name, len(pages), how)
        return {"kind": "pages", "pages": [p.name for p in pages], "how": how}


def page_path(source: Path, page: str) -> Path:
    if not (page.startswith("page-") and page.endswith(".png") and page[5:-4].isdigit()):
        raise FileNotFoundError(page)
    path = source.parent / ".preview" / page
    if not path.is_file():
        raise FileNotFoundError(page)
    return path


def prepare_later(source: Path) -> None:
    """Draw the pages in the background right after the file is made, so opening the viewer is instant."""
    if source.suffix.lower() in {".pdf", ".pptx", ".docx"}:
        threading.Thread(target=lambda: _safe(source), daemon=True).start()


def _safe(source: Path) -> None:
    try:
        preview(source)
    except Exception as exc:                  # the viewer will try again, and say why, when it is opened
        log.info("preview of %s failed: %s", source.name, exc)
