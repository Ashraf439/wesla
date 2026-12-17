"""Skills: expert guidance from open-source agent-skill collections, fitted to WESLA's small local models.

The skill repositories live in data/skills (text files only, all MIT or Apache-2.0):
anthropics/skills, obra/superpowers, mattpocock/skills, addyosmani/agent-skills, jezweb/claude-skills,
Leonxlnx/taste-skill, nextlevelbuilder/ui-ux-pro-max-skill, zarazhangrui/frontend-slides, hugohe3/ppt-master.

Those skills are written for large models and run to thousands of words, too much for a 3B model's
context. So WESLA does three things:
- Picks the one or two skills that fit the request (by name and description) and keeps only their rules:
  headings, bullet points and short imperative lines, a digest of about 1,500 characters.
- For web pages and app UI, picks a concrete design system from UI UX Pro Max's database (194 product
  types with a colour palette, style and layout pattern, plus 74 font pairings), so the model writes
  real hex values and fonts instead of guessing.
- Adds a short, fixed set of rules distilled from the most useful skills (frontend-design, systematic
  debugging, test-driven development) that always apply to their kind of request.
"""
from __future__ import annotations

import csv
import logging
import math
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

log = logging.getLogger(__name__)

from .home import data_dir as _home_data
ROOT = _home_data() / "skills"     # downloaded from Settings (setup_jobs.install_skills)
# skills about tools WESLA doesn't have (paid services, Claude's own API, chat apps) are never picked
SKIP = re.compile(r"claude-api|slack|academy|discernment|cloudflare|shopify|wordpress|vercel|stripe|"
                  r"supabase|aws|azure|gcp|firebase|hubspot|xero|notion|linear|jira|elevenlabs|"
                  r"handoff|skill-creator|writing-skills|using-superpowers|mcp-builder|internal-comms", re.I)
STOP = set("a an and are as at be by for from how i in into is it make me my of on or so that the this to "
           "use using we what when with you your can do write create build give need want please new".split())

WEB = re.compile(r"\b(?:html|css|web ?site|web ?page|landing|portfolio|frontend|front-end|ui|ux|dashboard|"
                 r"react|vue|svelte|tailwind|component|layout|design|page|form|navbar|hero)\b", re.I)
FIX = re.compile(r"\b(?:fix|bug|error|debug|broken|not working|doesn'?t work|crash|exception|traceback|fails?)\b", re.I)
# skills that suit a one-shot answer from a local model, by the kind of request
POOLS = {
    "code": {"accessibility-engineering", "api-and-interface-design", "code-review-and-quality", "code-simplification",
             "frontend-ui-engineering", "performance-optimization", "security-and-hardening",
             "design-taste-frontend", "react-patterns", "shadcn-ui", "tailwind-theme-builder", "landing-page",
             "product-showcase", "responsiveness-check", "vitest", "diagnosing-bugs", "codebase-design",
             "domain-modeling", "web-artifacts-builder", "algorithmic-art", "webapp-testing", "google-apps-script",
             "db-seed", "color-palette", "canvas-design"},
    "document": {"docx", "pdf", "doc-coauthoring", "proposal-writer", "resume-cover-letter", "strategy-document",
                 "award-application", "project-docs", "us-business-english", "xlsx"},
    "slides": {"ppt-master", "frontend-slides", "slides", "pptx", "theme-factory"},
}
GENERIC = set("page website site web html css js javascript app application landing dashboard ui ux design "
              "simple modern beautiful responsive project code build template shop store online "
              "best practice practices pattern patterns guideline guidelines good clean".split())
SYNONYMS = {"coffee": "cafe", "café": "cafe", "photographer": "photography", "hospital": "clinic medical",
            "doctor": "clinic medical", "dentist": "dental clinic", "gym": "fitness", "school": "education",
            "college": "education university", "shop": "e-commerce", "store": "e-commerce", "clothing": "fashion e-commerce", "clothes": "fashion e-commerce", "blog": "blog",
            "pizza": "restaurant food", "cake": "bakery", "salon": "beauty salon", "lawyer": "legal law"}
