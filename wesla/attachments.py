"""Read local uploads into labelled passages for retrieval.

PDFs use PyMuPDF (fastest here, and scanned pages get OCR); spreadsheets keep a per-chunk column
header so large sheets stay searchable. Word, PowerPoint and the other office and web formats go
through Microsoft MarkItDown, which keeps headings, lists and tables as Markdown: fewer, clearer
tokens for the model than flattened text.
"""
import io
import re
import zipfile
from pathlib import Path

# formats MarkItDown reads that WESLA had no reader for before
MARKITDOWN_ONLY = {".xls", ".htm", ".html", ".epub", ".msg", ".ipynb", ".zip", ".rss", ".atom"}
_SLIDE = re.compile(r"<!--\s*Slide number:\s*(\d+)\s*-->", re.I)
_HEADING = re.compile(r"^#{1,3} +(.+)$", re.M)


def markdown_of(name, data):
    """MarkItDown's Markdown for one file; local conversion only (no web, no LLM, no plugins)."""
    from markitdown import MarkItDown, StreamInfo
    result = MarkItDown(enable_plugins=False).convert_stream(
        io.BytesIO(data), stream_info=StreamInfo(extension=Path(name).suffix.lower(), filename=Path(name).name))
    return (result.markdown or "").strip()


def markdown_sections(text, ext):
    """Split converted Markdown at slides (PowerPoint) or headings, so each passage keeps its label."""
    if ext == ".pptx" and _SLIDE.search(text):
        parts = _SLIDE.split(text)[1:]
        for number, body in zip(parts[::2], parts[1::2]):
            if body.strip():
                yield f"slide {number}", body.strip()
        return
    marks = list(_HEADING.finditer(text))
    if not marks:
        yield "text", text
        return
    if marks[0].start() > 0 and text[:marks[0].start()].strip():
        yield "start", text[:marks[0].start()].strip()
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        yield m[1].strip()[:80], text[m.start():end].strip()

def passages(name, data):
    ext = Path(name).suffix.lower()
    file = io.BytesIO(data)
    if ext in {".docx", ".xlsx", ".pptx"}:
        with zipfile.ZipFile(file) as archive:
            if sum(x.file_size for x in archive.infolist()) > 80_000_000:
                raise ValueError("This Office document is too large to expand.")
        file.seek(0)
    if ext in {".docx", ".pptx"} | MARKITDOWN_ONLY:
        try:
            text = markdown_of(name, data)
        except ImportError:
            text = None
        except Exception as exc:
            if ext in MARKITDOWN_ONLY:
                raise ValueError(f"Could not read this {ext} file: {exc}") from exc
            text = None                      # fall back to the built-in Word/PowerPoint readers below
        if text:
            yield from markdown_sections(text, ext)
            return
        if ext in MARKITDOWN_ONLY:
            raise ValueError("No readable text found in this file.")
    if ext == ".pdf":
        import pymupdf
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            if doc.needs_pass:
                raise ValueError("Unlock this PDF before uploading.")
            yield from ((f"page {p.number+1}", p.get_text()) for p in doc)
    elif ext == ".docx":
        from docx import Document
        doc = Document(file)
        for block in doc.iter_inner_content():
            if hasattr(block, "rows"):
                yield "table", "\n".join(" | ".join(c.text for c in row.cells) for row in block.rows)
            else:
                yield "paragraph", block.text
    elif ext == ".xlsx":
        from openpyxl import load_workbook
        book = load_workbook(file, read_only=True, data_only=True)
        try:
            for sheet in book:
                rows = enumerate(sheet.values, 1)
                header = ""
                group = []
                start = 1
                for i, row in rows:
                    values = " | ".join("" if x is None else str(x) for x in row).strip(" |")
                    if not values:
                        continue
                    if not header:
                        header = values[:300]
                    line = f"Row {i}: {values}"
                    if group and (sum(map(len, group)) + len(line) > 800 or len(group) >= 8):
                        yield f"{sheet.title}, rows {start}–{i-1}", f"Columns: {header}\n" + "\n".join(group)
                        group = []
                    if not group:
                        start = i
                    group.append(line)
                if group:
                    yield f"{sheet.title}, from row {start}", f"Columns: {header}\n" + "\n".join(group)
        finally:
            book.close()
    elif ext == ".pptx":
        from lxml import etree
        with zipfile.ZipFile(file) as z:
            slides = [n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml",n)]
            for n in sorted(slides,key=lambda n:int(re.search(r"\d+",n).group())):
                root = etree.fromstring(z.read(n),parser=etree.XMLParser(resolve_entities=False, no_network=True))
                yield Path(n).stem, " ".join(root.xpath("//*[local-name()='t']/text()"))
    elif ext in {".txt",".md",".csv",".tsv",".json",".log",".py",".js",".html",".xml",".yaml",".yml"}:
        encoding = "utf-16" if data.startswith((b"\xff\xfe",b"\xfe\xff")) else "utf-8-sig"
        yield "text", data.decode(encoding)
    else:
        raise ValueError("Unsupported format. Use PDF, Word, Excel, PowerPoint, HTML, EPUB, Outlook (.msg), ZIP or a text file.")

def extract(name, data, *, pages=None):
    chunks = []
    total = 0
    for label,text in (passages(name,data) if pages is None else pages):
        total += len(text)
        if total > 600000:
            raise ValueError("Please split files containing over 600,000 characters.")
        for start in range(0,len(text),1200):
            part = text[start:start+1200].strip()
            if part:
                chunks.append({"source":f"{name} · {label}", "text":part})
    if not chunks:
        raise ValueError("No readable text found. Scanned documents need OCR first.")
    return chunks

def select_passages(files, question):
    terms = set(re.findall(r"\w{3,}",question.lower()))
    candidates = []
    for f in files:
        ranked = sorted(f.chunks, key=lambda c: len(terms.intersection(re.findall(r"\w+",c.text.lower()))), reverse=True)
        candidates.append(ranked[:8])
    chosen = []
    for i in range(8):
        for group in candidates:
            if len(group)>i:
                chosen.append(group[i])
    return chosen



def student_roster(path):
    """Read the roster from a workbook with one clearly identified student sheet."""
    from openpyxl import load_workbook

    counts = []
    with path.open("rb") as source:
        book = load_workbook(source, read_only=True, data_only=True)
        try:
            for sheet in book:
                rows = iter(sheet.values)
                header = next((row for row in rows if any(value is not None for value in row)), ())
                columns = [str(value).strip().casefold() for value in header]
                if "student id" in columns:
                    index = columns.index("student id")
                    name_index = columns.index("student name") if "student name" in columns else None
                    ids, names = [], []
                    for row in rows:
                        if index >= len(row) or row[index] is None or not str(row[index]).strip():
                            continue
                        ids.append(str(row[index]).strip())
                        if name_index is not None and name_index < len(row) and row[name_index] is not None:
                            names.append(str(row[name_index]).strip())
                    counts.append((sheet.title, len(ids), len(set(ids)), names))
        finally:
            book.close()
    return counts[0] if len(counts) == 1 else None
