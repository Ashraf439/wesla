"""WESLA can start with no console window and be stopped from its page."""
import sys
import tomllib
from pathlib import Path

from wesla import __main__ as cli

ROOT = Path(__file__).resolve().parents[1]


def test_no_console_gives_print_somewhere_to_go(monkeypatch):
    # pythonw starts programs with no stdout or stderr at all
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    cli._no_console()
    print("Starting WESLA ...")              # would fail with "NoneType has no attribute write"
    sys.stderr.write("warning\n")
    assert sys.stdout is not None and sys.stderr is not None


def test_no_console_keeps_a_real_console(monkeypatch, capsys):
    out = sys.stdout
    cli._no_console()
    assert sys.stdout is out


def test_windowless_command_is_installed():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert project["gui-scripts"]["wesla-app"] == project["scripts"]["wesla"]
    install = (ROOT / "install.ps1").read_text(encoding="utf-8")
    assert "wesla-app.exe" in install


def test_start_script_runs_without_a_window():
    start = (ROOT / "Start-WESLA.cmd").read_text(encoding="utf-8")
    assert "--hide-own-window" in start and "pause" not in start


def test_quit_is_guarded_and_on_the_page():
    source = (ROOT / "wesla" / "workspace_ui.py").read_text(encoding="utf-8")
    route = source[source.index('@app.post("/api/quit")'):]
    route = route[:route.index("return")]
    assert "from_this_page(request)" in route and "should_exit = True" in route
    page = (ROOT / "wesla" / "web" / "index.html").read_text(encoding="utf-8")
    assert 'id="quit"' in page


def test_terminal_keeps_wesla_and_its_log(monkeypatch):
    # run from a shell: the shell shares the console, so WESLA stays there and prints its log
    started = []
    monkeypatch.setattr(cli, "_console_is_own", lambda: False)
    monkeypatch.setattr(cli, "_restart_without_window", lambda argv: started.append(argv) or True)
    monkeypatch.setattr(cli, "_scan", lambda: 0)
    assert cli.main(["--hide-own-window", "scan"]) == 0
    assert started == []


def test_double_click_moves_to_the_background(monkeypatch):
    started = []
    monkeypatch.setattr(cli, "_console_is_own", lambda: True)
    monkeypatch.setattr(cli, "_restart_without_window", lambda argv: started.append(argv) or True)
    assert cli.main(["--hide-own-window", "ui"]) == 0
    assert started == [["--hide-own-window", "ui"]]


def test_shell_console_is_not_wesla_own(monkeypatch):
    import psutil

    class Proc:
        def __init__(self, pid):
            self.pid = pid

        def name(self):
            return {1: "cmd.exe", 2: "python.exe", 3: "powershell.exe"}[self.pid]

    class Kernel:
        def __init__(self, pids):
            self.pids = pids

        def GetConsoleProcessList(self, ids, size):
            for i, pid in enumerate(self.pids):
                ids[i] = pid
            return len(self.pids)

    import ctypes
    monkeypatch.setattr(psutil, "Process", Proc)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "windll", type("W", (), {"kernel32": Kernel([1, 2, 3])})(), raising=False)
    assert cli._console_is_own() is False           # typed into PowerShell
    monkeypatch.setattr(ctypes, "windll", type("W", (), {"kernel32": Kernel([1, 2])})(), raising=False)
    assert cli._console_is_own() is True            # double-clicked: only cmd and python
