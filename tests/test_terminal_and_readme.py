"""Commands from answers run in a terminal inside WESLA, programs install what they lack and run again,
and project zips explain themselves in a README."""
import json
import os
import subprocess
import time
from pathlib import Path

import pytest

from wesla import codegen
from wesla import terminal as T
from wesla.runner import (CodeRunner, install_command, missing_from_error, node_imports, project_extras, readme_for,
                          readme_install_section, toolchain_command)

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = os.name == "nt"


@pytest.fixture
def runner(tmp_path):
    return CodeRunner(tmp_path / "runner")


def _finish(term, started, timeout=90):
    deadline = time.monotonic() + timeout
    status = started
    while status.get("running") and time.monotonic() < deadline:
        time.sleep(0.2)
        status = term.status(started["id"], 0)
    status = term.status(started["id"], 0)
    return status, "".join(text for stream, text in status["chunks"] if stream != "in")


# ---------- which shell, which commands ----------
@pytest.mark.skipif(not WINDOWS, reason="PowerShell and Command Prompt are Windows shells")
@pytest.mark.parametrize("command,tag,shell", [
    ("pip install flask", "", "powershell"),
    ("Get-Process | Sort-Object CPU -Descending | Select-Object -First 5", "", "powershell"),
    ("$env:PATH -split ';'", "bash", "powershell"),
    ("systeminfo", "cmd", "cmd"),
    ("dir /s *.py", "", "cmd"),
    ("echo %USERNAME%", "", "cmd"),
    ("for %i in (*.txt) do type %i", "", "cmd"),
    ("npm install && node app.js", "bash", "cmd"),
    ("ipconfig /all", "", "powershell"),
])
def test_the_shell_commands_are_written_for(command, tag, shell):
    assert T.detect_shell(command, tag) == shell


def test_prompts_and_example_output_are_left_out():
    assert T.command_lines("$ pip install flask\nCollecting flask\n$ python app.py\n") == ["pip install flask", "python app.py"]
    assert T.command_lines("PS C:\\Users\\me> Get-Date\n\nC:\\>dir") == ["Get-Date", "dir"]
    assert T.command_lines("\nnpm install express pug\nnode app.js\n") == ["npm install express pug", "node app.js"]


def test_risky_commands_ask_first():
    assert T.risks("Remove-Item -Recurse -Force C:\\temp") == ["deletes files and folders"]
    assert T.risks("irm https://example.com/install.ps1 | iex") == ["downloads a script from the internet and runs it"]
    assert T.risks("shutdown /s /t 0") and T.risks("rm -rf build") and T.risks("del /s /q *.log") and T.risks("format D:")
    for safe in ("pip install flask", "npm install express pug", "Get-ChildItem -Recurse", "systeminfo", "winget install Git.Git"):
        assert T.risks(safe) == [], safe


def test_setup_steps_the_code_folder_makes_unneeded(tmp_path):
    lines, notes = T.prepare(["mkdir my-app && cd my-app && npm init -y && npm install express pug", "python -m venv venv",
                              "venv\\Scripts\\activate", "pip install --user flask", "cd missing", "npm install"],
                             tmp_path, json.dumps({"dependencies": {"express": "^4.19.2", "pug": "^3.0.3"}}))
    assert lines == ["mkdir my-app && cd my-app && npm install express pug", "pip install flask",
                     'npm install "express@^4.19.2" "pug@^3.0.3"']
    assert len(notes) == 6 and any("npm init" in n for n in notes) and any("--user" in n for n in notes)


def test_scripts_for_each_shell():
    _, cmd = T.script(["for %f in (*.py) do echo %f", "# a note", "echo %PATH%"], "cmd")
    assert "for %%f in (*.py) do echo %%f" in cmd and "# a note" not in cmd and cmd.startswith("@echo off\r\nchcp 65001")
    _, ps = T.script(["npm install && node app.js"], "powershell", ps7=False)
    assert "npm install; if ($?) { node app.js }" in ps and "exit $LASTEXITCODE" in ps


