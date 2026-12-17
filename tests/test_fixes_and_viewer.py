"""Cut-off and looping code answers, which files an answer runs, and the viewer for made files."""
import shutil
import subprocess
from pathlib import Path

import pytest

from wesla import creator, viewer
from wesla.codegen import repair
from wesla.llm import repeating

ROOT = Path(__file__).resolve().parent.parent


def test_repeating_lines_are_spotted():
    line = '<script src="https://unpkg.com/@emotion/babel-plugin@11/dist/babel.js"></script>\n'
    assert repeating("<html>\n" + line * 6)
    assert not repeating("<html>\n" + line * 3)
    assert not repeating("</div>\n" * 10)                 # short closing tags repeat in real code
    assert repeating("a = compute(1)\nb = other(2)\n" * 6)


def test_repair_cuts_loops_and_closes_code():
    text, notes = repair("Page:\n```html index.html\n<html>\n" + '<script src="https://cdn.example/x.js"></script>\n' * 30 + "<scr")
    assert text.count("cdn.example") == 1 and text.endswith("```") and len(notes) == 2
    fine = "```js\nfor (;;) {}\n</div>\n</div>\n</div>\n</div>\n```"
    assert repair(fine) == (fine, [])


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js not installed")
def test_answers_only_use_their_own_project():
    out = subprocess.run(["node", str(ROOT / "tests/project_files_check.js"), str(ROOT / "wesla/web/runner.js")],
                         capture_output=True, text=True, timeout=30).stdout
    lines = {}
    for line in out.strip().splitlines():
        key, _, value = line.partition(": ") if ": " in line else line.partition(" [")
        lines[key] = value if ": " in line else "[" + value
    assert lines["react after python"] == '["index.html(cut)"]'          # not the earlier Python files
    assert lines["css edit after page"] == '["style.css","index.html","script.js"]'
    assert lines["css edit after python+page"] == '["style.css","index.html","script.js"]'
    assert lines["python edit keeps utils"] == '["main.py","utils.py"]'
    assert lines["page after python"] == '["index.html","style.css","script.js"]'
    assert lines["no code"] == "[]"
    assert '["","shell"]' in lines["py blocks"]                             # "streamlit run app.py" is a command


OUTLINE = {"title": "Photosynthesis", "subtitle": "How plants make food",
           "sections": [{"heading": "Introduction", "paragraphs": ["Plants make sugar from light."], "bullets": ["Chlorophyll"]}],
           "slides": [{"title": "Light", "bullets": ["Plants need light"]}],
           "columns": ["Month", "Sales (units)"], "rows": [["Jan", 10], ["Feb", 12]]}


def test_pdf_pages_are_drawn_and_kept(tmp_path):
    f = tmp_path / "doc.pdf"
    f.write_bytes(creator.build_pdf(OUTLINE))
    shown = viewer.preview(f)
    assert shown["kind"] == "pages" and shown["pages"] == ["page-1.png"]
    assert viewer.page_path(f, "page-1.png").stat().st_size > 1000
    with pytest.raises(FileNotFoundError):
        viewer.page_path(f, "../doc.pdf")


def test_sheets_show_as_tables(tmp_path):
    f = tmp_path / "sheet.xlsx"
    f.write_bytes(creator.build_xlsx(OUTLINE))
    shown = viewer.preview(f)
    assert shown["kind"] == "sheets" and shown["sheets"][0]["rows"][:2] == [["Month", "Sales (units)"], ["Jan", "10"]]


def test_slides_fall_back_to_text_without_office(tmp_path, monkeypatch):
    monkeypatch.setattr(viewer, "_office_pdf", lambda s, o: False)
    monkeypatch.setattr(viewer, "_libreoffice_pdf", lambda s, o: False)
    f = tmp_path / "deck.pptx"
    f.write_bytes(creator.build_pptx(creator.parse_outline(__import__("json").dumps(OUTLINE))))
    shown = viewer.preview(f)
    assert shown["kind"] == "text" and any("Light" in s["title"] for s in shown["sections"])


