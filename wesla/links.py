"""Read links the user pastes: YouTube, X/Twitter, Reddit, GitHub, Bilibili, news and other pages.

1. Agent-Reach (https://github.com/Panniantong/Agent-Reach), when installed, picks the right reader
   for the platform (yt-dlp for YouTube, public routes for X and Reddit, the GitHub API, ...).
2. Otherwise the page is fetched directly and Microsoft MarkItDown turns it into Markdown.
Results are cached for a few hours, so follow-up questions about the same link are instant.
Only public internet addresses are opened; local and private network addresses are refused.
"""
from __future__ import annotations

import hashlib
import io
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from .log import get_logger

log = get_logger("links")
URL = re.compile(r"\bhttps?://[^\s<>\"'`]+", re.I)
CACHE_TTL_S = 6 * 3600
MAX_TEXT = 60_000
PLATFORMS = {
    "youtube.com": "YouTube", "youtu.be": "YouTube", "x.com": "X (Twitter)", "twitter.com": "X (Twitter)",
    "reddit.com": "Reddit", "redd.it": "Reddit", "github.com": "GitHub", "instagram.com": "Instagram",
    "facebook.com": "Facebook", "fb.watch": "Facebook", "linkedin.com": "LinkedIn", "bilibili.com": "Bilibili",
    "b23.tv": "Bilibili", "xiaohongshu.com": "Xiaohongshu", "v2ex.com": "V2EX", "tiktok.com": "TikTok",
}
LOGIN_CHANNELS = {"Instagram": "instagram", "Facebook": "facebook", "X (Twitter)": "twitter", "Reddit": "reddit",
                  "LinkedIn": "linkedin", "Xiaohongshu": "xiaohongshu"}


class LinkError(RuntimeError):
    pass


@dataclass
class LinkContent:
    url: str
    platform: str
    title: str = ""
    author: str = ""
    published: str = ""
    text: str = ""
    reader: str = ""
    extra: list[str] = field(default_factory=list)

    def render(self, limit: int) -> str:
        head = [f"Link: {self.url}", f"Platform: {self.platform}"]
        head += [f"{k}: {v}" for k, v in (("Title", self.title), ("By", self.author), ("Published", self.published)) if v]
        body = "\n".join(head) + "\n\n" + self.text
        for part in self.extra:
            body += "\n\n" + part
        return body[:limit]


def find_urls(text: str, limit: int = 3) -> list[str]:
    urls = []
    for m in URL.finditer(text or ""):
        url = m[0].rstrip(".,;:!?)]}")
        if url not in urls:
            urls.append(url)
    return urls[:limit]


def platform_of(url: str) -> str:
    host = (urlparse(url).hostname or "").lower().removeprefix("www.").removeprefix("m.")
    for domain, name in PLATFORMS.items():
        if host == domain or host.endswith("." + domain):
            return name
    return "Web page"


def is_public(url: str) -> bool:
    """Only http(s) addresses on the public internet (no localhost, LAN or cloud metadata addresses)."""
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    try:
        infos = socket.getaddrinfo(parsed.hostname, None)
    except OSError:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not ip.is_global:
            return False
    return True


def agent_reach_path() -> str | None:
    found = shutil.which("agent-reach")
    if found:
        return found
    for candidate in (Path.home() / ".local" / "bin" / "agent-reach.exe", Path.home() / ".local" / "bin" / "agent-reach"):
        if candidate.exists():
            return str(candidate)
    return None


