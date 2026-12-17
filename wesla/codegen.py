"""Code and project answers: spot the request, pick the coding model, and ask for runnable files.

The answer's code blocks become files in the chat page (named from the fence, a first-line comment,
a heading just above, or what index.html links to), so they can run, preview as one web page, or
download as a project zip.
"""
from __future__ import annotations

import platform
import re

_VERB = r"(?:write|create|make|build|generate|code|develop|implement|design|program|give me|show me|need|want|can you (?:make|write|build|create))"
_THING = (r"(?:code|program|script|function|method|class|app|application|website|web ?site|web ?page|webpage|page|"
          r"landing page|portfolio|game|calculator|api|server|backend|frontend|bot|project|component|form|todo|"
          r"to-do|algorithm|snippet|cli|tool|dashboard|login|signup|sign-up|clone|extension|program|regex|query|"
          r"sorting|linked list|stack|queue|tree|recursion|loop|pattern)")
_LANG = (r"(?:python|javascript|js|typescript|ts|java|html|css|c\+\+|cpp|c#|csharp|node(?:\.?js)?|react|vue|angular|"
         r"express|flask|django|fastapi|sql|php|golang|go lang|rust|kotlin|swift|bash|powershell|tailwind|bootstrap|jquery)")
_REQUEST = re.compile(rf"\b{_VERB}\b.{{0,80}}?\b(?:{_THING}|{_LANG})\b|\b(?:in|using|with) {_LANG}\b", re.I)
_FIX = re.compile(r"\b(?:fix|debug|correct|optimi[sz]e|refactor|explain|convert|translate|review|complete)\b.{0,40}\b(?:code|program|script|function|error|bug)\b", re.I)
_EDIT = re.compile(r"^\s*(?:now |also |and |please |pls |can you |could you )*(?:add|change|modify|update|fix|improve|remove|"
                   r"delete|make (?:it|the|this)|convert|rewrite|refactor|use|replace|rename|style|move|put|include|"
                   r"turn|extend|instead|it should|it must|why|the (?:button|page|code|output))\b", re.I)
_NOT_CODE = re.compile(r"\b(?:ppt|powerpoint|presentation|slides?|pdf|word document|docx|excel sheet|image|picture|photo|"
                       r"poster|logo|essay|letter|story|poem)\b", re.I)

SYSTEM = """You are WESLA's coding assistant. Write complete, working code that runs as given.
Rules:
- Put every file in its own fenced code block, and write the file's path after the language on the opening fence, for example ```html index.html or ```python app/main.py.
- A web page is index.html plus style.css and script.js in the same folder, linked with relative paths (<link rel="stylesheet" href="style.css"> and <script src="script.js"></script>). Make it look good: a clear layout, pleasant colours and spacing, and it should work on a phone too.
- Programs that read input should print a short prompt first. Python and JavaScript programs should run with no setup beyond the packages they import.
- No placeholders, no "add your code here", no TODOs, no "..." in code. Every file must be complete.
- Packages: when the code needs packages that don't come with the language, put the commands that install them in their own fenced block BEFORE the code, tagged ```{shell}, one command per line, for example pip install flask requests or npm install express pug. Only install commands there: no mkdir, cd, npm init, virtual environment or activate steps.
- After the code, put the command that starts the program in its own fenced block tagged ```{shell}, for example python main.py, node app.js or streamlit run app.py.
- WESLA shows a Run button on those command blocks and runs them on the user's computer ({system}), so write commands that work in {shell_name} there.
- For a project with several files, add a README.md that says what the project does, the packages it needs, the commands to install them and the command to run it.
- Before the code, one or two sentences on what you built. After the code, at most three short lines on how to use it.
- When the user asks to change earlier code, send every changed file in full again.
- React, Vue or Tailwind web pages (unless the user asks for a build setup such as Vite or create-react-app): write ONE index.html that loads them from a CDN so it opens directly in a browser:
  <script src="https://cdn.tailwindcss.com"></script>, <script src="https://unpkg.com/react@18/umd/react.production.min.js"></script>, <script src="https://unpkg.com/react-dom@18/umd/react-dom.production.min.js"></script>, <script src="https://unpkg.com/@babel/standalone/babel.min.js"></script>, then the components in <script type="text/babel"> ... ReactDOM.createRoot(document.getElementById("root")).render(<App />);</script>. Load each library once.
- Node.js web servers (Express): handle GET / so the home page opens, read forms with app.use(express.urlencoded({ extended: true })), keep templates in views/ with app.set("view engine", "pug") (or ejs), keep CSS and pictures in public/ served with express.static, and listen on process.env.PORT || 3000.
- Python: use io.StringIO (pandas has no pd.compat.StringIO). Give every variable a value before any if/try that might skip it (for example data = None, then check it). Streamlit apps run with "streamlit run main.py"; read input with st.text_input, st.number_input, st.file_uploader or st.text_area, and show results with st.write, st.dataframe or st.line_chart."""


