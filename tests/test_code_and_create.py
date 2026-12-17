"""Code runner, code requests, and files WESLA creates (decks, documents, PDFs, sheets, pictures)."""
import io
import shutil
import sys
from pathlib import Path

import pytest

from wesla import codegen, creator, runner
from wesla.runner import CodeRunner, RunError, python_imports, node_imports, safe_path


@pytest.fixture
def code(tmp_path, monkeypatch):
    r = CodeRunner(tmp_path)
    r.python_env = Path(sys.prefix)          # use this venv instead of building a new one in every test
    monkeypatch.setattr(runner, "RUN_TIMEOUT_S", 3)
    return r


def test_python_runs_with_input_and_reports_errors(code):
    ok = code.run([{"name": "main.py", "content": "n = int(input())\nprint(n * n)"}], stdin="7\n")
    assert ok["mode"] == "run" and ok["exit_code"] == 0 and ok["stdout"].strip() == "49"
    missing_input = code.run([{"name": "main.py", "content": "input()"}])
    assert "EOFError" in missing_input["stderr"] and "type the answers" in missing_input["hint"]
    assert str(code.runs) not in missing_input["stderr"]           # paths are shown relative to the program


def test_endless_programs_are_stopped(code):
    result = code.run([{"name": "main.py", "content": "while True: pass"}])
    assert result["timed_out"] and "endless loop" in result["hint"]


def test_missing_packages_are_listed_not_installed(code):
    files = [{"name": "main.py", "content": "import os, json\nimport numpy_not_a_real_pkg\nimport telegram\nfrom helpers import x"},
             {"name": "helpers.py", "content": "x = 1"}]
    result = code.run(files)
    assert result["mode"] == "needs" and result["needs"] == ["numpy_not_a_real_pkg", "python-telegram-bot"]


def test_import_scanners():
    assert python_imports({"a.py": "import PIL.Image\nfrom sklearn import svm\nimport sys\nfrom . import x"}) == {"pillow", "scikit-learn"}
    assert node_imports({"a.js": "import x from 'express'; const fs=require('fs'); import('@a/b/c'); import './local.js'"},
                        {"fs"}) == {"express", "@a/b"}


@pytest.mark.parametrize("name", ["../evil.py", "C:/Windows/x.py", "a/../../b.py", ""])
def test_unsafe_file_names_are_refused(name):
    with pytest.raises(RunError):
        safe_path(name)


def test_install_refuses_odd_package_names(code):
    with pytest.raises(RunError):
        code.install("python", ["numpy; rm -rf /"])


def test_web_pages_preview_with_their_linked_files(code):
    result = code.run([{"name": "index.html", "content": '<link rel="stylesheet" href="style.css"><script src="script.js"></script>'},
                       {"name": "style.css", "content": "h1{}"}, {"name": "script.js", "content": "1"}])
    assert result["mode"] == "preview" and result["preview"].endswith("/index.html")
    assert code.file(result["run_id"], "style.css").read_text() == "h1{}"
    with pytest.raises((FileNotFoundError, RunError)):
        code.file(result["run_id"], "../../secret.txt")


def test_languages_that_are_not_installed_offer_an_install(code, monkeypatch):
    monkeypatch.setattr(code, "toolchain_ready", lambda language: False)
    result = code.run([{"name": "main.c", "content": "int main(){}"}])
    assert result["mode"] == "needs" and "WinLibs" in result["toolchain"]["winget"]


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js not installed")
def test_javascript_runs(code):
    assert code.run([{"name": "index.js", "content": "console.log([1,2].map(x => x * 3).join(','))"}])["stdout"].strip() == "3,6"


@pytest.mark.parametrize("text, history, expected", [
    ("create a todo list webpage using html css and js", [], True),
    ("write a python program to check prime numbers", [], True),
    ("give me a full project for a library management system", [], True),
    ("what is python", [], False),
    ("create a ppt on global warming", [], False),
    ("add a dark mode button", [("user", "make a page"), ("assistant", "```html\n<p></p>\n```")], True),
    ("what is the capital of india", [("assistant", "```html\n<p></p>\n```")], False),
])
def test_code_requests(text, history, expected):
    assert codegen.is_code_request(text, history) is expected


