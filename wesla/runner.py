"""Run code from a chat answer on this computer: Python, JavaScript/TypeScript, Java, C, C++, C#, Go, Rust, PHP,
Ruby, R, Lua, Perl, Dart, SQL (SQLite), Bash scripts, and web pages.

Console programs run live: what they print shows as it comes, and the user types their input when they ask
for it, as in a terminal. A live program may wait for input as long as it likes, but may only compute for
LIVE_CPU_S seconds, so an endless loop is stopped.

Every run gets its own folder under data/runner/runs/<id>. Packages a program needs are found by
reading its imports. They are never installed on their own: the page asks the user first, then
pip or npm installs them into WESLA's own environments (data/runner/python-env and
data/runner/node_modules), never into the system Python or Node.
Programs run with a time limit, without WESLA's API keys in their environment, and their output
is capped. They still run as the user, so this is a convenience for trusted code, not a sandbox.
"""
from __future__ import annotations

import ast
import codecs
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import venv
from pathlib import Path
from uuid import uuid4

from . import packages as pkgs
from .log import get_logger

log = get_logger("runner")
RUN_TIMEOUT_S = 30
INSTALL_TIMEOUT_S = 600
MAX_OUTPUT = 100_000
MAX_FILES = 60
MAX_BYTES = 2_000_000
LIVE_CPU_S = 30           # a live program may compute this long; waiting for the user's input costs nothing
LIVE_MAX_S = 900          # and stay open this long in all
LIVE_FIRST_WAIT_S = 1.5   # a program still running after this is shown live, with a line to type its input
MAX_LIVE = 3
# small files runs use: unbuffered output for C/C++, Ruby and Perl, readline() for R, the SQL runner
HELPERS = Path(__file__).resolve().parent / "runner_helpers"

EXTENSIONS = {
    "python": ".py", "javascript": ".js", "typescript": ".ts", "java": ".java", "html": ".html",
    "css": ".css", "csharp": ".cs", "json": ".json", "markdown": ".md", "text": ".txt",
}
ALIASES = {"py": "python", "python3": "python", "js": "javascript", "node": "javascript", "jsx": "javascript",
           "mjs": "javascript", "ts": "typescript", "htm": "html", "cs": "csharp", "c#": "csharp", "md": "markdown",
           "txt": "text", "sh": "text", "bash": "text", "shell": "text", "plaintext": "text"}
RUNNABLE = {"python", "javascript", "typescript", "java", "html", "csharp", "c", "cpp", "go", "rust", "php", "ruby",
            "r", "lua", "perl", "dart", "sql", "shell"}
# languages WESLA can install for you with winget (after you click Install): what, which package, and how big
TOOLCHAINS = {
    "c": dict(name="the GCC compiler (WinLibs)", winget="BrechtSanders.WinLibs.POSIX.UCRT", tool="gcc", size="about 280 MB"),
    "cpp": dict(name="the GCC compiler (WinLibs)", winget="BrechtSanders.WinLibs.POSIX.UCRT", tool="g++", size="about 280 MB"),
    "go": dict(name="Go", winget="GoLang.Go", tool="go", size="about 300 MB"),
    "rust": dict(name="Rust", winget="Rustlang.Rustup", tool="rustc", size="about 700 MB"),
    "csharp": dict(name="the .NET 9 SDK", winget="Microsoft.DotNet.SDK.9", tool="dotnet", size="about 800 MB"),
    "php": dict(name="PHP 8.4", winget="PHP.PHP.8.4", tool="php", size="about 40 MB"),
    "ruby": dict(name="Ruby 3.4", winget="RubyInstallerTeam.Ruby.3.4", tool="ruby", size="about 150 MB"),
    "r": dict(name="R", winget="RProject.R", tool="Rscript", size="about 90 MB"),
    "lua": dict(name="Lua 5.4", winget="DEVCOM.Lua", tool="lua", size="about 2 MB"),
    "perl": dict(name="Strawberry Perl", winget="StrawberryPerl.StrawberryPerl", tool="perl", size="about 200 MB"),
    "dart": dict(name="the Dart SDK", winget="Google.DartSDK", tool="dart", size="about 250 MB"),
}
UNSUPPORTED = ("WESLA can't run {language} code yet. It runs Python, JavaScript, TypeScript, Java, C, C++, C#, Go, Rust, "
               "PHP, Ruby, R, Lua, Perl, Dart, SQL, Bash scripts and web pages.")
# where winget and the installers put these tools, for a server started before they were installed
TOOL_DIRS = [r"%LOCALAPPDATA%\Microsoft\WinGet\Links", r"%ProgramFiles%\Go\bin", r"%USERPROFILE%\.cargo\bin",
             r"%ProgramFiles%\dotnet", r"C:\Ruby34-x64\bin", r"%LOCALAPPDATA%\Programs\Ruby34-x64\bin",
             r"%ProgramFiles%\R\R-*\bin", r"%ProgramFiles%\Lua\bin", r"%ProgramFiles%\Lua\*\bin", r"C:\Strawberry\perl\bin",
             r"%LOCALAPPDATA%\Microsoft\WinGet\Packages\Google.DartSDK*\dart-sdk\bin"]