def _agent_reach(*args: str, timeout: int = 45) -> dict:
    exe = agent_reach_path()
    if not exe:
        raise LinkError("Agent-Reach is not installed")
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    try:
        run = subprocess.run([exe, *args], capture_output=True, timeout=timeout, env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired as exc:
        raise LinkError("the platform took too long to answer") from exc
    out = run.stdout.decode("utf-8", "replace").strip()
    try:
        return json.loads(out[out.find("{"):]) if "{" in out else {}
    except json.JSONDecodeError as exc:
        raise LinkError("Agent-Reach returned an unreadable reply") from exc


def _from_items(url: str, platform: str, data: dict) -> LinkContent:
    items = data.get("items") or []
    if not items:
        raise LinkError("no content came back")
    first = items[0]
    text = "\n\n".join(str(i.get("text") or "") for i in items if i.get("text"))
    if len(items) > 1:      # threads and comment lists: keep who said what
        text = "\n\n".join(f"{i.get('author') or 'post'}: {i.get('text') or i.get('title') or ''}" for i in items)
    return LinkContent(url=url, platform=platform, title=str(first.get("title") or ""), author=str(first.get("author") or ""),
                       published=str(first.get("published_at") or ""), text=text[:MAX_TEXT],
                       reader=f"Agent-Reach ({data.get('channel')}, {data.get('backend')})")


def _reach_error(platform: str, data: dict) -> LinkError:
    error = data.get("error") or {}
    code = str(error.get("code") or "")
    if platform in LOGIN_CHANNELS and ("LOGIN" in code or "AUTH" in code or "login" in str(error).lower()):
        return LinkError(f"{platform} only shows this to signed-in users. In a terminal, `agent-reach login "
                         f"{LOGIN_CHANNELS[platform]}` lets you sign in yourself (Agent-Reach then reuses that site's login).")
    if code == "RATE_LIMITED":
        return LinkError(f"{platform} is limiting requests right now; try again in a few minutes")
    return LinkError(error.get("message") or "the platform reader failed")


def _direct(url: str, platform: str) -> LinkContent:
    import requests
    from markitdown import MarkItDown, StreamInfo
    r = requests.get(url, timeout=15, stream=True, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36",
        "Accept-Language": "en-IN,en;q=0.9"})
    r.raise_for_status()
    data = r.raw.read(5_000_000, decode_content=True)
    kind = (r.headers.get("content-type") or "").split(";")[0].strip().lower()
    ext = {"application/pdf": ".pdf", "text/plain": ".txt", "application/json": ".json"}.get(kind, ".html")
    result = MarkItDown(enable_plugins=False).convert_stream(io.BytesIO(data), stream_info=StreamInfo(
        extension=ext, mimetype=kind or None, url=url, charset=r.encoding))
    text = (result.markdown or "").strip()
    if len(text) < 80:
        raise LinkError("the page has almost no readable text (it may need a login or JavaScript)")
    return LinkContent(url=url, platform=platform, title=(result.title or "").strip(), text=text[:MAX_TEXT],
                       reader="direct fetch + MarkItDown")


class LinkReader:
    def __init__(self, cache_dir: str | Path):
        self.cache = Path(cache_dir)
        self.cache.mkdir(parents=True, exist_ok=True)

    def _cache_file(self, url: str) -> Path:
        return self.cache / (hashlib.sha256(url.encode()).hexdigest()[:24] + ".json")

    def read(self, url: str) -> LinkContent:
        path = self._cache_file(url)
        if path.exists() and time.time() - path.stat().st_mtime < CACHE_TTL_S:
            return LinkContent(**json.loads(path.read_text(encoding="utf-8")))
        if not is_public(url):
            raise LinkError("WESLA only opens public internet links, not local or private network addresses")
        platform = platform_of(url)
        content, problems = None, []
        if platform == "Web page":
            # ordinary pages are fetched here first, so the address is not sent to an outside reader
            try:
                content = _direct(url, platform)
            except Exception as exc:
                problems.append(LinkError(str(exc)))
        if content is None and agent_reach_path():
            try:
                data = _agent_reach("read", url)
                if data.get("ok"):
                    content = _from_items(url, platform, data)
                else:
                    problems.append(_reach_error(platform, data))
            except LinkError as exc:
                problems.append(exc)
        if content is None and platform not in LOGIN_CHANNELS and platform != "Web page":
            try:
                content = _direct(url, platform)
            except Exception as exc:
                problems.append(LinkError(str(exc)))
        if content is None:
            raise problems[0] if problems else LinkError("the link could not be opened")
        if platform == "YouTube":
            # captions make answers about the video itself possible; best effort, YouTube often rate-limits them
            try:
                subs = _agent_reach("youtube", "subtitle", url, "--lang", "en,en-orig,hi,te,ta", timeout=25)
                text = " ".join(str(i.get("text") or "") for i in subs.get("items") or [])
                if subs.get("ok") and text.strip():
                    content.extra.append("Transcript (captions):\n" + text[:20_000])
            except LinkError:
                pass
        path.write_text(json.dumps(asdict(content)), encoding="utf-8")
        log.info("read %s via %s (%d chars)", url, content.reader, len(content.text))
        return content


_FOLLOW_UP = re.compile(r"\b(?:this|that|the|above|same)\s+(?:video|link|post|tweet|page|article|site|website|movie|film|"
                        r"reel|thread|repo|repository|channel|song|news|story|url)\b", re.I)


def follow_up_url(question: str, history: list[tuple[str, str]]) -> str | None:
    """A question about a link pasted in one of the last two user messages ("who is the hero in this movie?")."""
    if find_urls(question):
        return None
    words = len(question.split())
    refers = _FOLLOW_UP.search(question) or (words <= 9 and re.search(r"\b(?:it|its|this|that|he|she|they)\b", question, re.I))
    if not refers:
        return None
    users = [text for role, text in history if role == "user"][-2:]
    for text in reversed(users):
        urls = find_urls(text)
        if urls:
            return urls[0]
    return None