def test_other_files_are_refused(tmp_path):
    f = tmp_path / "a.png"
    f.write_bytes(b"x")
    with pytest.raises(viewer.PreviewError):
        viewer.preview(f)


# ---------- live programs, more languages, packages ----------
import time

from wesla import packages as pkgs
from wesla.runner import CodeRunner, git_bash, requirement_names


@pytest.fixture()
def runner(tmp_path):
    # share the real runner's Python environment, so no packages are installed again
    r = CodeRunner(tmp_path / "runner")
    real = ROOT / "data" / "runner" / "python-env"
    if real.exists():
        r.python_env = real
    yield r
    r.stop_all()


def _wait(runner, run_id, seconds=10):
    end = time.time() + seconds
    while runner.live_status(run_id)["running"] and time.time() < end:
        time.sleep(0.1)
    return runner.live_status(run_id)


def test_a_program_that_asks_for_input_runs_live(runner):
    code = 'name = input("Your name: ")\nage = int(input("Age: "))\nprint(f"Hi {name}, next year {age + 1}")\n'
    first = runner.run([{"name": "main.py", "content": code}], live=True)
    assert first["mode"] == "live" and first["chunks"] == [["out", "Your name: "]]
    runner.live_input(first["run_id"], "Asha")
    end = time.time() + 10                     # wait for the next question, however busy the computer is
    while "Age: " not in "".join(t for _, t in runner.live_status(first["run_id"])["chunks"]) and time.time() < end:
        time.sleep(0.05)
    runner.live_input(first["run_id"], "20")
    result = _wait(runner, first["run_id"])["result"]
    assert result["exit_code"] == 0 and "Hi Asha, next year 21" in result["stdout"]
    assert [c[0] for c in result["transcript"]][:4] == ["out", "in", "out", "in"]


def test_quick_programs_finish_without_live_mode(runner):
    result = runner.run([{"name": "main.py", "content": "print('hi')"}], live=True)
    assert result["mode"] == "run" and result["stdout"] == "hi\n" and result["transcript"]


def test_stop_and_end_input(runner):
    stopped = runner.run([{"name": "main.py", "content": "input('x? ')"}], live=True)
    runner.stop(stopped["run_id"])
    assert _wait(runner, stopped["run_id"])["result"]["stopped"] is True
    reader = runner.run([{"name": "main.py", "content": "import sys\nprint(len(sys.stdin.read().split()))"}], live=True)
    runner.live_input(reader["run_id"], "a b c")
    runner.live_input(reader["run_id"], end=True)
    assert _wait(runner, reader["run_id"])["result"]["stdout"].strip() == "3"


def test_endless_loops_are_stopped(runner, monkeypatch):
    import wesla.runner as R
    monkeypatch.setattr(R, "LIVE_CPU_S", 2)
    loop = runner.run([{"name": "main.py", "content": "while True: pass"}], live=True)
    result = _wait(runner, loop["run_id"], 20)["result"]
    assert result["timed_out"] and "endless loop" in result["hint"]


def test_sql_runs_on_sqlite(runner):
    sql = ("CREATE TABLE s (id INT PRIMARY KEY AUTO_INCREMENT, name VARCHAR(20), marks INT) ENGINE=InnoDB;\n"
           "INSERT INTO s (name, marks) VALUES ('Asha', 91), ('Ravi', 78);\nSELECT name FROM s WHERE marks > 80")
    result = runner.run([{"name": "main.sql", "content": sql}])
    assert result["exit_code"] == 0 and "| Asha |" in result["stdout"] and "(1 row)" in result["stdout"]
    bad = runner.run([{"name": "main.sql", "content": "SELECT * FROM missing;"}])
    assert bad["exit_code"] == 1 and "no such table" in bad["stderr"]