# ---------- running them ----------
@pytest.mark.skipif(not WINDOWS, reason="PowerShell and Command Prompt are Windows shells")
def test_commands_run_live_in_the_right_shell(runner):
    term = T.Terminal(runner)
    started = term.start("Write-Output ('sum=' + (2 + 3))\n$PSVersionTable.PSVersion.Major")
    status, output = _finish(term, started)
    assert started["shell"] == "powershell" and status["exit_code"] == 0 and "sum=5" in output
    started = term.start("echo %OS%", tag="cmd")
    status, output = _finish(term, started)
    assert started["label"] == "Command Prompt" and "Windows_NT" in output
    status, output = _finish(term, term.start("not-a-real-command-xyz"))
    assert status["exit_code"] != 0 and "not-a-real-command-xyz" in output


@pytest.mark.skipif(not WINDOWS, reason="PowerShell is a Windows shell")
def test_commands_use_the_code_runners_python_and_the_answers_files(runner):
    term = T.Terminal(runner)
    files = [{"name": "notes.txt", "content": "hello from the answer"}]
    started = term.start('python -c "import sys; print(sys.prefix)"\npython3 --version\nGet-Content notes.txt', files=files)
    status, output = _finish(term, started)
    assert status["exit_code"] == 0, output
    assert str(runner.python_env) in output and "Python 3" in output and "hello from the answer" in output


@pytest.mark.skipif(not WINDOWS, reason="PowerShell is a Windows shell")
def test_a_command_can_ask_a_question(runner):
    term = T.Terminal(runner)
    started = term.start("$name = Read-Host 'Your name'\nWrite-Output \"Hello $name\"")
    time.sleep(1.0)
    assert term.send(started["id"], "Ada")
    status, output = _finish(term, started)
    assert "Hello Ada" in output


def test_risky_commands_wait_for_a_yes(runner):
    term = T.Terminal(runner)
    asked = term.start("Remove-Item -Recurse C:\\no-such-folder-wesla")
    assert asked["confirm"] == ["deletes files and folders"] and "id" not in asked


# ---------- programs that lack packages ----------
def test_install_commands_people_type():
    assert install_command("python", ["flask", "requests"]) == "pip install flask requests"
    assert install_command("javascript", ["express", "pug"]) == "npm install express pug"
    assert install_command("java", ["org.json"]) is None
    assert "install.packages(c('ggplot2'), repos" in install_command("r", ["ggplot2"])
    if WINDOWS:
        assert toolchain_command("go").startswith("winget install --id GoLang.Go --exact")


def test_errors_that_name_a_missing_package():
    assert missing_from_error("python", "ModuleNotFoundError: No module named 'cv2'\nNo module named 'os'") == ["opencv-python"]
    assert missing_from_error("javascript", "Error: Cannot find module 'express'\nCannot find module './local'") == ["express"]
    assert missing_from_error("typescript", "Cannot find package '@scope/pkg' imported from x") == ["@scope/pkg"]


def test_a_program_offers_the_command_that_installs_what_it_needs(runner):
    result = runner.run([{"name": "main.py", "content": "import not_a_real_package_wesla\n"}])
    assert result["mode"] == "needs" and result["command"] == "pip install not_a_real_package_wesla"
    late = runner.run([{"name": "main.py", "content": "import importlib\nimportlib.import_module('not_a_real_package_wesla')\n"}])
    assert late["mode"] == "run" and late["needs"] == ["not_a_real_package_wesla"]
    assert late["command"] == "pip install not_a_real_package_wesla"


def test_express_view_engines_are_packages_too():
    sources = {"app.js": "const express = require('express');\napp.set('view engine', 'pug');", "views/a.ejs": "<%= x %>"}
    assert node_imports(sources, set()) == {"express", "pug", "ejs"}


# ---------- project zips ----------
EXPRESS = [{"name": "app.js", "content": "// Greets visitors on a page made with Pug\nconst express = require('express');\n"
                                          "const app = express();\napp.set('view engine', 'pug');\n"
                                          "app.get('/', (q, r) => r.render('index'));\napp.listen(process.env.PORT || 3000);\n"},
           {"name": "views/index.pug", "content": "h1 Hello"}]


def test_project_zips_get_their_package_list():
    extra = project_extras("pug express", EXPRESS, set(), {"express": "4.21.2"})
    data = json.loads(extra[0]["content"])
    assert extra[0]["name"] == "package.json" and data["dependencies"] == {"express": "^4.21.2", "pug": "latest"}
    assert data["scripts"]["start"] == "node app.js"
    python = project_extras("x", [{"name": "main.py", "content": "import requests\nimport pandas as pd"}])
    assert python == [{"name": "requirements.txt", "content": "pandas\nrequests\n"}]
    assert project_extras("x", [{"name": "main.py", "content": "print(1)"}]) == []