BLAND_FONTS = {"Inter", "Roboto", "Arial", "Open Sans"}
TEST = re.compile(r"\b(?:tests?|pytest|unittest|jest|tdd|test cases?)\b", re.I)

FRONTEND = """Design rules (from Anthropic's frontend-design and the taste skill):
- Pick one clear visual direction that suits the subject before coding, and carry it through every part.
- Use the palette and fonts given below through CSS variables (:root { --primary: ...; }). One dominant colour with a sharp accent beats many equal colours.
- Load the fonts with the given Google Fonts import. Never fall back to plain Arial, Inter or Roboto as the look.
- Give the page depth: a subtle gradient, pattern or layered background, not flat white everywhere.
- Real content for the subject (names, prices, text), never lorem ipsum.
- One well-made entrance animation at most, and respect prefers-reduced-motion.
- Avoid the generic look: purple gradients on white, every section as identical rounded cards, emoji as icons.
- Accessible: text contrast at least 4.5:1, visible keyboard focus, labels on form fields, alt text on images.
- Responsive: works from 360px phones to wide screens (flex/grid, no fixed widths)."""

DEBUG = """Debugging rules (from obra/superpowers systematic-debugging):
- Read the error message and traceback fully; it usually names the file, line and cause.
- Find the root cause before changing code. Say in one sentence what is wrong and why.
- Make the smallest change that fixes the cause, not the symptom. Do not rewrite unrelated parts.
- Send the full corrected file, and say how to check that it now works."""

TDD = """Testing rules (from obra/superpowers test-driven-development):
- Write the tests first from the requirements: normal cases, edge cases (empty, zero, negative, large) and error cases.
- Each test checks one behaviour and has a clear name. Tests must not depend on each other.
- Then write the code that makes all the tests pass, and show how to run the tests."""

CODE = """Engineering rules (from addyosmani/agent-skills and mattpocock/skills):
- Understand the goal first; if the request is ambiguous, pick the most likely meaning and say so in one line.
- Plan the files before writing them; keep each file focused on one job.
- Handle bad input and errors with clear messages instead of crashing.
- Clear names, short functions, and comments only where the reason is not obvious."""


@dataclass
class Skill:
    name: str
    description: str
    repo: str
    path: Path
    words: dict[str, int] = field(default_factory=dict)

    def digest(self, limit: int = 1500) -> str:
        """The skill's rules without its examples, code and tables, short enough for a small model."""
        text = self.path.read_text(encoding="utf-8", errors="replace")
        text = re.sub(r"\A---.*?---\s*", "", text, flags=re.S)          # frontmatter
        text = re.sub(r"```.*?```", "", text, flags=re.S)               # code examples
        keep: list[str] = []
        for line in text.splitlines():
            line = line.rstrip()
            if not line.strip() or line.lstrip().startswith(("|", ">", "<", "![", "---")):
                continue
            if re.match(r"\s*(?:#{1,4} |[-*] |\d+\. )", line) or (len(line) < 160 and re.match(
                    r"\s*(?:Always|Never|Do not|Don't|Use|Avoid|Prefer|Make|Keep|Write|Check|Start|Before|After)\b", line)):
                keep.append(re.sub(r"\*\*|__|`", "", line))
        out, size = [], 0
        for line in keep:
            if size + len(line) > limit:
                break
            out.append(line)
            size += len(line) + 1
        return "\n".join(out)