@pytest.mark.skipif(not git_bash(), reason="Git Bash not installed")
def test_bash_scripts_run(runner):
    result = runner.run([{"name": "hello.sh", "content": "for i in 1 2; do echo n$i; done"}])
    assert result["exit_code"] == 0 and result["stdout"].split() == ["n1", "n2"]


@pytest.mark.skipif(not shutil.which("javac"), reason="no JDK")
def test_java_prompts_show_before_input(runner):
    code = ('import java.util.Scanner;\npublic class Main { public static void main(String[] a) {\n'
            'Scanner in = new Scanner(System.in); System.out.print("Number: ");\n'
            'int n = in.nextInt(); System.out.println(n * n); } }')
    first = runner.run([{"name": "Main.java", "content": code}], live=True)
    assert first["mode"] == "live" and first["chunks"] == [["out", "Number: "]]
    runner.live_input(first["run_id"], "12")
    assert _wait(runner, first["run_id"])["result"]["stdout"].strip().endswith("144")


def test_package_needs_for_other_languages(tmp_path):
    java = {"Main.java": "package app;\nimport com.google.gson.Gson;\nimport org.json.*;\nimport java.util.List;\n"
                         "import app.util.Helper;\nimport static org.junit.Assert.assertEquals;\nclass Main { String u = \"jdbc:sqlite:x.db\"; }"}
    assert pkgs.java_missing(java, tmp_path) == ["com.google.gson", "org.json", "org.junit", "org.sqlite"]
    rust = {"main.rs": "use std::io;\nuse serde_json::Value;\nmod util;\nuse util::f;\n#[derive(Serialize)]\nstruct A;\n"
                       "fn main() { let x = rand::random::<u8>(); }", "util.rs": ""}
    assert pkgs.rust_crates(rust) == ["rand", "serde", "serde_json"]
    assert 'serde = { version = "*", features = ["derive"] }' in pkgs.cargo_toml(["serde"])
    cs = {"Program.cs": "using System;\nusing Newtonsoft.Json;\nusing Spectre.Console.Cli;\nusing MyApp.Models;\nnamespace MyApp;"}
    assert pkgs.nuget_packages(cs) == ["Newtonsoft.Json", "Spectre.Console"]
    r = {"main.R": "library(ggplot2)\nrequire('dplyr')\nlibrary(stats)\nx <- jsonlite::fromJSON('{}')\n# library(notme)"}
    assert pkgs.r_packages(r) == ["dplyr", "ggplot2", "jsonlite"]
    assert requirement_names({"requirements.txt": "flask==3.0\n# c\nnumpy>=1.2 ; python_version>'3'\n-r other.txt\n"}) == {"flask", "numpy"}


def test_unsupported_languages_say_what_runs(runner):
    from wesla.runner import RunError
    with pytest.raises(RunError, match="can't run Kotlin code yet"):
        runner.run([{"name": "Main.kt", "content": "fun main() {}"}])


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js not installed")
def test_code_words_above_a_block_are_not_file_names():
    out = subprocess.run(["node", str(ROOT / "tests/file_names_check.js"), str(ROOT / "wesla/web/runner.js")],
                         capture_output=True, text=True, timeout=30).stdout
    got = dict(line.split(" ", 1) for line in out.strip().splitlines())
    assert got["selectbox"] == '[["main.py","python"],["","shell"]]'      # "uses `st.selectbox`" is not st.select
    assert got["write"] == got["pdread"] == '[["main.py","python"]]'
    assert got["mismatch"] == '[["main.py","python"]]'                    # "Save as `index.html`" above Python
    assert got["textfence"] == '[["main.py","python"]]'
    assert got["reqs"] == '[["requirements.txt","text"]]'
    assert got["heading"] == '[["main.py","python"]]' and got["bold"] == '[["utils.py","python"]]'
    assert got["jsx"] == '[["App.js","javascript"]]' and got["infoname"] == '[["app.py","python"]]'