def test_code_prompt_keeps_the_latest_code_whole():
    long_code = "```python\n" + "x = 1\n" * 900 + "```"
    msgs = codegen.messages("add a loop", [("user", "write code"), ("assistant", long_code)])
    assert msgs[0]["role"] == "system" and msgs[-2]["content"] == long_code and msgs[-1]["content"] == "add a loop"


@pytest.mark.parametrize("text, kind, topic", [
    ("create a ppt on global warming for class 10", "pptx", "global warming for class 10"),
    ("make a 6 slide presentation about AI in healthcare", "pptx", "AI in healthcare"),
    ("generate an image of a cat on a beach", "image", "a cat on a beach"),
    ("create a pdf on photosynthesis", "pdf", "photosynthesis"),
    ("make a word document about the french revolution", "docx", "the french revolution"),
    ("create an excel sheet for monthly budget", "xlsx", "monthly budget"),
    ("write an essay on pollution", None, None),
    ("what is a pdf", None, None),
])
def test_creation_requests(text, kind, topic):
    assert creator.kind_of(text) == kind
    if topic:
        assert creator.topic_of(text) == topic


OUTLINE = {"title": "Global **Warming**", "subtitle": "Causes and effects",
           "slides": [{"title": "Causes", "bullets": ["Burning coal", "Deforestation"], "notes": "Say this."},
                      {"title": "Effects", "bullets": ["Heatwaves"], "notes": ""}],
           "sections": [{"heading": "Introduction", "paragraphs": ["Earth is warming."], "bullets": ["One"]}],
           "columns": ["Month", "Spent (Rs)"], "rows": [["Jan", "1,200"], ["Feb", 900]]}


def test_outline_parsing_cleans_markdown_and_finds_json():
    outline = creator.parse_outline('Sure! {"title": "**Solar** power", "slides": [{"title": "Intro", "bullets": ["*a*", ""]}]} done')
    assert outline["title"] == "Solar power" and outline["slides"][0]["bullets"] == ["a"]
    with pytest.raises(creator.CreateError):
        creator.parse_outline("no json here")


def test_files_are_built_and_readable():
    from docx import Document
    from openpyxl import load_workbook
    from pptx import Presentation
    import pymupdf
    outline = creator.parse_outline(__import__("json").dumps(OUTLINE))
    deck = Presentation(io.BytesIO(creator.build_pptx(outline, ["https://example.org"])))
    assert len(deck.slides) == 4 and deck.slides[1].notes_slide.notes_text_frame.text == "Say this."
    doc = Document(io.BytesIO(creator.build_docx(outline, ["https://example.org"])))
    assert doc.paragraphs[0].text == "Global Warming" and any(p.text == "Sources" for p in doc.paragraphs)
    pdf = pymupdf.open(stream=creator.build_pdf(outline, []), filetype="pdf")
    assert "Introduction" in pdf[0].get_text()
    sheet = load_workbook(io.BytesIO(creator.build_xlsx(outline))).active
    assert sheet["B2"].value == 1200 and sheet["B3"].value == 900


def test_unsafe_pictures_are_refused_before_the_model_loads():
    with pytest.raises(creator.CreateError, match="can't make that picture"):
        creator.ImageMaker().make("a nude person")


def test_creations_are_served_only_from_their_folder(tmp_path):
    store = creator.Creations(tmp_path)
    item = store.save("deck.pptx", b"x", "pptx")
    assert store.path(item["id"], "deck.pptx").read_bytes() == b"x"
    for bad in ["../deck.pptx", "..\\x", ".hidden"]:
        with pytest.raises(FileNotFoundError):
            store.path(item["id"], bad)