def find_tool(name: str) -> str | None:
    """A program on PATH, on the PATH saved in the registry (it changes after an install), or in a known folder."""
    found = shutil.which(name)
    if found or os.name != "nt":
        return found
    folders = []
    for d in map(os.path.expandvars, TOOL_DIRS):
        folders += sorted(glob.glob(d), reverse=True) if "*" in d else [d]
    try:
        import winreg
        for root, key in ((winreg.HKEY_CURRENT_USER, "Environment"),
                          (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment")):
            with winreg.OpenKey(root, key) as k:
                folders += [os.path.expandvars(d) for d in winreg.QueryValueEx(k, "Path")[0].split(";") if d]
    except OSError:
        pass
    found = shutil.which(name, path=os.pathsep.join(folders))
    if not found:                                  # WinLibs from winget: the packages folder holds mingw64\bin
        packages = Path(os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Packages"))
        for exe in sorted(packages.glob(f"BrechtSanders.WinLibs*/mingw64/bin/{name}.exe")) if packages.exists() else []:
            return str(exe)
    return found


def git_bash() -> str | None:
    """Git's bash (not Windows' bash.exe, which starts WSL)."""
    if os.name != "nt":
        return shutil.which("bash")
    for path in (r"%ProgramFiles%\Git\bin\bash.exe", r"%ProgramFiles(x86)%\Git\bin\bash.exe",
                 r"%LOCALAPPDATA%\Programs\Git\bin\bash.exe"):
        if os.path.exists(os.path.expandvars(path)):
            return os.path.expandvars(path)
    found = shutil.which("bash")
    return found if found and "system32" not in found.lower() else None


def requirement_names(sources: dict[str, str]) -> set[str]:
    """Package names from a requirements.txt among the files."""
    names = set()
    for name, text in sources.items():
        if Path(name).name.lower() != "requirements.txt":
            continue
        for line in text.splitlines():
            line = line.split("#")[0].strip()
            m = re.match(r"([A-Za-z0-9][A-Za-z0-9._-]*)", line)
            if m and not line.startswith(("-", "http:", "https:", "git+")):
                names.add(m[1])
    return names


def go_imports(sources: dict[str, str]) -> set[str]:
    """Go module paths a program imports that are not in the standard library (they have a dot: github.com/...)."""
    found = set()
    for name, code in sources.items():
        if not name.endswith(".go"):
            continue
        for block in re.findall(r"^import\s*\((.*?)\)|^import\s+(?:\w+\s+)?(\"[^\"]+\")", code, re.M | re.S):
            for path in re.findall(r"\"([^\"]+)\"", " ".join(block)):
                first = path.split("/")[0]
                if "." in first:
                    found.add("/".join(path.split("/")[:3]) if first in {"github.com", "gitlab.com", "golang.org"} else path)
    return found
NOT_INSTALLED = {
    "c": "C needs a compiler. Install one with: winget install BrechtSanders.WinLibs.POSIX.UCRT",
    "cpp": "C++ needs a compiler. Install one with: winget install BrechtSanders.WinLibs.POSIX.UCRT",
    "go": "Go isn't installed. Install it with: winget install GoLang.Go",
    "rust": "Rust isn't installed. Install it with: winget install Rustlang.Rustup",
    "csharp": "C# needs the .NET SDK (only the runtime is installed). Install it with: winget install Microsoft.DotNet.SDK.9",
    "php": "PHP isn't installed. Install it with: winget install PHP.PHP.8.4",
    "ruby": "Ruby isn't installed. Install it with: winget install RubyInstallerTeam.Ruby.3.4",
    "r": "R isn't installed. Install it with: winget install RProject.R",
    "lua": "Lua isn't installed. Install it with: winget install DEVCOM.Lua",
    "perl": "Perl isn't installed. Install it with: winget install StrawberryPerl.StrawberryPerl",
    "dart": "Dart isn't installed. Install it with: winget install Google.DartSDK",
}
RUBY_STDLIB = set("json set date time csv yaml fileutils securerandom digest open-uri net/http uri socket "
                  "benchmark pp optparse erb logger stringio tempfile timeout thread English bigdecimal matrix "
                  "prime io/console readline pathname ostruct forwardable singleton observer".split())
# import name -> pip package name, where they differ
PIP_NAMES = {
    "cv2": "opencv-python", "PIL": "pillow", "sklearn": "scikit-learn", "bs4": "beautifulsoup4", "yaml": "pyyaml",
    "dateutil": "python-dateutil", "dotenv": "python-dotenv", "docx": "python-docx", "pptx": "python-pptx",
    "fitz": "pymupdf", "serial": "pyserial", "Crypto": "pycryptodome", "skimage": "scikit-image", "attr": "attrs",
    "google.generativeai": "google-generativeai", "jwt": "pyjwt", "magic": "python-magic", "telegram": "python-telegram-bot",
    "discord": "discord.py", "OpenGL": "PyOpenGL", "win32api": "pywin32", "win32con": "pywin32", "MySQLdb": "mysqlclient",
}
PACKAGE_NAME = re.compile(r"^(?:@[a-z0-9][\w.-]*/)?[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
SECRET_ENV = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|AUTH", re.I)
_SITECUSTOMIZE = '''
import os
os.environ["MPLBACKEND"] = "module://wesla_backend"
'''
# matplotlib backend for runs: plt.show() saves each chart as figure_N.png, which the panel shows
_BACKEND = '''
import atexit
from matplotlib._pylab_helpers import Gcf
from matplotlib.backend_bases import FigureManagerBase as FigureManager
from matplotlib.backends.backend_agg import FigureCanvasAgg as FigureCanvas
_count = 0
def show(*args, **kwargs):
    global _count
    for manager in Gcf.get_all_fig_managers():
        _count += 1
        manager.canvas.figure.savefig(f"figure_{_count}.png", dpi=110, bbox_inches="tight")
    Gcf.destroy_all()
atexit.register(show)      # charts drawn but never shown are saved too
'''



class RunError(ValueError):
    pass


# "No module named 'flask'", "Cannot find module 'express'": a package the import scan missed
_MISSING_MODULE = {
    "python": re.compile(r"ModuleNotFoundError: No module named '([\w.]+)'"),
    "javascript": re.compile(r"Cannot find (?:module|package) '((?:@[\w.-]+/)?[\w.-]+)[^']*'"),
}


def missing_from_error(language: str, text: str) -> list[str]:
    """Packages an error says are missing, as the package installer names them."""
    language = "javascript" if language == "typescript" else language
    pattern = _MISSING_MODULE.get(language)
    names = []
    for name in pattern.findall(text or "") if pattern else []:
        if language == "python":
            top = name.split(".")[0]
            if top in sys.stdlib_module_names:
                continue
            name = PIP_NAMES.get(name, PIP_NAMES.get(top, top))
        if PACKAGE_NAME.match(name) and name not in names:
            names.append(name)
    return names


def install_command(language: str, packages: list[str]) -> str | None:
    """The command a person types to install these packages, which WESLA's terminal runs in its code folder
    (pip and gem into its own environments, npm into its shared package folder), or None when the language's
    packages are fetched another way (Java jars, Go modules, crates, NuGet)."""
    packages = [p for p in packages if PACKAGE_NAME.match(p)]
    if not packages:
        return None
    if language == "python":
        return "pip install " + " ".join(packages)
    if language in {"javascript", "typescript"}:
        return "npm install " + " ".join(packages)
    if language == "ruby":
        return "gem install --no-document " + " ".join(packages)
    if language == "r":
        names = ", ".join(f"'{p}'" for p in packages)
        return f"Rscript -e \"install.packages(c({names}), repos = 'https://cloud.r-project.org')\""
    return None


def toolchain_command(language: str) -> str | None:
    chain = TOOLCHAINS.get(language)
    if not chain or os.name != "nt":
        return None
    command = f"winget install --id {chain['winget']} --exact --accept-package-agreements --accept-source-agreements"
    if language == "rust":      # the GNU toolchain brings its own linker, so Rust works without Visual Studio's build tools
        command += '\n& "$env:USERPROFILE\\.cargo\\bin\\rustup.exe" default stable-x86_64-pc-windows-gnu'
    return command


def default_shell() -> str:
    return "powershell" if os.name == "nt" else "bash"


def saved_path() -> list[str]:
    """PATH as Windows has it saved now (machine, then user): a tool installed after WESLA started is on it."""
    if os.name != "nt":
        return []
    folders = []
    try:
        import winreg
        for root, key in ((winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
                          (winreg.HKEY_CURRENT_USER, "Environment")):
            try:
                with winreg.OpenKey(root, key) as k:
                    folders += [os.path.expandvars(d) for d in winreg.QueryValueEx(k, "Path")[0].split(";") if d]
            except OSError:
                continue
    except ImportError:
        pass
    return folders


ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
SERVER_URL = re.compile(r"https?://(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1?\]):(\d{2,5})|\b(?:port|listening on|running on)\D{0,12}(\d{4,5})\b", re.I)
SERVER_START_S = 60
MAX_SERVERS = 2


def free_port() -> int:
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def port_open(port: int) -> bool:
    import socket
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


def server_kind(language: str, sources: dict[str, str], entry: str) -> str | None:
    """Programs that start a web server and keep running: they are opened as a page, not run to the end."""
    code = sources.get(entry, "")
    everything = "\n".join(sources.values())
    if language == "python":
        imports = python_imports(sources)
        if "streamlit" in imports:
            return "streamlit"
        if Path(entry).name == "manage.py" and "django" in everything.lower():
            return "django"
        if "gradio" in imports and re.search(r"\.launch\(", everything):
            return "gradio"
        if re.search(r"\bFastAPI\(", everything) and not re.search(r"uvicorn\.run\(", code):
            return "uvicorn"
        if re.search(r"\.run\(|uvicorn\.run\(|serve_forever\(|HTTPServer\(|socketserver|\.serve\(|app\.run_server\(", code):
            if re.search(r"\b(?:Flask|FastAPI|HTTPServer|Dash|Bottle|Sanic|web\.Application|socketserver)\b", everything):
                return "python-server"
    if language in {"javascript", "typescript"} and re.search(r"\.listen\(|createServer\(|Bun\.serve|Deno\.serve", everything):
        return "node-server"
    return None


def serving_file(sources: dict[str, str]) -> tuple[str, str] | None:
    """The program that serves a project's web pages (an Express, Flask or FastAPI app), if it has one."""
    for n, code in sources.items():
        language = language_of(n)
        if language in {"javascript", "typescript"} and re.search(r"\.listen\(|createServer\(|Bun\.serve|Deno\.serve", code) \
                and re.search(r"\brequire\(|^\s*import\s", code, re.M):
            return n, language
        if language == "python" and server_kind("python", sources, n) and re.search(
                r"\b(?:Flask|FastAPI|Dash|Bottle|Sanic|HTTPServer|streamlit|gradio)\b", code):
            return n, language
    return None


class Server:
    def __init__(self, process: subprocess.Popen, folder: Path):
        import threading
        self.process, self.folder, self.port, self.lines = process, folder, None, []
        self.started = time.time()
        for stream in (process.stdout, process.stderr):
            threading.Thread(target=self._read, args=(stream,), daemon=True).start()

    def _read(self, stream):
        for raw in iter(stream.readline, b""):
            line = ANSI.sub("", raw.decode("utf-8", "replace")).rstrip()
            self.lines.append(line.replace(str(self.folder) + os.sep, ""))
            del self.lines[:-400]

    def log(self) -> str:
        return "\n".join(self.lines)[-MAX_OUTPUT:]

    def running(self) -> bool:
        return self.process.poll() is None


class Live:
    """A console program the user talks to while it runs, as in a terminal: what it prints is kept as it
    comes, and what the user types is sent to it. It may wait for input as long as it likes, but may only
    compute (use the CPU) for LIVE_CPU_S seconds, and stay open LIVE_MAX_S in all."""

    def __init__(self, process: subprocess.Popen, folder: Path, meta: tuple | None, *, cpu_limit: float | None = None,
                 max_seconds: float | None = None, idle_limit: float = 120, max_output: int = MAX_OUTPUT, tidy: bool = False):
        """folder: removed from what the program prints. tidy: progress lines redrawn with \r keep only their
        last state, and the spaces tables are padded with go (for commands run as in a terminal)."""
        self.process, self.folder, self.meta = process, folder, meta
        # read when it starts (not when this was written), so the limits can be changed
        self.cpu_limit = LIVE_CPU_S if cpu_limit is None else cpu_limit
        self.max_seconds = LIVE_MAX_S if max_seconds is None else max_seconds
        self.idle_limit = idle_limit
        self.max_output, self.tidy = max_output, tidy
        self.chunks: list[list[str]] = []          # [stream, text]: "out", "err", or "in" (what the user typed)
        self.size = 0
        self.started = self.last_input = time.monotonic()
        self.ended: float | None = None
        self.timed_out = self.stopped = False
        self.final: dict | None = None
        self._lock = threading.Lock()
        self._readers = [threading.Thread(target=self._read, args=(stream, name), daemon=True)
                         for stream, name in ((process.stdout, "out"), (process.stderr, "err"))]
        for reader in self._readers:
            reader.start()
        threading.Thread(target=self._watch, daemon=True).start()

    def _add(self, stream: str, text: str) -> None:
        with self._lock:
            if self.size >= self.max_output:
                return
            if self.size + len(text) >= self.max_output:
                text = text[: self.max_output - self.size] + "\n... (the rest of the output was cut: too long)\n"
            self.size += len(text)
            self.chunks.append([stream, text])

    def _read(self, stream, name: str) -> None:
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        folder = str(self.folder) + os.sep
        pending = ""                                 # a "\r" at the end of a read may be the start of "\r\n"
        while True:
            try:
                data = stream.read(4096)            # unbuffered pipe: returns whatever has arrived
            except (OSError, ValueError):
                break
            if not data:
                break
            text = pending + decoder.decode(data)
            pending = "\r" if text.endswith("\r") else ""
            text = ANSI.sub("", text[:-1] if pending else text).replace("\r\n", "\n").replace(folder, "")
            if self.tidy:                            # "\r" redraws a line: keep one, so the page clears what came before
                text = re.sub(r"[ \t]+\n", "\n", re.sub(r"(?:[^\n\r]*\r)+(?=[^\n\r])", "\r", text))
            if text:
                self._add(name, text)

    def _watch(self) -> None:
        try:
            import psutil
            proc = psutil.Process(self.process.pid)
        except Exception:                            # without psutil: time since the user last typed
            proc = None
        while self.process.poll() is None:
            time.sleep(0.5)
            now = time.monotonic()
            busy, limit = now - self.last_input, self.idle_limit
            if proc is not None:
                try:
                    busy = sum(t.user + t.system for t in [proc.cpu_times(), *(c.cpu_times() for c in proc.children(recursive=True))])
                    limit = self.cpu_limit
                except Exception:
                    pass
            if busy > limit or now - self.started > self.max_seconds:
                self.timed_out = True
                _kill(self.process)
                break
        self.process.wait()
        self.ended = time.monotonic()

    def send(self, text: str) -> bool:
        if not self.running() or self.process.stdin.closed:
            return False
        try:
            self.process.stdin.write((text + "\n").encode("utf-8"))
            self.process.stdin.flush()
        except OSError:
            return False
        self.last_input = time.monotonic()
        self._add("in", text + "\n")
        return True

    def end_input(self) -> bool:
        """Close the program's input, like Ctrl+D / Ctrl+Z, for programs that read until the end."""
        try:
            self.process.stdin.close()
        except OSError:
            pass
        return True

    def running(self) -> bool:
        return self.process.poll() is None

    def seconds(self) -> float:
        return round((self.ended or time.monotonic()) - self.started, 2)

    def status(self, since: int = 0) -> dict:
        with self._lock:
            return dict(chunks=[list(c) for c in self.chunks[max(0, since):]], next=len(self.chunks), running=self.running())

    def result(self) -> dict:
        for reader in self._readers:
            reader.join(timeout=3)
        with self._lock:
            out = "".join(text for stream, text in self.chunks if stream == "out")
            err = "".join(text for stream, text in self.chunks if stream == "err")
        return dict(stdout=out, stderr=err, exit_code=self.process.returncode, timed_out=self.timed_out,
                    stopped=self.stopped, seconds=self.seconds())


def merged(chunks: list[list[str]]) -> list[list[str]]:
    """Back-to-back pieces of the same stream as one (a program's output can arrive in several reads)."""
    out: list[list[str]] = []
    for stream, text in chunks:
        if out and out[-1][0] == stream and stream != "in":
            out[-1][1] += text
        else:
            out.append([stream, text])
    return out


def language_of(name: str, hint: str = "") -> str:
    hint = ALIASES.get(hint.lower(), hint.lower())
    ext = Path(name).suffix.lower()
    for lang, e in EXTENSIONS.items():
        if ext == e:
            return lang
    return {".mjs": "javascript", ".cjs": "javascript", ".jsx": "javascript", ".htm": "html", ".c": "c", ".h": "c",
            ".cpp": "cpp", ".cc": "cpp", ".go": "go", ".rs": "rust", ".php": "php", ".rb": "ruby", ".r": "r", ".lua": "lua",
            ".pl": "perl", ".pm": "perl", ".dart": "dart", ".sql": "sql", ".sh": "shell", ".bash": "shell", ".kt": "kotlin",
            ".swift": "swift", ".scala": "scala", ".hs": "haskell", ".jl": "julia", ".ex": "elixir", ".exs": "elixir"
            }.get(ext, hint or "text")


def safe_path(name: str) -> str:
    """A relative path inside the run folder; no drive letters, absolute paths or '..'."""
    parts = [p for p in re.split(r"[\\/]+", name.strip()) if p and p != "."]
    if not parts or any(p == ".." or ":" in p for p in parts) or len(parts) > 8:
        raise RunError(f"Unsafe file name: {name!r}")
    return "/".join(re.sub(r"[<>\"|?*\x00-\x1f]", "_", p) for p in parts)


def _clean_env(extra: dict | None = None) -> dict:
    env = {k: v for k, v in os.environ.items() if not SECRET_ENV.search(k) and not k.startswith(("HF_", "GRADIO_"))}
    env.update(PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1", NO_COLOR="1",
               FORCE_COLOR="0", MPLBACKEND="Agg")
    env.update(extra or {})
    return env


def _kill(process: subprocess.Popen) -> None:
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    else:
        process.kill()


def _execute(command: list[str], cwd: Path, *, stdin: str = "", timeout: int = RUN_TIMEOUT_S, env=None) -> dict:
    started = time.monotonic()
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    process = subprocess.Popen(command, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               env=env or _clean_env(), creationflags=flags)
    timed_out = False
    try:
        out, err = process.communicate(stdin.encode("utf-8"), timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill(process)
        out, err = process.communicate()
    decode = lambda b: b.decode("utf-8", "replace")[-MAX_OUTPUT:]
    return dict(stdout=decode(out), stderr=decode(err), exit_code=process.returncode, timed_out=timed_out,
                seconds=round(time.monotonic() - started, 2))


def python_imports(sources: dict[str, str]) -> set[str]:
    local = {Path(n).stem for n in sources} | {Path(n).parts[0] for n in sources if len(Path(n).parts) > 1}
    found = set()
    for name, code in sources.items():
        if not name.endswith(".py"):
            continue
        try:
            tree = ast.parse(code)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                found |= {alias.name for alias in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                found.add(node.module)
    tops = set()
    for module in found:
        top = module.split(".")[0]
        if top in local or top in sys.stdlib_module_names or top == "__future__":
            continue
        tops.add(PIP_NAMES.get(module, PIP_NAMES.get(top, top)))
    return tops


_JS_IMPORT = re.compile(r"""(?:require\(\s*|import\s*\(\s*|from\s+|import\s+)['"]([^'"\s]+)['"]""")


_VIEW_ENGINES = {"pug": "pug", "jade": "pug", "ejs": "ejs", "hbs": "hbs", "handlebars": "express-handlebars",
                 "mustache": "mustache-express", "njk": "nunjucks", "nunjucks": "nunjucks", "twig": "twig"}


def node_imports(sources: dict[str, str], builtins: set[str]) -> set[str]:
    names = set()
    for name, code in sources.items():
        if name.endswith((".pug", ".ejs", ".hbs", ".njk")):           # templates Express loads by name, with no import
            names.add(_VIEW_ENGINES[Path(name).suffix[1:]])
        if not name.endswith((".js", ".mjs", ".cjs", ".ts", ".jsx")):
            continue
        for engine in re.findall(r"""['"]view engine['"]\s*,\s*['"](\w+)['"]""", code):
            names.add(_VIEW_ENGINES.get(engine.lower(), engine.lower()))
        for spec in _JS_IMPORT.findall(code):
            if spec.startswith((".", "/", "node:", "http:", "https:")):
                continue
            parts = spec.split("/")
            package = "/".join(parts[:2]) if spec.startswith("@") else parts[0]
            if package not in builtins:
                names.add(package)
    return names


class CodeRunner:
    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()
        self.runs = self.root / "runs"
        self.runs.mkdir(parents=True, exist_ok=True)
        self.python_env = self.root / "python-env"
        self._node_builtins: set[str] | None = None
        self.servers: dict[str, Server] = {}
        self.lives: dict[str, Live] = {}
        import atexit
        atexit.register(self.stop_all)

    # ---------- environments ----------
    @property
    def python(self) -> Path:
        return self.python_env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")

    def ensure_python(self) -> Path:
        if not self.python.exists():
            log.info("creating the code-runner Python environment in %s", self.python_env)
            venv.EnvBuilder(with_pip=True, clear=False).create(self.python_env)
        helper = self.root / "python-helpers"
        helper.mkdir(exist_ok=True)
        for name, text in (("sitecustomize.py", _SITECUSTOMIZE), ("wesla_backend.py", _BACKEND)):
            if not (helper / name).exists() or (helper / name).read_text(encoding="utf-8") != text:
                (helper / name).write_text(text, encoding="utf-8")
        return self.python

    def r_libraries(self) -> list[Path]:
        libraries = [self.root / "r-lib"]
        rscript = find_tool("Rscript")
        if rscript:
            for parent in Path(rscript).resolve().parents:
                if (parent / "library" / "base").exists():
                    libraries.append(parent / "library")
                    break
        return libraries

    def node_builtins(self) -> set[str]:
        if self._node_builtins is None:
            node = shutil.which("node")
            names = []
            if node:
                run = subprocess.run([node, "-p", "JSON.stringify(require('module').builtinModules)"],
                                     capture_output=True, timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                names = json.loads(run.stdout or b"[]")
            self._node_builtins = set(names)
        return self._node_builtins

    def uv(self) -> str | None:
        """The uv installer, set up once inside the runner environment."""
        found = self.python_env / ("Scripts/uv.exe" if os.name == "nt" else "bin/uv")
        if found.exists():
            return str(found)
        run = _execute([str(self.ensure_python()), "-m", "pip", "install", "--disable-pip-version-check", "--no-input", "uv"],
                       self.root, timeout=300)
        return str(found) if run["exit_code"] == 0 and found.exists() else None

    def installed_python(self, packages: set[str]) -> set[str]:
        if not packages or not self.python.exists():
            return set()
        script = ("import json,sys\nfrom importlib.metadata import distribution\nok=[]\n"
                  "for n in json.loads(sys.argv[1]):\n    try: distribution(n); ok.append(n)\n    except Exception: pass\n"
                  "print(json.dumps(ok))")
        run = subprocess.run([str(self.python), "-c", script, json.dumps(sorted(packages))], capture_output=True, timeout=60,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            return set(json.loads(run.stdout or b"[]"))
        except json.JSONDecodeError:
            return set()

    def node_versions(self) -> dict[str, str]:
        """Versions of the npm packages in WESLA's shared package folder."""
        versions = {}
        modules = self.root / "node_modules"
        for manifest in [*modules.glob("*/package.json"), *modules.glob("@*/*/package.json")] if modules.exists() else []:
            try:
                data = json.loads(manifest.read_text(encoding="utf-8"))
                versions[data["name"]] = data["version"]
            except (OSError, ValueError, KeyError, TypeError):
                continue
        return versions

    def installed_node(self, packages: set[str]) -> set[str]:
        return {p for p in packages if (self.root / "node_modules" / p / "package.json").exists()}

    # ---------- other languages ----------
    def toolchain_ready(self, language: str) -> bool:
        if language == "csharp":
            return self._has_dotnet_sdk()
        return bool(find_tool(TOOLCHAINS[language]["tool"]))

    def install_toolchain(self, language: str) -> dict:
        """Install a language with winget. Windows may ask you to allow it (a system install)."""
        chain = TOOLCHAINS.get(language)
        winget = shutil.which("winget")
        if not chain or not winget:
            raise RunError("winget isn't available, so WESLA can't install languages here." if chain else f"WESLA can't install {language}")
        log.info("installing toolchain %s (%s)", language, chain["winget"])
        result = _execute([winget, "install", "--id", chain["winget"], "--exact", "--silent", "--disable-interactivity",
                           "--accept-package-agreements", "--accept-source-agreements"], self.root, timeout=1800)
        if language == "rust" and find_tool("rustup"):
            # the GNU toolchain brings its own linker, so Rust works without Visual Studio's build tools
            rustup = find_tool("rustup")
            more = _execute([rustup, "default", "stable-x86_64-pc-windows-gnu"], self.root, timeout=1800)
            result["stdout"] += "\n" + more["stdout"]
            result["stderr"] += "\n" + more["stderr"]
        result["ok"] = self.toolchain_ready(language)
        if not result["ok"] and "already installed" in (result["stdout"] + result["stderr"]).lower():
            result["stderr"] += "\nwinget says it is installed, but WESLA can't find it. Restart WESLA and try again."
        return result

    def _tool_env(self, tool: str, extra: dict | None = None) -> dict:
        env = _clean_env(extra)
        env["PATH"] = str(Path(tool).resolve().parent) + os.pathsep + env.get("PATH", "")
        return env

    def _compiled(self, language: str, folder: Path, sources: dict[str, str], entry: str):
        """C, C++, Go, Rust, C#, PHP, Ruby, R, Lua, Perl and Dart: build if needed; then how to start the program."""
        tool = find_tool(TOOLCHAINS[language]["tool"])
        program = str(folder / ("program.exe" if os.name == "nt" else "program"))
        build = None
        env = self._tool_env(tool)
        if language in {"c", "cpp"}:
            units = [n for n in sources if Path(n).suffix in ({".c"} if language == "c" else {".cpp", ".cc", ".cxx"})]
            flags = ["-std=c17"] if language == "c" else ["-std=c++20"]
            build = _execute([tool, *flags, "-O2", "-Wall", "-include", str(HELPERS / "wesla_unbuffered.h"), *units,
                              "-o", program, "-lm"], folder, timeout=120, env=env)
            command = [program]
        elif language == "rust" and (crates := pkgs.rust_crates(sources)):
            # crates from crates.io: a Cargo project, sharing one build folder so each crate compiles once
            cargo = find_tool("cargo")
            if not cargo:
                raise RunError("This program uses crates, which needs Cargo. Install Rust with: winget install Rustlang.Rustup")
            home = self.root / "cargo"
            env = self._tool_env(cargo, {"CARGO_HOME": str(home), "CARGO_TARGET_DIR": str(home / "target"), "CARGO_TERM_COLOR": "never"})
            (folder / "src").mkdir(exist_ok=True)
            for name, code in sources.items():
                if name.endswith(".rs"):
                    (folder / "src" / ("main.rs" if name == entry else Path(name).name)).write_text(code, encoding="utf-8")
            (folder / "Cargo.toml").write_text(pkgs.cargo_toml(crates), encoding="utf-8")
            build = _execute([cargo, "build", "--release", "--offline", "--quiet"], folder, timeout=900, env=env)
            command = [str(home / "target" / "release" / ("program.exe" if os.name == "nt" else "program"))]
        elif language == "rust":
            build = _execute([tool, "--edition", "2021", "-O", entry, "-o", program], folder, timeout=180, env=env)
            command = [program]
        elif language == "go":
            cache = self.root / "go"
            env = self._tool_env(tool, {"GOPATH": str(cache), "GOMODCACHE": str(cache / "mod"), "GOCACHE": str(cache / "build"),
                                        "GOFLAGS": "-mod=mod", "GOPROXY": "off", "GOTOOLCHAIN": "local", "CGO_ENABLED": "0"})
            if not (folder / "go.mod").exists():
                (folder / "go.mod").write_text("module wesla/program\n\ngo 1.21\n", encoding="utf-8")
            if go_imports(sources):
                build = _execute([tool, "mod", "tidy"], folder, timeout=120, env=env)
            if not build or build["exit_code"] == 0:
                build = _execute([tool, "build", "-o", program, "."], folder, timeout=180, env=env)
            command = [program]
        elif language == "csharp":
            nuget = self.root / "nuget"
            env = self._tool_env(tool, {"DOTNET_CLI_TELEMETRY_OPTOUT": "1", "DOTNET_NOLOGO": "1",
                                        "DOTNET_SKIP_FIRST_TIME_EXPERIENCE": "1", "NUGET_PACKAGES": str(nuget)})
            if not any(n.endswith(".csproj") for n in sources):
                version = re.search(r"^(\d+)\.", subprocess.run([tool, "--version"], capture_output=True, text=True,
                                                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout or "9.")
                refs = "".join(f'<PackageReference Include="{p}" Version="{pkgs.nuget_version(nuget, p) or "*"}" />'
                               for p in pkgs.nuget_packages(sources))
                (folder / "program.csproj").write_text(
                    '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><OutputType>Exe</OutputType>'
                    f'<TargetFramework>net{version[1] if version else 9}.0</TargetFramework><ImplicitUsings>enable</ImplicitUsings>'
                    '<Nullable>disable</Nullable></PropertyGroup>' + (f"<ItemGroup>{refs}</ItemGroup>" if refs else "") +
                    '</Project>\n', encoding="utf-8")
            build = _execute([tool, "build", "-nologo", "-v", "q", "-o", "out"], folder, timeout=240, env=env)
            command = [str(folder / "out" / ("program.exe" if os.name == "nt" else "program"))]
            if not Path(command[0]).exists():
                dll = sorted((folder / "out").glob("*.dll")) if (folder / "out").exists() else []
                command = [tool, str(dll[0])] if dll else command
        elif language == "ruby":
            env = self._tool_env(tool, {"GEM_HOME": str(self.root / "gems"), "GEM_PATH": str(self.root / "gems")})
            command = [tool, "-r", str(HELPERS / "wesla_sync.rb"), entry]
        elif language == "r":
            (self.root / "r-lib").mkdir(exist_ok=True)
            env = self._tool_env(tool, {"R_LIBS_USER": str(self.root / "r-lib"), "R_PROFILE_USER": str(HELPERS / "wesla_profile.R")})
            command = [tool, entry]
        elif language == "lua":
            command = [tool, "-e", "io.stdout:setvbuf('no')", entry]
        elif language == "perl":
            command = [tool, "-I", str(HELPERS), "-Mwesla_unbuffer", entry]
        else:                                       # php, dart: run the file as it is
            command = [tool, entry]
        if build and (build["exit_code"] != 0 or build["timed_out"]):
            return None, None, build
        return command, env, build

    def missing(self, language: str, sources: dict[str, str]) -> list[str]:
        if language == "go":
            cache = self.root / "go" / "mod"
            have = lambda path: any(cache.glob(re.sub(r"[A-Z]", lambda m: "!" + m[0].lower(), path) + "@*"))
            return sorted(p for p in go_imports(sources) if not have(p))
        if language == "ruby":
            gems = {g for g in re.findall(r"^\s*require\s+['\"]([\w-]+)['\"]", "\n".join(sources.values()), re.M)}
            gems -= RUBY_STDLIB
            installed = {p.name.rsplit("-", 1)[0] for p in (self.root / "gems" / "gems").glob("*")} if (self.root / "gems" / "gems").exists() else set()
            return sorted(gems - installed)
        if language == "python":
            wanted = python_imports(sources) | requirement_names(sources)
            return sorted(wanted - self.installed_python(wanted))
        if language == "java":
            return pkgs.java_missing(sources, self.root / "java-libs")
        if language == "rust":
            return pkgs.rust_missing(pkgs.rust_crates(sources), self.root / "cargo")
        if language == "csharp":
            return [p for p in pkgs.nuget_packages(sources) if not pkgs.nuget_version(self.root / "nuget", p)]
        if language == "r":
            return pkgs.r_missing(pkgs.r_packages(sources), self.r_libraries())
        if language in {"javascript", "typescript"}:
            wanted = node_imports(sources, self.node_builtins())
            return sorted(wanted - self.installed_node(wanted))
        return []

    def install(self, language: str, packages: list[str]) -> dict:
        packages = [p.strip() for p in packages if p.strip()]
        bad = [p for p in packages if not PACKAGE_NAME.match(p)]
        if bad or not packages:
            raise RunError(f"Not a package name: {', '.join(bad) or '(none)'}")
        if language == "python":
            python = str(self.ensure_python())
            uv = self.uv()
            # uv (Astral) installs many times faster than pip, downloading in parallel; pip is the fallback
            command = ([uv, "pip", "install", "--python", python, *packages] if uv else
                       [python, "-m", "pip", "install", "--disable-pip-version-check", "--no-input",
                        "--prefer-binary", *packages])
            cwd = self.root
        elif language in {"javascript", "typescript"}:
            npm = shutil.which("npm.cmd") or shutil.which("npm")
            if not npm:
                raise RunError("npm isn't installed. Install Node.js with: winget install OpenJS.NodeJS.LTS")
            if not (self.root / "package.json").exists():
                (self.root / "package.json").write_text('{"name":"wesla-code-runner","private":true}\n', encoding="utf-8")
            command = [npm, "install", "--no-audit", "--no-fund", "--ignore-scripts", *packages]
            cwd = self.root
        elif language == "go":
            go = find_tool("go")
            if not go:
                raise RunError("Go isn't installed yet")
            cache = self.root / "go"
            fetch = cache / "fetch"
            fetch.mkdir(parents=True, exist_ok=True)
            (fetch / "go.mod").write_text("module wesla/fetch\n\ngo 1.21\n", encoding="utf-8")
            env = self._tool_env(go, {"GOPATH": str(cache), "GOMODCACHE": str(cache / "mod"), "GOCACHE": str(cache / "build"),
                                      "GOTOOLCHAIN": "local"})
            result = _execute([go, "get", *[p + "@latest" for p in packages]], fetch, timeout=INSTALL_TIMEOUT_S, env=env)
            result["ok"] = result["exit_code"] == 0 and not result["timed_out"]
            return result
        elif language == "java":
            log.info("downloading java libraries: %s", packages)
            return pkgs.java_install(packages, self.root / "java-libs")
        elif language == "rust":
            cargo = find_tool("cargo")
            if not cargo:
                raise RunError("Rust's Cargo isn't installed yet")
            home = self.root / "cargo"
            fetch = home / "fetch"
            (fetch / "src").mkdir(parents=True, exist_ok=True)
            (fetch / "src" / "main.rs").write_text("fn main() {}\n", encoding="utf-8")
            (fetch / "Cargo.toml").write_text(pkgs.cargo_toml(packages), encoding="utf-8")
            (fetch / "Cargo.lock").unlink(missing_ok=True)
            result = _execute([cargo, "fetch"], fetch, timeout=INSTALL_TIMEOUT_S,
                              env=self._tool_env(cargo, {"CARGO_HOME": str(home), "CARGO_TERM_COLOR": "never"}))
            result["ok"] = result["exit_code"] == 0 and not result["timed_out"]
            return result
        elif language == "csharp":
            dotnet = find_tool("dotnet")
            if not dotnet or not self._has_dotnet_sdk():
                raise RunError("The .NET SDK isn't installed yet")
            fetch = self.root / "nuget-fetch"
            fetch.mkdir(parents=True, exist_ok=True)
            version = re.search(r"^(\d+)\.", subprocess.run([dotnet, "--version"], capture_output=True, text=True,
                                                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout or "9.")
            refs = "".join(f'<PackageReference Include="{p}" Version="*" />' for p in packages)
            (fetch / "fetch.csproj").write_text(
                f'<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><TargetFramework>net{version[1] if version else 9}.0'
                f'</TargetFramework></PropertyGroup><ItemGroup>{refs}</ItemGroup></Project>\n', encoding="utf-8")
            result = _execute([dotnet, "restore"], fetch, timeout=INSTALL_TIMEOUT_S, env=self._tool_env(dotnet, {
                "NUGET_PACKAGES": str(self.root / "nuget"), "DOTNET_CLI_TELEMETRY_OPTOUT": "1", "DOTNET_NOLOGO": "1"}))
            result["ok"] = result["exit_code"] == 0 and not result["timed_out"]
            return result
        elif language == "r":
            rscript = find_tool("Rscript")
            if not rscript:
                raise RunError("R isn't installed yet")
            lib = self.root / "r-lib"
            lib.mkdir(parents=True, exist_ok=True)
            names = ", ".join(json.dumps(p) for p in packages)
            expr = f"install.packages(c({names}), lib = {json.dumps(lib.as_posix())}, repos = 'https://cloud.r-project.org')"
            result = _execute([rscript, "-e", expr], self.root, timeout=INSTALL_TIMEOUT_S, env=self._tool_env(rscript))
            still = pkgs.r_missing(packages, self.r_libraries())
            result["ok"] = not still and not result["timed_out"]
            if still:
                result["stderr"] += "\nNot installed: " + ", ".join(still)
            return result
        elif language == "ruby":
            gem = find_tool("gem")
            if not gem:
                raise RunError("Ruby isn't installed yet")
            command = [gem, "install", "--no-document", "--install-dir", str(self.root / "gems"), *packages]
            cwd = self.root
        else:
            raise RunError(f"{language} has no package installer here")
        log.info("installing %s packages: %s", language, packages)
        result = _execute(command, cwd, timeout=INSTALL_TIMEOUT_S, env=_clean_env({"PIP_NO_INPUT": "1"}))
        result["ok"] = result["exit_code"] == 0 and not result["timed_out"]
        return result

    # ---------- the terminal ----------
    def terminal_env(self) -> dict:
        """Commands run as in a terminal with WESLA's Python environment active, so pip, python and py use it,
        and with gem and R installing where the code runner looks. npm installs from WESLA's code folder go to
        its shared package folder by themselves (npm looks up the folders for a package.json)."""
        python = self.ensure_python()
        scripts = python.parent
        shims = self.root / "shims"
        shims.mkdir(exist_ok=True)
        if os.name == "nt":          # "python3" and "pip3" as on macOS and Linux
            for name, target in (("python3.cmd", "python.exe"), ("pip3.cmd", "pip.exe")):
                text = f'@"{scripts / target}" %*\r\n'
                if not (shims / name).exists() or (shims / name).read_text(encoding="utf-8") != text:
                    (shims / name).write_text(text, encoding="utf-8")
        if not (self.root / "package.json").exists():
            (self.root / "package.json").write_text('{"name":"wesla-code-runner","private":true}\n', encoding="utf-8")
        (self.root / "r-lib").mkdir(exist_ok=True)
        env = _clean_env({"VIRTUAL_ENV": str(self.python_env), "PIP_DISABLE_PIP_VERSION_CHECK": "1",
                          "GEM_HOME": str(self.root / "gems"), "GEM_PATH": str(self.root / "gems"),
                          "R_LIBS_USER": str(self.root / "r-lib"), "PYTHONUNBUFFERED": "1"})
        for name in ("PYTHONHOME", "PYTHONPATH", "NoDefaultCurrentDirectoryInExePath", "MPLBACKEND", "CONDA_PREFIX"):
            env.pop(name, None)
        folders, seen = [], set()
        for folder in [str(scripts), str(shims), *saved_path(), *env.get("PATH", "").split(os.pathsep)]:
            key = os.path.normcase(folder.rstrip("\\/"))
            if folder and key not in seen:
                seen.add(key)
                folders.append(folder)
        env["PATH"] = os.pathsep.join(folders)
        return env

    def project_folder(self, files: list[dict]) -> Path:
        """A folder holding the answer's files, where its commands run, so "pip install -r requirements.txt" or
        "type app.py" find them. It has no package.json, so npm installs land in the shared package folder."""
        if not files:
            folder = self.root / "workspace"
            folder.mkdir(parents=True, exist_ok=True)
            return folder
        import hashlib
        digest = hashlib.sha1(json.dumps(sorted((f["name"], f.get("content", "")) for f in files)).encode()).hexdigest()[:12]
        folder = self.root / "projects" / digest
        folder.mkdir(parents=True, exist_ok=True)
        for f in files[:MAX_FILES]:
            name = safe_path(f["name"])
            if Path(name).name.lower() in {"package.json", "package-lock.json", "yarn.lock", "pnpm-lock.yaml"}:
                continue
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            if not path.exists():
                path.write_text(f.get("content", ""), encoding="utf-8")
        os.utime(folder)
        return folder

    # ---------- running ----------
    def save(self, files: list[dict]) -> tuple[str, Path, dict[str, str]]:
        if not files or len(files) > MAX_FILES:
            raise RunError(f"Send between 1 and {MAX_FILES} files")
        if sum(len(f.get("content", "")) for f in files) > MAX_BYTES:
            raise RunError("The code is too large to run here")
        run_id = uuid4().hex
        folder = self.runs / run_id
        folder.mkdir()
        sources = {}
        for f in files:
            name = safe_path(f["name"])
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f.get("content", ""), encoding="utf-8")
            sources[name] = f.get("content", "")
        return run_id, folder, sources

    def entry_for(self, sources: dict[str, str], entry: str = "") -> tuple[str, str]:
        if entry:
            entry = safe_path(entry)
            if entry not in sources:
                raise RunError(f"{entry} is not one of the files")
            return entry, language_of(entry)
        names = list(sources)
        if any(language_of(n) == "html" for n in names):
            server = serving_file(sources)       # an Express or Flask app runs the project; its pages are its pages
            if server:
                return server
        for preferred in ("index.html", "main.py", "app.py", "index.js", "main.js", "app.js", "server.js", "Main.java", "main.ts",
                          "index.ts", "main.c", "main.cpp", "main.go", "main.rs", "Program.cs", "index.php", "main.php", "main.rb",
                          "main.R", "main.r", "main.lua", "main.pl", "main.dart"):
            for n in names:
                if n == preferred or n.endswith("/" + preferred):
                    return n, language_of(n)
        html = [n for n in names if language_of(n) == "html"]
        if html:
            return html[0], "html"
        for extra in (False, True):              # a program before a SQL file or shell script that comes with it
            for n in names:
                if language_of(n) in RUNNABLE and (language_of(n) in {"sql", "shell"}) == extra:
                    return n, language_of(n)
        for n in names:
            if language_of(n) not in {"text", "markdown", "json", "css"}:
                raise RunError(UNSUPPORTED.format(language=language_of(n).capitalize()))
        raise RunError("There is no program here to run. " + UNSUPPORTED.format(language="this").split(". ", 1)[1])

    def _launch(self, language: str, folder: Path, sources: dict[str, str], entry: str):
        """How to start the program, after building it if it needs that: (command, env, build result).
        The command is None when the build failed; the build result then says why."""
        if language == "python":
            env = _clean_env({"PYTHONPATH": str(self.root / "python-helpers"), "PYTHONUNBUFFERED": "1"})
            return [str(self.ensure_python()), "-X", "utf8", entry], env, None
        if language in {"javascript", "typescript"}:
            node = shutil.which("node")
            if not node:
                raise RunError("Node.js isn't installed. Install it with: winget install OpenJS.NodeJS.LTS")
            return [node, entry], _clean_env(), None
        if language == "java":
            return self._java(folder, sources, entry)
        if language == "sql":
            return [str(self.ensure_python()), "-X", "utf8", str(HELPERS / "wesla_sql.py"), entry], _clean_env(), None
        if language == "shell":
            bash = git_bash()
            if not bash:
                raise RunError("Shell scripts need Git Bash. Install Git with: winget install Git.Git")
            return [bash, entry], _clean_env(), None
        if language in TOOLCHAINS:
            return self._compiled(language, folder, sources, entry)
        raise RunError(UNSUPPORTED.format(language=language))

    def run(self, files: list[dict], entry: str = "", stdin: str = "", live: bool = False) -> dict:
        """Run the program. live=True: if it is still running after a moment (it waits for input, or takes
        a while), return mode "live" at once; then live_status() shows its output and live_input() types."""
        run_id, folder, sources = self.save(files)
        entry, language = self.entry_for(sources, entry)
        base = dict(run_id=run_id, entry=entry, language=language, files=sorted(sources))
        if language == "html":
            return {**base, "mode": "preview", "preview": f"/api/run/{run_id}/files/{entry}",
                    "stdout": "", "stderr": "", "exit_code": 0, "seconds": 0, "timed_out": False, "outputs": []}
        if language in TOOLCHAINS and not self.toolchain_ready(language):
            return {**base, "mode": "needs", "needs": [], "toolchain": {"language": language, **TOOLCHAINS[language],
                                                                        "command": toolchain_command(language)}}
        needs = self.missing(language, sources)
        if needs:
            return {**base, "mode": "needs", "needs": needs, "command": install_command(language, needs), "shell": default_shell()}
        if (kind := server_kind(language, sources, entry)):
            return {**base, **self.serve(run_id, folder, sources, entry, kind)}
        before = {p for p in folder.rglob("*")}
        command, env, build = self._launch(language, folder, sources, entry)
        if command is None:                         # it didn't build: the compiler's messages are the error
            result = {**build, "stderr": (build["stdout"] + "\n" + build["stderr"]).strip(), "stdout": ""}
        elif live:
            session = self._start_live(run_id, command, folder, env, (base, before, language, build["seconds"] if build else 0))
            for line in stdin.splitlines():
                session.send(line)
            deadline = time.monotonic() + LIVE_FIRST_WAIT_S
            while session.running() and time.monotonic() < deadline:
                time.sleep(0.05)
            if session.running():
                return {**base, "mode": "live", **session.status(0), "seconds": session.seconds()}
            return self.live_status(run_id, 0)["result"]
        else:
            result = _execute(command, folder, stdin=stdin, env=env)
            if build:
                result["seconds"] += build["seconds"]
        return self._finish(base, folder, before, result, language)

    def _finish(self, base: dict, folder: Path, before: set, result: dict, language: str) -> dict:
        for stream in ("stdout", "stderr"):            # show paths relative to the program's folder, without colour codes
            result[stream] = ANSI.sub("", result[stream].replace(str(folder.resolve()) + os.sep, "").replace(str(folder) + os.sep, ""))
        result["seconds"] = round(result["seconds"], 2)
        outputs = [str(p.relative_to(folder)).replace("\\", "/") for p in sorted(folder.rglob("*"))
                   if p.is_file() and p not in before and "target" not in p.parts and p.suffix.lower() in
                   {".png", ".jpg", ".jpeg", ".gif", ".svg", ".html", ".csv", ".txt", ".json", ".pdf"}]
        hint = ""
        missing = [] if result.get("stopped") else missing_from_error(language, result["stderr"] + "\n" + result["stdout"])
        if missing:
            result.update(needs=missing, command=install_command(language, missing), shell=default_shell())
        if result.get("stopped"):
            hint = "Stopped."
        elif "EOFError" in result["stderr"] or ("NoSuchElementException" in result["stderr"] and language == "java"):
            hint = "This program reads input. Run it again and type the answers when it asks."
        elif result["timed_out"]:
            hint = (f"Stopped: it kept computing for more than {LIVE_CPU_S} seconds without finishing, "
                    "which usually means an endless loop.")
        return {**base, "mode": "run", **result, "outputs": outputs, "hint": hint}

    # ---------- live programs ----------
    def _start_live(self, run_id: str, command: list[str], folder: Path, env: dict | None, meta: tuple) -> Live:
        for old in list(self.lives)[: max(0, len(self.lives) - MAX_LIVE + 1)]:
            self.stop(old)
            self.lives.pop(old, None)
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
        process = subprocess.Popen(command, cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   env=env or _clean_env(), creationflags=flags, bufsize=0)
        session = Live(process, folder, meta)
        self.lives[run_id] = session
        return session

    def live_status(self, run_id: str, since: int = 0) -> dict:
        session = self.lives.get(run_id)
        if not session:
            return dict(running=False, gone=True, chunks=[], next=since)
        status = session.status(since)
        if not status["running"]:
            if session.final is None:
                base, before, language, build_seconds = session.meta
                result = session.result()
                result["seconds"] += build_seconds
                session.final = self._finish(base, session.folder, before, result, language)
                session.final["transcript"] = merged(session.status(0)["chunks"])
            status = session.status(since)
            status["running"] = False
            status["result"] = session.final
        return status

    def live_input(self, run_id: str, text: str = "", end: bool = False) -> bool:
        session = self.lives.get(run_id)
        if not session or not session.running():
            return False
        return session.end_input() if end else session.send(text)

    # ---------- servers ----------
    def serve(self, run_id: str, folder: Path, sources: dict[str, str], entry: str, kind: str) -> dict:
        """Start a web app (Streamlit, Flask, FastAPI, Gradio, Django, Express...) and wait until it answers."""
        for old in list(self.servers)[: max(0, len(self.servers) - MAX_SERVERS + 1)]:
            self.stop(old)
        port = free_port()
        py = str(self.ensure_python()) if kind not in {"node-server"} else None
        env = _clean_env({"PORT": str(port), "FLASK_RUN_PORT": str(port), "GRADIO_SERVER_PORT": str(port),
                          "GRADIO_SERVER_NAME": "127.0.0.1", "STREAMLIT_BROWSER_GATHER_USAGE_STATS": "false",
                          "PYTHONUNBUFFERED": "1", "PYTHONPATH": str(self.root / "python-helpers")})
        if kind == "streamlit":
            command = [py, "-m", "streamlit", "run", entry, "--server.headless", "true", "--server.port", str(port),
                       "--server.address", "127.0.0.1", "--server.enableXsrfProtection", "false",
                       "--server.enableCORS", "false", "--browser.gatherUsageStats", "false"]
        elif kind == "django":
            command = [py, entry, "runserver", f"127.0.0.1:{port}", "--noreload"]
        elif kind == "uvicorn":
            module = entry[:-3].replace("/", ".")
            app = (re.search(r"^(\w+)\s*=\s*FastAPI\(", sources[entry], re.M) or [None, "app"])[1]
            command = [py, "-m", "uvicorn", f"{module}:{app}", "--host", "127.0.0.1", "--port", str(port)]
        elif kind == "node-server":
            command = [shutil.which("node") or "node", entry]
        else:
            command = [py, "-X", "utf8", entry]
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
        process = subprocess.Popen(command, cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, env=env, creationflags=flags)
        server = Server(process, folder)
        self.servers[run_id] = server
        # ports written in the code (app.listen(3000), port=5000) in case the program ignores $PORT
        candidates = [port] + [int(n) for n in re.findall(r"(?:port\s*[=:]\s*|listen\(\s*|:)(\d{4,5})\b", "\n".join(sources.values()))]
        deadline = time.monotonic() + SERVER_START_S
        while time.monotonic() < deadline and server.running():
            for m in SERVER_URL.finditer(server.log()):
                candidates.append(int(m[1] or m[2]))
            for candidate in dict.fromkeys(candidates):
                if 1024 <= candidate <= 65535 and port_open(candidate):
                    server.port = candidate
                    time.sleep(1.0 if kind == "streamlit" else 0.3)
                    log.info("server %s (%s) on port %d", run_id, kind, candidate)
                    return dict(mode="server", kind=kind, url=f"http://127.0.0.1:{candidate}", stdout=server.log(),
                                stderr="", exit_code=None, seconds=round(time.time() - server.started, 1),
                                timed_out=False, outputs=[], hint="")
            time.sleep(0.4)
        alive = server.running()
        self.stop(run_id)
        language = "javascript" if kind == "node-server" else "python"
        missing = [] if alive else missing_from_error(language, server.log())
        extra = dict(needs=missing, command=install_command(language, missing), shell=default_shell()) if missing else {}
        return dict(mode="run", **extra, stdout="", stderr=server.log(), exit_code=None if alive else server.process.returncode,
                    seconds=round(time.time() - server.started, 1), timed_out=alive, outputs=[],
                    hint=("The app started but never opened a web address within a minute." if alive else
                          "The app stopped before it opened a web address. The error above says why."))

    def server_log(self, run_id: str) -> dict:
        server = self.servers.get(run_id)
        if not server:
            return dict(running=False, log="")
        return dict(running=server.running(), log=server.log(), port=server.port)

    def stop(self, run_id: str) -> bool:
        session = self.lives.get(run_id)
        if session:                         # kept, so the page can still show what it printed
            if session.running():
                session.stopped = True
                _kill(session.process)
            return True
        server = self.servers.pop(run_id, None)
        if not server:
            return False
        if server.running():
            _kill(server.process)
        return True

    def stop_all(self) -> None:
        for run_id in list(self.servers) + list(self.lives):
            self.stop(run_id)

    def _java(self, folder: Path, sources: dict[str, str], entry: str):
        javac, java = shutil.which("javac"), shutil.which("java")
        if not javac or not java:
            raise RunError("Java needs a JDK. Install one with: winget install EclipseAdoptium.Temurin.21.JDK")
        classpath = os.pathsep.join([".", str(self.root / "java-libs" / "*")])     # jars WESLA downloaded
        java_files = [n for n in sources if n.endswith(".java")]
        compiled = _execute([javac, "-encoding", "UTF-8", "-cp", classpath, "-d", ".", *java_files], folder, timeout=90)
        if compiled["exit_code"] != 0 or compiled["timed_out"]:
            return None, None, compiled
        code = sources[entry]
        package = re.search(r"^\s*package\s+([\w.]+)\s*;", code, re.M)
        main = re.search(r"public\s+(?:final\s+)?class\s+(\w+)", code)
        name = (main[1] if main else Path(entry).stem)
        target = f"{package[1]}.{name}" if package else name
        return [java, "-Dfile.encoding=UTF-8", "-cp", classpath, target], None, compiled

    @staticmethod
    def _has_dotnet_sdk() -> bool:
        dotnet = shutil.which("dotnet")
        if not dotnet:
            return False
        run = subprocess.run([dotnet, "--list-sdks"], capture_output=True, timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return bool(run.stdout.strip())

    def file(self, run_id: str, name: str) -> Path:
        if not re.fullmatch(r"[a-f0-9]{32}", run_id):
            raise FileNotFoundError(run_id)
        folder = (self.runs / run_id).resolve()
        path = (folder / safe_path(name)).resolve()
        if folder not in path.parents or not path.is_file():
            raise FileNotFoundError(name)
        return path

    def cleanup(self, keep_hours: float = 48) -> None:
        cutoff = time.time() - keep_hours * 3600
        folders = [*self.runs.iterdir()]
        for parent in (self.root / "terminal", self.root / "projects"):
            folders += [*parent.iterdir()] if parent.exists() else []
        for folder in folders:
            try:
                if folder.is_dir() and folder.stat().st_mtime < cutoff:
                    shutil.rmtree(folder, ignore_errors=True)
            except OSError:
                continue


LANGUAGE_NAMES = {"python": "Python", "javascript": "JavaScript (Node.js)", "typescript": "TypeScript (Node.js)", "java": "Java",
                  "c": "C", "cpp": "C++", "go": "Go", "rust": "Rust", "csharp": "C#", "php": "PHP", "ruby": "Ruby", "r": "R",
                  "lua": "Lua", "perl": "Perl", "dart": "Dart", "sql": "SQL", "shell": "Bash", "html": "HTML"}
_DEFAULT_PORTS = {"streamlit": 8501, "django": 8000, "uvicorn": 8000, "gradio": 7860}
_KIND_NAMES = {".css": "Styles for the page", ".pug": "Pug template (a page the server fills in)", ".ejs": "EJS template (a page the server fills in)",
               ".hbs": "Handlebars template", ".jinja": "Jinja template", ".sql": "Database script", ".csv": "Data",
               ".json": "Data or settings", ".env": "Settings (keep private)", ".txt": "Text", ".yml": "Settings", ".yaml": "Settings",
               ".toml": "Settings", ".svg": "Picture", ".md": "Notes"}


def _first_comment(name: str, code: str) -> str:
    """The first comment of a file, when it says what the file does in words."""
    text = ""
    if name.endswith(".py"):
        try:
            text = ast.get_docstring(ast.parse(code)) or ""
        except SyntaxError:
            text = ""
    if not text:
        for line in code.splitlines()[:8]:
            line = line.strip()
            if not line or line.startswith(("#!", "<!DOCTYPE", "<!doctype", "# -*-", "'use strict'", '"use strict"')):
                continue
            m = re.match(r"^(?:#|//+|/\*+|\*|<!--|--|;|%|')\s*(.*?)\s*(?:\*/|-->)?$", line)
            if not m:
                break
            text = m[1]
            if text:
                break
    if name.endswith((".html", ".htm")) and (title := re.search(r"<title>\s*([^<]{3,80}?)\s*</title>", code, re.I)):
        return "Page: " + title[1]
    text = text.strip().split("\n")[0].strip(" .")
    if len(text.split()) < 3 or re.fullmatch(r"[\w./-]+\.\w+", text) or re.match(r"(?i)(?:file(?:name)?|path)\s*:", text):
        return ""
    return text[:110] + ("." if text[-1:].isalnum() else "")


def _describe(name: str, code: str, entry: str, language: str) -> str:
    base = Path(name).name.lower()
    if name == entry:
        start = "The page: open it in a browser." if language == "html" else "The program: start here."
        said = _first_comment(name, code)
        return f"{start} {said}" if said and not said.startswith("Page: ") else start
    if base == "requirements.txt":
        return "The Python packages it needs (pip reads this)."
    if base == "package.json":
        return "The Node.js packages it needs and how to start it (npm reads this)."
    if base.startswith("test_") or base.endswith(("_test.py", ".test.js", ".spec.js")):
        return "Tests."
    said = _first_comment(name, code)
    if said:
        return said
    ext = Path(name).suffix.lower()
    if ext in {".js", ".mjs", ".ts"} and language == "html":
        return "Script for the page."
    if ext in {".html", ".htm"}:
        return "Another page." if language == "html" else "A page the program sends to the browser."
    if ext in {".pug", ".jade", ".ejs", ".hbs", ".handlebars", ".njk", ".mustache", ".twig", ".liquid", ".j2", ".jinja", ".jinja2"}:
        return "A page template: the program fills it in and sends it to the browser."
    if ext == ".css" and language != "html":
        return "Styles for the pages."
    lang = language_of(name)
    return _KIND_NAMES.get(ext) or (f"{LANGUAGE_NAMES.get(lang, lang.capitalize())} code." if lang in LANGUAGE_NAMES else "Part of the project.")


def _port(language: str, kind: str | None, sources: dict[str, str]) -> int | None:
    if not kind:
        return None
    everything = "\n".join(sources.values())
    for pattern in (r"\.listen\(\s*(\d{4,5})", r"\|\|\s*(\d{4,5})", r"\bport\s*[=:]\s*(\d{4,5})", r"\.run\([^)]*port\s*=\s*(\d{4,5})"):
        if m := re.search(pattern, everything, re.I):
            return int(m[1])
    if kind == "python-server" and "flask" in everything.lower():
        return 5000
    return _DEFAULT_PORTS.get(kind)


def _what_it_is(language: str, kind: str | None, sources: dict[str, str], packages: list[str]) -> str:
    everything = "\n".join(sources.values())
    if language == "html":
        parts = [n for n in sources if n.endswith((".css", ".js"))]
        return "A web page" + (" with its own styles and script" if parts else "") + ". It runs in any web browser, with nothing to install."
    built = [p for p in packages if p.lower() in {"express", "pug", "ejs", "flask", "fastapi", "django", "streamlit", "gradio",
                                                    "socket.io", "mongoose", "sqlalchemy", "pandas", "numpy", "matplotlib",
                                                    "requests", "react", "koa", "hapi", "nestjs", "plotly", "scikit-learn"}]
    with_ = (" built with " + ", ".join(built[:-1]) + (" and " if len(built) > 1 else "") + built[-1]) if built else ""
    if kind == "streamlit":
        return f"A Streamlit web app{with_}. It opens in your browser."
    if kind in {"django", "gradio"}:
        return f"A {kind.capitalize()} web app{with_}. It opens in your browser."
    if kind == "uvicorn":
        return f"A web API{with_}, served by Uvicorn."
    if kind == "python-server":
        return f"A Python web server{with_}. It opens in your browser."
    if kind == "node-server":
        return f"A Node.js web server{with_}. It opens in your browser."
    name = LANGUAGE_NAMES.get(language, language.capitalize())
    text = f"A {name} program{with_} that runs in a terminal"
    if re.search(r"\binput\(|readline|Scanner\(|scanf|cin\s*>>|ReadLine\(|gets\b|bufio\.NewReader|read_line|readLines|io\.read", everything):
        text += " and asks for input as it runs"
    if "matplotlib" in packages or "plotly" in packages:
        text += ". It draws charts"
    return text + "."


def project_packages(language: str, sources: dict[str, str], builtins: set[str] = frozenset()) -> tuple[list[str], str]:
    """The packages a project needs, and where they come from."""
    if language == "python":
        return sorted(python_imports(sources) | requirement_names(sources), key=str.lower), "PyPI, with pip"
    if language in {"javascript", "typescript"}:
        declared = []
        if "package.json" in sources:
            try:
                data = json.loads(sources["package.json"])
                declared = [*data.get("dependencies", {}), *data.get("devDependencies", {})]
            except (json.JSONDecodeError, AttributeError):
                declared = []
        return sorted(set(declared) | node_imports(sources, set(builtins))), "npm"
    if language == "java":
        return sorted({pkgs.JAVA_LIBRARIES.get(pkgs._library_key(n), "") for n in pkgs.java_imports(sources)} - {""}), "Maven Central"
    if language == "rust":
        return pkgs.rust_crates(sources), "crates.io, with Cargo"
    if language == "csharp":
        return pkgs.nuget_packages(sources), "NuGet"
    if language == "r":
        return pkgs.r_packages(sources), "CRAN"
    if language == "go":
        return sorted(go_imports(sources)), "Go modules"
    if language == "ruby":
        gems = set(re.findall(r"^\s*require\s+['\"]([\w-]+)['\"]", "\n".join(sources.values()), re.M)) - RUBY_STDLIB
        return sorted(gems), "RubyGems"
    return [], ""


def project_extras(name: str, files: list[dict], builtins: set[str] = frozenset(), versions: dict | None = None) -> list[dict]:
    """Package lists a project zip should have and doesn't: requirements.txt for Python, package.json for Node.js."""
    sources = {safe_path(f["name"]): f.get("content", "") for f in files}
    try:
        entry, language = CodeRunner.entry_for(None, sources)
    except RunError:
        return []
    packages, _ = project_packages(language, sources, builtins)
    names = {Path(n).name.lower() for n in sources}
    if language == "python" and packages and "requirements.txt" not in names:
        return [{"name": "requirements.txt", "content": "\n".join(packages) + "\n"}]
    if language in {"javascript", "typescript"} and "package.json" not in names and (packages or server_kind(language, sources, entry)):
        code = sources.get(entry, "")
        esm = bool(re.search(r"^\s*import\s.+\sfrom\s+['\"]|^\s*export\s", code, re.M)) and "require(" not in code
        data = {"name": re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-") or "wesla-project", "version": "1.0.0", "private": True,
                "main": entry, "scripts": {"start": f"node {entry}"},
                "dependencies": {p: (f"^{versions[p]}" if versions and versions.get(p) else "latest") for p in packages}}
        if esm:
            data["type"] = "module"
        if language == "typescript":
            data["scripts"]["start"] = f"npx tsx {entry}"
        return [{"name": "package.json", "content": json.dumps(data, indent=2) + "\n"}]
    return []


def readme_for(name: str, files: list[dict], builtins: set[str] = frozenset(), overview: str = "", request: str = "") -> str:
    """A README.md for a project zip that has none: what the project is and does, its files, what it needs,
    and the commands to install its packages and run it, on Windows and on macOS or Linux."""
    sources = {safe_path(f["name"]): f.get("content", "") for f in files}
    title = name.replace("-", " ").strip().title() or "Project"
    try:
        entry, language = CodeRunner.entry_for(None, sources)
    except RunError:
        entry, language = "", ""
    kind = server_kind(language, sources, entry) if entry else None
    packages, source = project_packages(language, sources, builtins) if entry else ([], "")
    names = {Path(n).name.lower() for n in sources}
    lines = [f"# {title}", ""]
    overview = re.sub(r"\n{3,}", "\n\n", (overview or "").strip()) or (_first_comment(entry, sources[entry]) if entry else "")
    if overview:
        lines += [overview, ""]
    if entry:
        lines += ["## What it is", "", _what_it_is(language, kind, sources, packages)]
        if request.strip():
            lines += ["", f"Made by WESLA for this request: \"{' '.join(request.split())[:300]}\""]
        lines.append("")
    lines += ["## Files", "", "| File | What it is |", "| --- | --- |"]
    lines += [f"| `{n}` | {_describe(n, sources[n], entry, language).replace('|', '/')} |" for n in sorted(sources, key=lambda n: (n != entry, n.lower()))]
    lines.append("")

    need, install, run, after = [], [], [], ""
    py_win, py_nix = "python", "python3"
    if language == "html":
        need = ["A web browser. Nothing else to install."]
        run = [f"Open `{entry}` in a web browser (double-click it). Keep all the files in the same folder."]
    elif language == "python":
        need = ["Python 3.10 or newer: https://www.python.org/downloads/"]
        if packages:
            install = [("Windows (PowerShell)", "powershell", [f"{py_win} -m venv .venv", r".venv\Scripts\Activate.ps1",
                                                             "pip install " + " ".join(packages)]),
                       ("macOS or Linux (Terminal)", "bash", [f"{py_nix} -m venv .venv", "source .venv/bin/activate",
                                                              "pip install " + " ".join(packages)])]
        command = {"streamlit": f"streamlit run {entry}", "django": f"python {entry} runserver",
                   "uvicorn": f"uvicorn {entry[:-3].replace('/', '.')}:app --reload"}.get(kind, f"python {entry}")
        run = [command]
    elif language in {"javascript", "typescript"}:
        need = ["Node.js 22 or newer (it comes with npm): https://nodejs.org/"]
        if packages:
            install = [("Windows, macOS or Linux", "bash", ["npm install"])]
            after = ("`npm install` installs the packages listed in `package.json`: " + ", ".join(f"`{p}`" for p in packages) +
                     ". To install them by name instead: `npm install " + " ".join(packages) + "`.")
        run = [f"npx tsx {entry}" if language == "typescript" else f"node {entry}"]
    elif language == "java":
        need = ["A JDK, Java 17 or newer: https://adoptium.net/"]
        cls = Path(entry).stem
        if packages:
            need.append("These libraries' .jar files from Maven Central (https://central.sonatype.com), in a `libs` folder: " +
                        ", ".join(f"`{x}`" for x in packages))
            run = ['javac -cp ".;libs/*" *.java', f'java -cp ".;libs/*" {cls}']
            after = "On macOS or Linux, write `\".:libs/*\"` instead of `\".;libs/*\"`."
        else:
            run = ["javac *.java", f"java {cls}"]
    elif language in {"c", "cpp"}:
        compiler = "gcc" if language == "c" else "g++"
        need = [f"A C{'++' if language == 'cpp' else ''} compiler ({compiler}). On Windows: `winget install BrechtSanders.WinLibs.POSIX.UCRT`"]
        run = [f"{compiler} {' '.join(n for n in sources if n.endswith(('.c', '.cpp', '.cc')))} -o program", "./program"]
    elif language == "go":
        need = ["Go: https://go.dev/dl/"]
        if packages:
            install = [("Windows, macOS or Linux", "bash", ["go mod init program", "go mod tidy"])]
        run = [f"go run {entry}" if not packages else "go run ."]
    elif language == "rust":
        need = ["Rust: https://rustup.rs/"]
        if packages:
            install = [("Windows, macOS or Linux", "bash", ["cargo new program", "cd program", *[f"cargo add {c}" for c in packages]])]
            after = "Then put the code in `program/src/main.rs`."
            run = ["cargo run"]
        else:
            run = [f"rustc {entry} -o program", "./program"]
    elif language == "csharp":
        need = ["The .NET SDK: https://dotnet.microsoft.com/download"]
        install = [("Windows, macOS or Linux", "bash", ["dotnet new console -o program", "cd program",
                                                       *[f"dotnet add package {p}" for p in packages]])]
        after = f"Then copy `{entry}` over `program/Program.cs`."
        run = ["dotnet run"]
    elif language == "php":
        need, run = ["PHP: https://www.php.net/downloads"], [f"php {entry}"]
    elif language == "ruby":
        need = ["Ruby: https://www.ruby-lang.org/en/downloads/"]
        if packages:
            install = [("Windows, macOS or Linux", "bash", ["gem install " + " ".join(packages)])]
        run = [f"ruby {entry}"]
    elif language == "r":
        need = ["R: https://cran.r-project.org/"]
        if packages:
            names_r = ", ".join(f"'{p}'" for p in packages)
            install = [("Windows, macOS or Linux", "bash", [f"Rscript -e \"install.packages(c({names_r}), repos = 'https://cloud.r-project.org')\""])]
        run = [f"Rscript {entry}"]
    elif language in {"lua", "perl", "dart"}:
        url = {"lua": "https://www.lua.org/download.html", "perl": "https://www.perl.org/get.html", "dart": "https://dart.dev/get-dart"}[language]
        need, run = [f"{language.capitalize()}: {url}"], [f"{language} {entry}"]
    elif language == "sql":
        need, run = ["SQLite: https://sqlite.org/download.html (or any SQL database)"], [f"sqlite3 database.db < {entry}"]
    elif language == "shell":
        need, run = ["Bash: on Windows it comes with Git (https://git-scm.com/download/win), or use WSL"], [f"bash {entry}"]

    if need:
        lines += ["## What you need", ""] + [f"- {x}" for x in need]
        if packages:
            lines.append(f"- {'This package' if len(packages) == 1 else 'These packages'} (from {source}): " +
                         ", ".join(f"`{p}`" for p in packages))
        elif language in {"python", "javascript", "typescript"}:
            lines.append("- No extra packages: it uses only what comes with " + ("Python." if language == "python" else "Node.js."))
        lines.append("")
    if install:
        lines += ["## Install the packages", "", "Open a terminal in this folder, then:", ""]
        for where, fence, commands in install:
            if len(install) > 1:
                lines += [f"{where}:", ""]
            lines += [f"```{fence}", *commands, "```", ""]
        if language == "python":
            lines += ["The first two lines make a private Python environment for this project, so its packages don't mix "
                      "with others. Skip them to install the packages for your whole computer instead.", ""]
            if "requirements.txt" in names:
                lines += ["The packages are also listed in `requirements.txt`, so `pip install -r requirements.txt` "
                          "installs them too.", ""]
        if after and language != "java":
            lines += [after, ""]
    if run:
        lines += ["## Run it", ""]
        if language == "html":
            lines += [run[0], ""]
        else:
            lines += ["In the same terminal, in this folder:" if install else "Open a terminal in this folder, then:", "",
                      "```bash", *run, "```", ""]
            if language == "python":
                lines += [f"On macOS or Linux, type `{py_nix}` where it says `python`" + (" (or activate the environment first)." if packages else "."), ""]
            if language == "java" and after:
                lines += [after, ""]
        port = _port(language, kind, sources)
        if port:
            lines += [f"It starts a web server. Open http://localhost:{port} in your browser, and press Ctrl+C in the terminal to stop it.", ""]
    lines += ["---", "", "Made with [WESLA](https://github.com/Ashraf439/wesla)."]
    return "\n".join(lines) + "\n"


def readme_install_section(text: str, files: list[dict], builtins: set[str] = frozenset()) -> str:
    """A README the answer wrote, with the packages and install commands added when it doesn't mention them."""
    sources = {safe_path(f["name"]): f.get("content", "") for f in files}
    try:
        _, language = CodeRunner.entry_for(None, sources)
    except RunError:
        return text
    packages, source = project_packages(language, sources, builtins)
    command = install_command(language, packages)
    if not packages or not command or re.search(r"\b(?:pip3?|npm|yarn|pnpm|gem|install\.packages)\b[^\n]*\binstall\b|requirements\.txt", text, re.I):
        return text
    return (text.rstrip() + "\n\n## Install the packages\n\nIt needs " + ", ".join(f"`{p}`" for p in packages) +
            f" (from {source}). Open a terminal in this folder, then:\n\n```bash\n{command}\n```\n")