def _tokens(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z][a-z0-9+#.-]{1,}", text.lower()) if w not in STOP]


def builtin() -> set[str]:
    """The 9 repositories WESLA comes with; any other one was added by the user."""
    from .setup_jobs import SKILL_REPOS
    return set(SKILL_REPOS)


@lru_cache(maxsize=1)
def library() -> list[Skill]:
    skills = []
    if not ROOT.exists():
        return skills
    for path in sorted(ROOT.rglob("SKILL.md")):
        if "/." in path.as_posix().replace(ROOT.as_posix(), "") and ".claude/skills" not in path.as_posix():
            continue
        head = path.read_text(encoding="utf-8", errors="replace")[:3000]
        name = (re.search(r"^name:\s*['\"]?(.+?)['\"]?\s*$", head, re.M) or [None, path.parent.name])[1].strip()
        desc = (re.search(r"^description:\s*['\"]?(.+?)['\"]?\s*$", head, re.M) or [None, ""])[1].strip()
        repo = path.relative_to(ROOT).parts[0].replace("_", "/", 1)
        if repo.endswith(".new"):
            continue                                                    # a download still being unpacked
        if repo in builtin() and (SKIP.search(name) or SKIP.search(path.as_posix().split("/skills/")[-1])):
            continue
        if any(s.name == name and s.description == desc for s in skills):
            continue                                                    # same skill shipped twice in one repo
        skill = Skill(name, desc, repo, path)
        for w in _tokens(name.replace("-", " ")) * 3 + _tokens(desc):
            skill.words[w] = skill.words.get(w, 0) + 1
        skills.append(skill)
    log.info("skills: %d indexed from %s", len(skills), ROOT)
    return skills


def match(text: str, limit: int = 2, minimum: float = 6.0, pool: str = "code") -> list[Skill]:
    """The skills whose name and description best fit the request (tf-idf over the words they share)."""
    # the user's own skills (from repositories they added) are always candidates
    own = builtin()
    skills = [s for s in library() if s.name in POOLS.get(pool, ()) or s.repo not in own] if pool else library()
    if not skills:
        return []
    df: dict[str, int] = {}
    for s in skills:
        for w in s.words:
            df[w] = df.get(w, 0) + 1
    query = set(_tokens(text))
    scored = []
    for s in skills:
        shared = [w for w in query if w in s.words]
        score = sum(min(s.words[w], 4) * math.log(1 + len(skills) / df[w]) for w in shared)
        if score >= minimum and len(shared) >= 2:
            scored.append((score, s))
    scored.sort(key=lambda p: -p[0])
    return [s for _, s in scored[:limit]]


# ---------- design systems (UI UX Pro Max database) ----------
def _data_dir() -> Path | None:
    found = sorted(ROOT.glob("*ui-ux-pro-max*/**/data/products.csv"))
    return found[0].parent if found else None


@lru_cache(maxsize=1)
def _tables() -> tuple[list[dict], dict[str, dict], list[dict]]:
    folder = _data_dir()
    if not folder:
        return [], {}, []
    read = lambda name: list(csv.DictReader((folder / name).open(encoding="utf-8", errors="replace")))
    products, colors, fonts = read("products.csv"), read("colors.csv"), read("typography.csv")
    return products, {c["Product Type"]: c for c in colors}, fonts


def _stem(w: str) -> str:
    return w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w


def _best(rows: list[dict], text: str, fields: tuple[str, ...], generic: set[str] = frozenset()) -> dict | None:
    """The row sharing the rarest words with the text (words common to many rows count for little)."""
    sets = [{_stem(w) for w in _tokens(" ".join(row.get(f, "") for f in fields).replace("/", " "))} for row in rows]
    df: dict[str, int] = {}
    for words in sets:
        for w in words:
            df[w] = df.get(w, 0) + 1
    words = _tokens(text)
    words += [x for w in words for x in SYNONYMS.get(w, "").split()]
    query = {_stem(w) for w in words} - generic
    best, top = None, 0.0
    for row, words in zip(rows, sets):
        score = sum(math.log(1 + len(rows) / df[w]) for w in query & words)
        if score > top:
            best, top = row, score
    return best


def design_system(text: str) -> dict | None:
    """A palette, style, layout pattern and font pairing that fit what the page is for."""
    products, colors, fonts = _tables()
    if not products:
        return None
    product = _best(products, text, ("Product Type", "Keywords"), GENERIC) or products[0]
    palette = colors.get(product["Product Type"], {})
    mood = " ".join([product.get("Product Type", ""), product.get("Keywords", ""), product.get("Primary Style Recommendation", "")])
    retro = re.search(r"retro|arcade|pixel|8-bit|game", mood + text, re.I)
    distinct = [f for f in fonts if f.get("Heading Font") not in BLAND_FONTS
                and (retro or not re.search(r"pixel|retro|8-bit|arcade", f.get("Mood/Style Keywords", ""), re.I))] or fonts
    pairing = _best(distinct, mood, ("Mood/Style Keywords", "Best For"), GENERIC) or distinct[0]
    return {
        "product": product["Product Type"],
        "style": product.get("Primary Style Recommendation", ""),
        "pattern": product.get("Landing Page Pattern", ""),
        "considerations": product.get("Key Considerations", ""),
        "colors": {k: palette.get(v, "") for k, v in [("primary", "Primary"), ("on_primary", "On Primary"),
                    ("secondary", "Secondary"), ("accent", "Accent"), ("background", "Background"),
                    ("foreground", "Foreground"), ("card", "Card"), ("muted", "Muted"),
                    ("muted_text", "Muted Foreground"), ("border", "Border")] if palette.get(v)},
        "heading_font": pairing.get("Heading Font", ""),
        "body_font": pairing.get("Body Font", ""),
        "font_import": pairing.get("CSS Import", ""),
    }


def design_brief(ds: dict) -> str:
    colours = "; ".join(f"--{k.replace('_', '-')}: {v}" for k, v in ds["colors"].items())
    return (f"Design system for this page (from the UI UX Pro Max database, product type \"{ds['product']}\"):\n"
            f"- Style: {ds['style']}. Layout: {ds['pattern']}.\n"
            f"- Colours: {colours}\n"
            f"- Fonts: headings {ds['heading_font']}, body {ds['body_font']}. In style.css start with: {ds['font_import']}\n"
            f"- Keep in mind: {ds['considerations']}")


def coding_guide(text: str) -> tuple[str, list[str]]:
    """Extra system-prompt text for a coding request, and the names of the skills it used."""
    parts, used = [CODE], []
    other_language = re.search(r"\b(?:python|java|c\+\+|cpp|c#|golang|rust|php|ruby|kotlin|swift|sql|bash)\b", text, re.I)
    if WEB.search(text) or (not other_language and re.search(r"\b(?:app|game|todo|to-do|calculator|quiz|timer|clock)\b", text, re.I)):
        parts.append(FRONTEND)
        used.append("frontend-design")
        ds = design_system(text)
        if ds:
            parts.append(design_brief(ds))
            used.append(f"ui-ux-pro-max ({ds['product']})")
    if FIX.search(text):
        parts.append(DEBUG)
        used.append("systematic-debugging")
    if TEST.search(text):
        parts.append(TDD)
        used.append("test-driven-development")
    budget = 2600 - sum(map(len, parts))
    own = builtin()
    # the user's own skills first: they added them to be used, so they always get room
    for skill in sorted(match(text, pool="code"), key=lambda s: s.repo in own):
        mine = skill.repo not in own
        if skill.name in {"frontend-design", "systematic-debugging", "test-driven-development"} or (budget < 500 and not mine):
            continue
        digest = skill.digest(max(700, min(1400, budget)) if mine else min(1400, budget))
        if len(digest) > 200:
            parts.append(f"Skill \"{skill.name}\" (from {skill.repo}):\n{digest}")
            used.append(skill.name)
            budget -= len(digest)
    return "\n\n".join(parts), used


def answer_guide(text: str) -> tuple[str, list[str]]:
    """For an ordinary question: a skill from a repository the user added, when one clearly fits."""
    own = builtin()
    candidates = [s for s in match(text, limit=3, minimum=8.0, pool="") if s.repo not in own]
    if not candidates:
        return "", []
    skill = candidates[0]
    digest = skill.digest(900)
    if len(digest) < 120:
        return "", []
    return f"Follow this skill where it applies (\"{skill.name}\", from {skill.repo}):\n{digest}", [skill.name]


def slide_theme(topic: str) -> dict | None:
    """Colours for a slide deck that suit its topic, from the same database."""
    ds = design_system(topic)
    return ds and ds["colors"] and ds
