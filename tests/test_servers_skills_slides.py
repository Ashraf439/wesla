"""Server mode, project READMEs, more languages, skills, slide layouts and picture prompts."""
import io
import json
import sys
import time
import urllib.request

import pytest

from wesla import creator, skills
from wesla.runner import (TOOLCHAINS, CodeRunner, go_imports, readme_for, server_kind)


@pytest.fixture
def runner(tmp_path):
    r = CodeRunner(tmp_path)
    r.python_env = type(r.python_env)(sys.prefix)     # use the test interpreter, no new venv
    r.ensure_python = lambda: sys.executable
    yield r
    r.stop_all()


def test_server_kinds():
    assert server_kind("python", {"main.py": "import streamlit as st\nst.write(1)"}, "main.py") == "streamlit"
    assert server_kind("python", {"app.py": "from flask import Flask\napp = Flask(__name__)\napp.run()"}, "app.py") == "python-server"
    assert server_kind("python", {"main.py": "from fastapi import FastAPI\napp = FastAPI()"}, "main.py") == "uvicorn"
    assert server_kind("javascript", {"server.js": "require('http').createServer(()=>{}).listen(3000)"}, "server.js") == "node-server"
    assert server_kind("python", {"main.py": "print('hi')"}, "main.py") is None


def test_python_http_server_runs_and_stops(runner):
    code = ("import http.server, os\n"
            "class H(http.server.BaseHTTPRequestHandler):\n"
            "    def do_GET(self):\n"
            "        self.send_response(200); self.end_headers(); self.wfile.write(b'hello server')\n"
            "http.server.HTTPServer(('127.0.0.1', int(os.environ['PORT'])), H).serve_forever()\n")
    result = runner.run([{"name": "main.py", "content": code}])
    assert result["mode"] == "server" and result["url"].startswith("http://127.0.0.1:")
    assert urllib.request.urlopen(result["url"], timeout=5).read() == b"hello server"
    assert runner.server_log(result["run_id"])["running"]
    assert runner.stop(result["run_id"])
    assert not runner.server_log(result["run_id"])["running"]


def test_server_that_crashes_reports_why(runner):
    code = "import http.server\nraise SystemExit('boom: no config')\nhttp.server.HTTPServer(('', 8000), None).serve_forever()\n"
    result = runner.run([{"name": "main.py", "content": code}])
    assert result["mode"] == "run" and "boom" in result["stderr"] and "stopped before" in result["hint"]


def test_readme_for_projects():
    text = readme_for("dashboard", [{"name": "main.py", "content": "import streamlit as st\nimport pandas"}])
    assert "streamlit run main.py" in text and "pip install pandas streamlit" in text
    page = readme_for("site", [{"name": "index.html", "content": "<p>"}, {"name": "style.css", "content": ""}])
    assert "Open `index.html`" in page and "`style.css`" in page
    java = readme_for("calc", [{"name": "Main.java", "content": "public class Main {}"}])
    assert "javac" in java and "java Main" in java


def test_missing_languages_offer_an_install(runner, monkeypatch):
    monkeypatch.setattr(runner, "toolchain_ready", lambda language: False)
    result = runner.run([{"name": "main.go", "content": "package main\nfunc main(){}"}])
    assert result["mode"] == "needs" and result["toolchain"]["winget"] == TOOLCHAINS["go"]["winget"]
    result = runner.run([{"name": "main.c", "content": "int main(){return 0;}"}])
    assert result["toolchain"]["language"] == "c"


def test_go_imports():
    code = 'package main\nimport (\n"fmt"\n"github.com/gin-gonic/gin/binding"\n"golang.org/x/text/language"\n)\n'
    assert go_imports({"main.go": code}) == {"github.com/gin-gonic/gin", "golang.org/x/text"}


def test_skill_library_and_design_systems():
    if not skills.library():
        pytest.skip("skill repositories are not downloaded")
    guide, used = skills.coding_guide("create a landing page for a coffee shop with html css js")
    assert "frontend-design" in used and any("Bakery/Cafe" in u for u in used)
    assert "#" in guide and "Design system" in guide
    assert "systematic-debugging" in skills.coding_guide("fix this python error KeyError")[1]
    assert "test-driven-development" in skills.coding_guide("write unit tests for a stack class")[1]
    ds = skills.design_system("website for a law firm")
    assert ds["product"] == "Legal Services" and ds["heading_font"] not in skills.BLAND_FONTS


def test_skill_digest_is_short():
    lib = skills.library()
    if not lib:
        pytest.skip("skill repositories are not downloaded")
    for skill in lib[:20]:
        assert len(skill.digest(1500)) <= 1500


def test_slide_layouts_parse_and_build():
    outline = creator.parse_outline(json.dumps({"title": "Solar energy", "slides": [
        {"layout": "stat", "title": "Cheap power", "stat": "90%", "stat_label": "price drop", "bullets": ["a fact"]},
        {"layout": "compare", "title": "Two kinds", "left_title": "Roof", "left": ["a"], "right_title": "Farm", "right": ["b"]},
        {"layout": "steps", "title": "How", "steps": ["one", "two", "three"]},
        {"layout": "quote", "title": "Quote", "quote": "", "bullets": ["no quote, so bullets"]},
        {"layout": "chart", "title": "Unknown layout", "bullets": ["x"]},
        {"title": "Takeaways", "bullets": ["y"]}]}))
    layouts = [s["layout"] for s in outline["slides"]]
    assert layouts == ["stat", "compare", "steps", "bullets", "bullets", "bullets"]
    data = creator.build_pptx(outline, ["https://example.org"], None, {}, creator.deck_theme("solar energy"))
    from pptx import Presentation
    deck = Presentation(io.BytesIO(data))
    assert len(deck.slides) == 1 + 1 + 6 + 1          # title, agenda, slides, sources
    text = " ".join(sh.text_frame.text for sh in deck.slides[2].shapes if sh.has_text_frame)
    assert "90%" in text


def test_deck_theme_contrast():
    for topic in ("solar energy", "heart health", "machine learning", "history of rome"):
        t = creator.deck_theme(topic)
        assert creator._luma(t["dark"]) < 0.3 and creator._luma(t["paper"]) > 0.85
        assert creator._luma(t["ink"]) < 0.3


def test_picture_prompt_enhancement():
    assert "digital illustration" in creator.enhance_prompt("a cat flying")
    assert "digital illustration" not in creator.enhance_prompt("a realistic photo of a cat")
    with pytest.raises(creator.CreateError):
        creator.ImageMaker().make("nude photo of a celebrity")