def shell() -> tuple[str, str, str]:
    """(fence tag, shell name, system) for commands on this computer."""
    system = platform.system()
    if system == "Windows":
        return "powershell", "PowerShell", "Windows"
    return "bash", "the Terminal", "macOS" if system == "Darwin" else "Linux"


def system_prompt() -> str:
    tag, name, system = shell()
    return SYSTEM.replace("{shell}", tag).replace("{shell_name}", name).replace("{system}", system)


# Questions whose answer is commands to type: "check my RAM from cmd", "how do I install node", "flush dns"
_COMMANDS = re.compile(
    r"\b(?:cmd|command prompt|powershell|terminal|command line|commands?|cli|shell|bash|winget|choco|pip|npm|"
    r"install|uninstall|upgrade|update (?:python|node|pip|npm|windows|drivers?)|"
    r"(?:check|see|find|show|test|monitor|measure)\s+(?:my|the|this)?\s*(?:system|computer|pc|laptop|ram|memory|cpu|processor|gpu|"
    r"graphics|disk|drive|storage|ssd|battery|ip|network|wi-?fi|internet|speed|performance|temperature|uptime|ports?|processes|"
    r"windows version|os version|specs?)|system (?:info|information|performance|specs?)|ip address|mac address|disk space|"
    r"free space|task manager|running (?:processes|programs|apps)|open ports?|ping|traceroute|tracert|nslookup|flush ?dns|"
    r"environment variables?|path variable|clear (?:the )?cache|kill (?:a )?process|scheduled task|services?\b)", re.I)


def wants_commands(text: str) -> bool:
    return bool(_COMMANDS.search(text or ""))


def command_rules() -> str:
    """How to write commands in an answer, so they show with a Run button and run on this computer."""
    tag, name, system = shell()
    other = ("Use ```cmd instead only for Command Prompt commands (they use %VARIABLES% or dir /s). "
             if system == "Windows" else "")
    return (f"When the answer has commands to type, put them in a fenced code block tagged with their shell: ```{tag} for "
            f"{name} on this computer, which runs {system}. {other}Write commands that work on {system}. Put only the commands "
            "in the block, one per line, with no prompt (no PS> or $) and no example output, and explain them in the text. "
            "WESLA shows a Run button on these blocks and runs them right here, showing their output.")


def repair(text: str) -> tuple[str, list[str]]:
    """Clean up a small model's code answer: drop runs of repeated lines (a loop) and close a code block left open."""
    notes = []
    out = text.split("\n")
    for period in (1, 2, 3):          # a line, or a group of 2-3 lines, 4 or more times in a row -> once
        i, kept = 0, []
        while i < len(out):
            group = out[i:i + period]
            n = 1
            while out[i + n * period:i + (n + 1) * period] == group:
                n += 1
            if n >= 4 and len(group) == period and sum(len(l.strip()) for l in group) >= 12:
                kept += group
                i += n * period
                if not notes:
                    notes.append("The model started repeating itself, so WESLA cut the repeats.")
            else:
                kept.append(out[i])
                i += 1
        out = kept
    text = "\n".join(out)
    fences = [l for l in text.split("\n") if l.lstrip().startswith("```")]
    if len(fences) % 2:
        text = text.rstrip() + "\n```"
        notes.append("The answer was cut off before the code finished. Say \"continue\" or ask again for the rest.")
    return text, notes


def has_code(text: str) -> bool:
    return "```" in (text or "")


def is_code_request(text: str, history: list[tuple[str, str]] = ()) -> bool:
    """A request to write, change or fix code (not a question about a programming topic)."""
    if has_code(text):
        return True                                       # pasted code: answer with the coding model
    if _NOT_CODE.search(text) and not re.search(r"\b(?:html|css|javascript|js|python|code|website|web ?page)\b", text, re.I):
        return False
    if _REQUEST.search(text) or _FIX.search(text):
        return True
    previous = next((t for role, t in reversed(list(history)) if role == "assistant"), "")
    return has_code(previous) and len(text.split()) <= 30 and bool(_EDIT.search(text))


def messages(question: str, history: list[tuple[str, str]], guide: str = "") -> list[dict]:
    """The coding prompt: earlier turns shortened, the latest code answer kept whole so edits can build on it.

    guide is the skill guidance for this request (skills.coding_guide), added to the system prompt."""
    turns = list(history)[-6:]
    last_code = max((i for i, (role, text) in enumerate(turns) if role == "assistant" and has_code(text)), default=-1)
    out = [{"role": "system", "content": system_prompt() + ("\n\n" + guide if guide else "")}]
    for i, (role, text) in enumerate(turns):
        limit = 9000 if i == last_code else 600
        out.append({"role": role, "content": text if len(text) <= limit else text[:limit] + "\n…"})
    out.append({"role": "user", "content": question})
    return out
