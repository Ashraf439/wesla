"""Commands from WESLA's answers, run as in a terminal: PowerShell, Command Prompt or Bash.

A command block in an answer has a Run button. WESLA picks the shell the commands are written for: the
block's tag (```powershell, ```cmd, ```bash), or else the commands themselves (Get-Process is PowerShell,
%PATH% and `dir /s` are Command Prompt, `export` and `sudo` are Bash). The user can pick another shell.

Commands run in the answer's own folder (its files are there), with WESLA's Python environment active,
so `pip install` and `python` use the environment the code runner uses, and `npm install` adds to the
package folder the code runner looks in. A program run afterwards finds what was installed.

They run as the user, after the user presses Run: a command that deletes, formats, shuts down or runs a
script from the internet asks first. Output shows as it comes; the user can type answers to prompts.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from uuid import uuid4

from .log import get_logger
from .runner import Live, _kill, git_bash

log = get_logger("terminal")
MAX_SESSIONS = 4
CPU_LIMIT_S = 45 * 60          # installs can compute for a long time (unpacking, compiling)
MAX_SECONDS = 60 * 60
MAX_OUTPUT = 400_000

TAGS = {"powershell": "powershell", "pwsh": "powershell", "ps1": "powershell", "ps": "powershell", "posh": "powershell",
        "cmd": "cmd", "bat": "cmd", "batch": "cmd", "dos": "cmd", "bash": "bash", "sh": "bash", "zsh": "bash"}
LABELS = {"powershell": "PowerShell", "cmd": "Command Prompt", "bash": "Bash"}

_VERBS = ("Get|Set|New|Remove|Start|Stop|Restart|Invoke|Test|Select|Where|ForEach|Format|Out|Write|Read|Import|Export|"
          "Measure|Sort|Clear|Add|Copy|Move|Rename|Enable|Disable|Install|Uninstall|Update|Resolve|Expand|Compress|"
          "ConvertTo|ConvertFrom|Register|Unregister|Wait|Find|Show|Join|Split|Group|Tee|Push|Pop|Suspend|Resume|"
          "Unblock|Repair|Optimize|Reset|Save|Checkpoint|Mount|Dismount|Initialize|Confirm|Trace|Debug|Receive|Send")
POWERSHELL = re.compile(rf"\b(?:{_VERBS})-[A-Za-z]{{2,}}\b|\$env:|\$PSVersionTable|\$\w+\s*=|\$_\b|\|\s*(?:%|\?)\s*\{{|"
                        r"\[(?:System\.|Math\]|Environment\]|IO\.|int\]|string\])|-ExecutionPolicy\b|\b(?:irm|iwr|iex)\b|"
                        r"^\s*&\s*['\"$]|\.ps1\b", re.I | re.M)
CMD = re.compile(r"%\w+%|^\s*@?echo\s+off\b|^\s*set\s+\"?\w+=|^\s*(?:dir|copy|xcopy|robocopy|del|erase|rd|rmdir|md|type|move|"
                 r"ren|attrib|tasklist|findstr|where)\b[^\n|]*\s/[a-z?]+\b|\bif\s+(?:not\s+)?(?:exist|errorlevel|defined)\b|"
                 r"^\s*(?:wmic|ver|cls|title|color|assoc|ftype)\b|^\s*for\s+/[a-z]|^\s*for\s+%|^\s*(?:rem|::)(?:\s|$)|"
                 r"^\s*goto\b|^\s*start\s+\"\"|^\s*cd\s+/d\b|\.(?:bat|cmd)\b|\s&&\s|\s\|\|\s", re.I | re.M)
BASH = re.compile(r"^\s*(?:sudo|apt(?:-get)?|yum|dnf|pacman|brew|export\s+\w+=|source\s+\S|chmod|chown|touch|nano|vim?|"
                  r"grep|awk|sed|ls\s+-\w+|cat\s+\S+\s*\||which\s|man\s|uname\b|lsb_release|free\s+-|df\s+-|top\b|htop\b)|"
                  r"\$\([^)]*\)|`[^`\n]+`|~/|\bxargs\b", re.M)
_PROMPT = re.compile(r"^\s*(?:PS(?:\s+[A-Za-z]:\\[^>\n]*)?>\s?|[A-Za-z]:\\[^>\n]*>\s?|\$\s+|>\s+)")

RISKS = [
    (r"\bformat\s+[a-z]:|\bFormat-Volume\b|\bClear-Disk\b|\bInitialize-Disk\b|\bdiskpart\b|\bmkfs\b|\bdd\s+if=", "can erase a whole disk"),
    (r"\b(?:del|erase)\b[^\n]*\s/[sq]\b|\b(?:rd|rmdir)\b[^\n]*\s/s\b|\bRemove-Item\b[^\n]*-Recurse|\b(?:rm|ri|rmdir|del)\b[^\n]*\s-(?:r|Recurse)\b|"
     r"\brm\s+-[a-z]*(?:rf|fr)\b|\bshred\b|\bcipher\s+/w", "deletes files and folders"),
    (r"\b(?:shutdown|Stop-Computer|Restart-Computer|reboot|poweroff|halt)\b", "shuts down or restarts the computer"),
    (r"\breg(?:\.exe)?\s+(?:delete|add|import)\b|\bRemove-ItemProperty\b|\bSet-ItemProperty\b[^\n]*HK|\bbcdedit\b",
     "changes the Windows registry or start-up settings"),
    (r"\bnetsh\b[^\n]*\b(?:reset|delete|set)\b|\bSet-ExecutionPolicy\b|\bSet-MpPreference\b|\bDisable-(?:NetAdapter|ComputerRestore|WindowsOptionalFeature)\b|"
     r"\bnet\s+(?:user|localgroup)\b[^\n]*/(?:add|delete)|\bicacls\b|\btakeown\b|\bufw\s+disable\b|\bsetenforce\b",
     "changes system or security settings"),
    (r"\b(?:iex|Invoke-Expression)\b|\|\s*(?:sudo\s+)?(?:sh|bash|zsh|python3?)\b(?!\S)", "downloads a script from the internet and runs it"),
    (r"\btaskkill\b[^\n]*/f\b|\bStop-Process\b[^\n]*-Force|\bkill\s+-9\b|\bkillall\b", "force-closes programs"),
    (r":\(\)\s*\{\s*:\|:&\s*\};:", "would freeze the computer"),
]
ADMIN = re.compile(r"requires? elevation|must be (?:an )?administrator|run (?:it |this )?as (?:an )?administrator|"
                   r"administrator privileges|access is denied|PermissionDenied|elevated (?:privileges|permissions)|"
                   r"not have sufficient privileges", re.I)
_NPM_ALL = re.compile(r"^\s*(?:npm\s+(?:install|i|ci)|yarn(?:\s+install)?|pnpm\s+(?:install|i))\s*$", re.I)
_PIP_INSTALL = re.compile(r"^\s*(?:pip3?|(?:python3?|py)\s+-m\s+pip)\s+install\b", re.I)
_SKIP = [
    (re.compile(r"^\s*(?:npm|yarn|pnpm)\s+init\b", re.I),
     "Skipped `{}`: WESLA keeps one package list for all your programs, so packages need no project of their own."),
    (re.compile(r"^\s*(?:(?:python3?|py)(?:\s+-\d[\d.]*)?\s+-m\s+(?:venv|virtualenv)|virtualenv)\b", re.I),
     "Skipped `{}`: WESLA's own Python environment is already active."),
    (re.compile(r"^\s*(?:\.\s+|source\s+|&\s*)?['\"]?\.?[\\/]?[\w.-]+[\\/](?:Scripts|bin)[\\/]activate(?:\.ps1|\.bat|\.fish)?['\"]?\s*$", re.I),
     "Skipped `{}`: WESLA's own Python environment is already active."),
]


def command_lines(text: str) -> list[str]:
    """The commands of a block. When lines start with a prompt ("$ ", "PS C:\\>", "C:\\>"), only those are
    commands (the rest is example output), without the prompt."""
    lines = [line.rstrip() for line in (text or "").replace("\r\n", "\n").split("\n")]
    prompted = [line for line in lines if _PROMPT.match(line)]
    if prompted:
        lines = [_PROMPT.sub("", line, count=1) for line in prompted]
    while lines and not lines[-1].strip():
        lines.pop()
    while lines and not lines[0].strip():
        lines.pop(0)
    return lines


def available() -> list[str]:
    if os.name == "nt":
        return ["powershell", "cmd"] + (["bash"] if git_bash() else [])
    return (["powershell"] if shutil.which("pwsh") else []) + ["bash"]


def detect_shell(command: str, tag: str = "") -> str:
    """The shell these commands are written for, among the shells this computer has."""
    tag = TAGS.get((tag or "").strip().lower(), "")
    shells = available()
    if os.name != "nt":
        return tag if tag in shells and tag != "cmd" else "bash"
    if tag in {"powershell", "cmd"}:
        return tag
    bash = bool(BASH.search(command)) and "bash" in shells
    if tag == "bash" and bash:
        return "bash"
    if POWERSHELL.search(command):
        return "powershell"
    if CMD.search(command):
        return "cmd"
    return "bash" if bash else "powershell"     # pip, npm, python, winget, ipconfig... run the same in PowerShell         # pip, npm, python, winget, ipconfig... run the same in either


def risks(command: str) -> list[str]:
    """Why running these commands needs a second look (empty when nothing stands out)."""
    return [why for pattern, why in RISKS if re.search(pattern, command, re.I)]


def _split_chain(line: str, sep: str = "&&") -> list[str]:
    """`a && b` as [a, b], not splitting inside quotes."""
    parts, quote, start, i = [], "", 0, 0
    while i < len(line):
        ch = line[i]
        if quote:
            quote = "" if ch == quote else quote
        elif ch in "\"'":
            quote = ch
        elif line.startswith(sep, i):
            parts.append(line[start:i].strip())
            start = i + len(sep)
            i += len(sep) - 1
        i += 1
    parts.append(line[start:].strip())
    return [p for p in parts if p]


def prepare(lines: list[str], folder: Path, package_json: str = "") -> tuple[list[str], list[str]]:
    """The commands as they will run, and notes on what changed: setup steps WESLA's folder makes unneeded
    are skipped, `npm install` installs what the project's package.json lists, and `pip install --user`
    installs into the active environment."""
    notes, out, made = [], [], set()
    deps = {}
    if package_json:
        try:
            data = json.loads(package_json)
            deps = {**data.get("devDependencies", {}), **data.get("dependencies", {})}
        except (json.JSONDecodeError, AttributeError):
            deps = {}
    for line in lines:
        if not line.strip():
            out.append(line)
            continue
        kept, parts = [], _split_chain(line)
        for part in parts:
            skip = next((note for pattern, note in _SKIP if pattern.search(part)), None)
            folder_cmd = re.match(r"^\s*(?:mkdir|md)\s+(?:-p\s+)?['\"]?([\w.-]+)['\"]?\s*$", part, re.I)
            if folder_cmd:
                made.add(folder_cmd[1])
            cd = re.match(r"^\s*(?:cd|Set-Location|sl|chdir)\s+(?:/d\s+)?['\"]?([\w.-]+)['\"]?\s*$", part, re.I)
            if cd and cd[1] not in {".", ".."} and cd[1] not in made and not (folder / cd[1]).is_dir():
                skip = "Skipped `{}`: there is no such folder; WESLA runs the commands in the project's own folder."
            if skip:
                notes.append(skip.format(part.strip()))
                continue
            if _NPM_ALL.match(part) and package_json:
                if not deps:
                    notes.append(f"Skipped `{part.strip()}`: package.json lists no packages.")
                    continue
                names = " ".join(f'"{n}@{v}"' if isinstance(v, str) and v and not v.startswith(("file:", "link:", "workspace:")) else n
                                 for n, v in deps.items())
                notes.append(f"`{part.strip()}` installs the packages package.json lists: {', '.join(deps)}.")
                part = "npm install " + names
            if _PIP_INSTALL.match(part) and re.search(r"\s--user\b", part):
                part = re.sub(r"\s--user\b", "", part)
                notes.append("Left out `--user`: packages go into WESLA's Python environment, where its programs find them.")
            kept.append(part)
        if kept:
            out.append(line if kept == parts and len(parts) == 1 else " && ".join(kept))
    return out, notes


def _powershell_exe() -> tuple[str, bool]:
    """(program, is PowerShell 7). PowerShell 7 understands && and || itself."""
    if os.name != "nt":
        return shutil.which("pwsh") or "pwsh", True
    pwsh = shutil.which("pwsh")
    if pwsh:
        return pwsh, True
    root = os.environ.get("SystemRoot", r"C:\Windows")
    exe = Path(root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    return (str(exe) if exe.exists() else "powershell.exe"), False


def _ps5_chains(line: str) -> str:
    """Windows PowerShell 5.1 has no && or ||: `a && b` becomes `a; if ($?) { b }`."""
    parts = _split_chain(line, "&&")
    if len(parts) > 1:
        out = _ps5_chains(parts[-1])
        for part in reversed(parts[:-1]):
            out = f"{_ps5_chains(part)}; if ($?) {{ {out} }}"
        return out
    parts = _split_chain(line, "||")
    if len(parts) > 1:
        out = parts[-1]
        for part in reversed(parts[:-1]):
            out = f"{part}; if (-not $?) {{ {out} }}"
        return out
    return line


def script(lines: list[str], shell: str, ps7: bool = True) -> tuple[str, str]:
    """(file extension, script text) that runs the commands one after another, as typed in that shell."""
    if shell == "powershell":
        body = "\n".join(lines if ps7 else [_ps5_chains(line) for line in lines])
        head = ("$ProgressPreference = 'SilentlyContinue'\n"
                "try { [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false) } catch {}\n"
                "$OutputEncoding = [System.Text.UTF8Encoding]::new($false)\n"
                "try { $Host.UI.RawUI.BufferSize = New-Object Management.Automation.Host.Size(200, 9999) } catch {}\n")
        # a script's exit code is 0 unless it says otherwise: pass on the last command's failure
        tail = "\n$__wesla_ok = $?\nif (-not $__wesla_ok) { if ($LASTEXITCODE) { exit $LASTEXITCODE } else { exit 1 } }\n"
        return ".ps1", head + body + tail
    if shell == "cmd":
        out = []
        for line in lines:
            if line.lstrip().startswith("#"):
                continue                                   # not a comment in Command Prompt
            if re.match(r"^\s*for\s", line, re.I):         # typed: for %i ...; in a script: for %%i ...
                line = re.sub(r"(?<!%)%([A-Za-z])\b(?!%)", r"%%\1", line)
            out.append(line)
        return ".cmd", "@echo off\r\nchcp 65001 >nul\r\n" + "\r\n".join(out) + "\r\n"
    return ".sh", "\n".join(lines) + "\n"


class Terminal:
    """The commands the user ran from answers: each Run starts a session, shown live in the page."""

    def __init__(self, runner):
        self.runner = runner
        self.folder = Path(runner.root) / "terminal"
        self.sessions: dict[str, Live] = {}
        self.info: dict[str, dict] = {}

    def start(self, command: str, shell: str = "", tag: str = "", files: list[dict] = (), confirmed: bool = False) -> dict:
        lines = command_lines(command)
        if not any(line.strip() for line in lines):
            raise ValueError("There is no command to run.")
        shell = shell if shell in available() else detect_shell("\n".join(lines), tag)
        if os.name != "nt" and shell == "cmd":
            raise ValueError("These are Windows Command Prompt commands, and this computer isn't running Windows.")
        warnings = risks("\n".join(lines))
        if warnings and not confirmed:
            return dict(confirm=warnings, shell=shell, label=LABELS[shell], lines=lines)
        cwd = self.runner.project_folder(list(files))
        package_json = next((f.get("content", "") for f in files if Path(f["name"]).name.lower() == "package.json"), "")
        lines, notes = prepare(lines, cwd, package_json)
        if not any(line.strip() for line in lines):
            return dict(id=None, shell=shell, label=LABELS[shell], lines=[], notes=notes, running=False, chunks=[], next=0,
                        exit_code=0, seconds=0)
        session_id = uuid4().hex
        folder = self.folder / session_id
        folder.mkdir(parents=True, exist_ok=True)
        if shell == "powershell":
            program, ps7 = _powershell_exe()
            extension, text = script(lines, shell, ps7)
            argv = [program, "-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(folder / f"command{extension}")]
        elif shell == "cmd":
            extension, text = script(lines, shell)
            argv = [os.environ.get("ComSpec", "cmd.exe"), "/d", "/c", str(folder / f"command{extension}")]
        else:
            extension, text = script(lines, shell)
            bash = git_bash() or shutil.which("bash") or shutil.which("sh")
            if not bash:
                raise ValueError("Bash isn't on this computer. On Windows it comes with Git: https://git-scm.com/download/win")
            argv = [bash, (folder / f"command{extension}").as_posix()]
        # Windows PowerShell reads a script without a byte-order mark as ANSI
        (folder / f"command{extension}").write_text(text, encoding="utf-8-sig" if extension == ".ps1" else "utf-8", newline="")
        for old in list(self.sessions)[: max(0, len(self.sessions) - MAX_SESSIONS + 1)]:
            self.stop(old)
            self.sessions.pop(old, None)
            self.info.pop(old, None)
        flags = (subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW) if os.name == "nt" else 0
        process = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   env=self.runner.terminal_env(), creationflags=flags, bufsize=0)
        session = Live(process, folder, None, cpu_limit=CPU_LIMIT_S, max_seconds=MAX_SECONDS, idle_limit=MAX_SECONDS,
                       max_output=MAX_OUTPUT, tidy=True)
        self.sessions[session_id] = session
        self.info[session_id] = dict(shell=shell, lines=lines)
        log.info("terminal %s (%s): %s", session_id[:8], shell, " | ".join(lines)[:200])
        time.sleep(0.15)
        return dict(id=session_id, shell=shell, label=LABELS[shell], lines=lines, notes=notes, **self.status(session_id, 0))

    def status(self, session_id: str, since: int = 0) -> dict:
        session = self.sessions.get(session_id)
        if not session:
            return dict(running=False, gone=True, chunks=[], next=since)
        status = session.status(since)
        if not status["running"]:
            session.process.wait()
            for reader in session._readers:
                reader.join(timeout=3)
            status = session.status(since)
            status["running"] = False
            output = "".join(text for _, text in session.chunks)
            status.update(exit_code=session.process.returncode, seconds=session.seconds(), timed_out=session.timed_out,
                          stopped=session.stopped, admin=bool(ADMIN.search(output)) and os.name == "nt")
        return status

    def send(self, session_id: str, text: str = "", end: bool = False) -> bool:
        session = self.sessions.get(session_id)
        if not session or not session.running():
            return False
        return session.end_input() if end else session.send(text)

    def stop(self, session_id: str) -> bool:
        session = self.sessions.get(session_id)
        if not session:
            return False
        if session.running():
            session.stopped = True
            _kill(session.process)
        return True

    def stop_all(self) -> None:
        for session_id in list(self.sessions):
            self.stop(session_id)

    def as_admin(self, command: str, shell: str, files: list[dict] = ()) -> dict:
        """Open the commands in a new window as administrator (Windows asks the user first). The window stays
        open, so the user reads the output there."""
        if os.name != "nt":
            raise ValueError("Use sudo in a terminal to run commands as administrator on this computer.")
        shell = shell if shell in {"powershell", "cmd"} else "powershell"
        cwd = self.runner.project_folder(list(files))
        lines, _ = prepare(command_lines(command), cwd)
        quote = lambda path: str(path).replace("'", "''")
        folder = self.folder / uuid4().hex
        folder.mkdir(parents=True, exist_ok=True)
        program, ps7 = _powershell_exe()
        if shell == "powershell":
            path = folder / "admin.ps1"
            body = "\n".join(lines if ps7 else [_ps5_chains(line) for line in lines])
            path.write_text(f"Set-Location -LiteralPath '{quote(cwd)}'\n{body}\n", encoding="utf-8-sig")
            target, args = program, f"'-NoExit','-NoProfile','-ExecutionPolicy','Bypass','-File','\"{quote(path)}\"'"
        else:
            path = folder / "admin.cmd"
            path.write_text(f'@echo off\r\ncd /d "{cwd}"\r\n' + "\r\n".join(lines) + "\r\n", encoding="utf-8")
            target, args = os.environ.get("ComSpec", "cmd.exe"), f"'/k','\"{quote(path)}\"'"
        launch = f"Start-Process -FilePath '{quote(target)}' -Verb RunAs -ArgumentList {args}"
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        done = subprocess.run([program, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", launch], capture_output=True,
                              text=True, timeout=180, creationflags=flags)
        if done.returncode != 0:
            cancelled = "cancel" in (done.stderr or "").lower()
            return dict(ok=False, message="Windows didn't get permission, so nothing ran." if cancelled else (done.stderr or "").strip()[-400:])
        return dict(ok=True, message="It opened in a new window as administrator. Read the output there.")