def test_readme_says_what_the_project_is_needs_and_how_to_install_and_run_it():
    files = EXPRESS + project_extras("pug express", EXPRESS, set())
    text = readme_for("pug-express", files, set(), overview="An Express app that greets you on a Pug page.",
                      request="give me a pug and express combination js program")
    for part in ("# Pug Express", "An Express app that greets you", "## What it is", "Node.js web server built with express and pug",
                 "give me a pug and express combination", "| `app.js` | The program: start here. Greets visitors",
                 "views/index.pug", "## What you need", "https://nodejs.org/", "`express`, `pug`", "## Install the packages",
                 "npm install", "npm install express pug", "## Run it", "node app.js", "http://localhost:3000"):
        assert part in text, part
    py = readme_for("todo", [{"name": "main.py", "content": '"""A to-do list for the terminal."""\nimport rich\nx = input("Task: ")'}])
    assert "A to-do list for the terminal." in py and "asks for input" in py and "pip install rich" in py
    assert ".venv\\Scripts\\Activate.ps1" in py and "source .venv/bin/activate" in py and "python main.py" in py


def test_a_readme_the_answer_wrote_gets_the_install_commands_it_lacks():
    files = [{"name": "main.py", "content": "import flask"}]
    assert "pip install flask" in readme_install_section("# App\n\nRun python main.py.", files)
    kept = "# App\n\nInstall with pip install flask, then run it."
    assert readme_install_section(kept, files) == kept


# ---------- how WESLA writes commands ----------
def test_answers_are_asked_for_runnable_command_blocks():
    tag = "powershell" if WINDOWS else "bash"
    prompt = codegen.system_prompt()
    assert f"tagged ```{tag}" in prompt and "{shell}" not in prompt and "npm install express pug" in prompt
    assert codegen.wants_commands("how to check my system performance through cmd")
    assert codegen.wants_commands("give me the command to see my ip address")
    assert not codegen.wants_commands("what is the capital of france")
    assert f"```{tag}" in codegen.command_rules()


def test_command_blocks_in_the_page():
    out = subprocess.run(["node", str(ROOT / "tests/command_blocks_check.js"), str(ROOT / "wesla/web/runner.js")],
                         capture_output=True, text=True, timeout=60)
    data = json.loads(out.stdout)
    assert data["runnable"] == [True, False, False, True, True, True, False, True, False]
    assert data["lines"] == ["pip install flask", "python app.py"]
    assert data["programs"] == ["app.js", "", "app.js", "", "", "Main.java", "index.html"]


EXPRESS_APP = ("const express = require('express');\nconst bodyParser = require('body-parser');\nconst app = express();\n"
               "app.use(express.static('public'));\napp.listen(3000);\n")


def test_a_server_runs_the_project_not_its_page():
    from wesla.runner import CodeRunner
    assert CodeRunner.entry_for(None, {"index.html": "<h1>x</h1>", "style.css": "", "app.js": EXPRESS_APP}) == ("app.js", "javascript")
    flask = "from flask import Flask\napp = Flask(__name__)\napp.run()"
    assert CodeRunner.entry_for(None, {"templates/index.html": "<p>", "app.py": flask}) == ("app.py", "python")
    # a page with its own browser script is still a page
    page = {"index.html": "<h1>x</h1>", "script.js": "document.body.addEventListener('click', f)"}
    assert CodeRunner.entry_for(None, page) == ("index.html", "html")


def test_readme_of_a_server_with_a_page_lists_its_packages():
    from wesla.runner import readme_for
    files = [{"name": "index.html", "content": "<h1>x</h1>"}, {"name": "views/index.pug", "content": "h1 Hi"},
             {"name": "style.css", "content": ""}, {"name": "app.js", "content": EXPRESS_APP}]
    text = readme_for("pug-express", files, request="give me a pug and express js program")
    assert "A Node.js web server built with express" in text
    assert "`body-parser`, `express`" in text and "npm install body-parser express" in text
    assert "node app.js" in text and "http://localhost:3000" in text
    assert "A page the program sends to the browser." in text and "A page template" in text
    assert "nothing to install" not in text
