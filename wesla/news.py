"""Official newsroom feeds, cached independently from the chat model."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import json
import logging
from pathlib import Path
import re
from threading import Event, Lock, Thread
import time
from urllib.parse import urljoin, urlsplit

from lxml import etree, html
import requests

log = logging.getLogger(__name__)
DAY = 86400
UK = "https://www.gov.uk/government/organisations/"
AIR = "https://newsonair.gov.in/category/"
FEEDS = [
    ("Akashvani", "India", AIR + "national/feed/"),
    ("Akashvani", "India", AIR + "regional-news/feed/"),
    ("Akashvani", "Finance", AIR + "business/feed/"),
    ("Akashvani", "World", AIR + "international/feed/"),
    ("Akashvani", "Culture & sport", AIR + "sports/feed/"),
    ("Reserve Bank of India", "Finance", "https://www.rbi.org.in/pressreleases_rss.xml"),
    ("OpenAI", "AI", "https://openai.com/news/rss.xml"),
    ("Google AI", "AI", "https://blog.google/innovation-and-ai/technology/ai/rss/"),
    ("Google DeepMind", "AI", "https://deepmind.google/blog/rss.xml"),
    ("AWS Machine Learning", "AI", "https://aws.amazon.com/blogs/machine-learning/feed/"),
    ("NVIDIA", "Technology", "https://blogs.nvidia.com/feed/"),
    ("South African Government News", "World", "https://www.sanews.gov.za/rss.xml"),
    ("WHO Africa", "Health", "https://www.afro.who.int/rss.xml"),
    ("Bank of Japan", "Finance", "https://www.boj.or.jp/en/rss/whatsnew.xml"),
    ("UN News", "World", "https://news.un.org/feed/subscribe/en/news/all/rss.xml"),
    ("European Parliament", "Foreign affairs", "https://www.europarl.europa.eu/rss/doc/press-releases/en.xml"),
    ("WHO", "Health", "https://www.who.int/rss-feeds/news-english.xml"),
    ("UK Health Department", "Health", UK + "department-of-health-and-social-care.atom"),
    ("UK Education Department", "Education", UK + "department-for-education.atom"),
    ("UK Foreign Office", "Foreign affairs", UK + "foreign-commonwealth-development-office.atom"),
    ("European Central Bank", "Finance", "https://www.ecb.europa.eu/rss/press.html"),
    ("US Federal Reserve", "Finance", "https://www.federalreserve.gov/feeds/press_all.xml"),
    ("Reserve Bank of Australia", "Finance", "https://www.rba.gov.au/rss/rss-cb-media-releases.xml"),
    ("NASA", "Science", "https://www.nasa.gov/feed/"),
    ("European Space Agency", "Science", "https://www.esa.int/rss/latest-news-homepage.rss"),
    ("US National Science Foundation", "Science", "https://www.nsf.gov/rss/rss_www_news.xml"),
    ("European Environment Agency", "Environment", "https://www.eea.europa.eu/en/newsroom/news/rss.xml"),
    ("UK Technology Department", "Technology", UK + "department-for-science-innovation-and-technology.atom"),
    ("UK Culture & Sport Department", "Culture & sport", UK + "department-for-culture-media-and-sport.atom"),
]
TOPICS = {
    "AI": r"ai|artificial intelligence|machine learning|generative ai|llms?|chatgpt|gemini|openai|anthropic",
    "Health": r"health|disease|vaccine|hospital|outbreak|malaria|cholera",
    "Education": r"education|schools?|students?|teachers?|literacy",
    "Environment": r"climate|environment|emissions|drought|biodiversity",
    "Finance": r"economy|trade|inflation|economic|banking",
    "Technology": r"artificial intelligence|digital|cyber|technology",
    "Foreign affairs": r"security council|conflict|ceasefire|peace|sanctions|diplomacy",
}


def timestamp(value, zone=None):
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        dt = parsedate_to_datetime(value)
    if dt.tzinfo is None and zone:
        dt = dt.replace(tzinfo=zone)
    if dt.tzinfo is None:
        raise ValueError("Missing timezone")
    return int(dt.timestamp())


def parse_feed(feed, raw, now):
    publisher, topic, origin = feed
    root = etree.fromstring(raw, etree.XMLParser(resolve_entities=False, no_network=True))
    if etree.QName(root).localname not in ("rss", "feed", "RDF"):
        raise ValueError("Expected a newsroom feed")
    for entry in root.xpath('//*[local-name()="item" or local-name()="entry"]'):
        fields = {etree.QName(e).localname: e for e in entry if isinstance(e.tag, str)}
        def field(key):
            return "".join(fields[key].itertext()).strip() if key in fields else ""

        published = field("pubDate") or field("published") or field("date")
        try:
            # RBI publishes local times without a UTC offset.
            zone = timezone(timedelta(hours=5, minutes=30)) if publisher == "Reserve Bank of India" else None
            at = timestamp(published or field("updated"), zone)
            link = fields["link"]
            url = urljoin(origin, link.get("href") or field("link"))
            location = urlsplit(url)
            if origin.startswith(UK) and not location.path.startswith(("/government/news/", "/government/speeches/")):
                continue
            if not now - DAY < at <= now or location.scheme != "https" or location.netloc != urlsplit(origin).netloc:
                continue
        except (KeyError, ValueError, TypeError, OverflowError):
            continue
        title = " ".join(field("title").split())
        body = field("description") or field("summary") or field("encoded")
        if not title or url == origin:
            continue
        fragment = html.fragment_fromstring(body or " ", create_parent=True)
        for el in fragment.xpath(".//script|.//style"):
            el.drop_tree()
        summary = " ".join(fragment.text_content().split())
        if len(summary) > 260:
            summary = summary[:257].rsplit(" ", 1)[0] + "…"
        image = next((e.get("url") for e in entry if e.get("url") and
                      (e.get("type", "").startswith("image/") or e.get("medium") == "image" or str(e.tag).endswith("thumbnail"))), "")
        if not image:
            images = html.fragment_fromstring(field("encoded") or body or " ", create_parent=True).xpath(".//img/@src")
            image = images[0] if images else ""
        category = topic
        if topic in ("World", "Foreign affairs", "India", "Technology"):
            category = next((k for k, pattern in TOPICS.items() if re.search(r"\b(?:" + pattern + r")\b", title, re.I)), topic)
        india = (origin.startswith(AIR) and topic != "World") or publisher == "Reserve Bank of India" or bool(
            re.search(r"\bindia(?:n|ns)?\b", title, re.I))
        ai = category == "AI" or bool(re.search(r"\b(?:" + TOPICS["AI"] + r")\b", title, re.I))
        yield dict(india=india, ai=ai, title=title, summary=summary if summary != title else "", source=publisher, url=url,
                   topic=category, at=at, updated=not published, image=image if image.startswith("https://") else "")


def enrich(item):
    """Fill gaps from the linked publisher page only."""
    try:
        with requests.get(item["url"], timeout=(3, 5), allow_redirects=False, stream=True) as page:
            if page.status_code != 200 or "text/html" not in page.headers.get("Content-Type", ""):
                return
            head = html.fromstring(next(page.iter_content(131072)))
            for key, selector in (
                ("image", '//meta[@property="og:image"]/@content'),
                ("summary", '//meta[@name="description" or @property="og:description"]/@content'),
            ):
                values = head.xpath(selector)
                if key == "image" and item["source"] == "Akashvani":
                    values = head.xpath('//img[contains(@class,"attachment-full")]/@src') or values
                if item[key] or not values:
                    continue
                value = " ".join(values[0].split())
                if key == "image":
                    image = urljoin(item["url"], value)
                    if image.startswith("https://") and not re.search(r"logo|default|opengraph|govuk", image, re.I):
                        item[key] = image
                elif value != item["title"]:
                    item[key] = value if len(value) <= 260 else value[:257] + "..."
    except (requests.RequestException, ValueError, StopIteration, etree.ParserError):
        return


def fetch(feed):
    response = requests.get(feed[2], timeout=(4, 10), allow_redirects=False)
    if response.status_code == 404 and "?paged=" in feed[2]:
        return []
    response.raise_for_status()
    return list(parse_feed(feed, response.content, time.time()))


class News:
    def __init__(self, directory):
        self.path = Path(directory) / "news.json"
        self.lock = Lock()
        self.stop = Event()
        self.loading = False
        self.next_check = 0
        self.data = {"stories": [], "checked": 0, "failed": 0}
        try:
            saved = json.loads(self.path.read_text(encoding="utf8"))
            if isinstance(saved, dict) and isinstance(saved.get("stories"), list) and "checked" in saved:
                self.data = saved
        except (OSError, ValueError):
            pass

    def refresh(self):
        with self.lock:
            if self.loading:
                return
            self.loading = True
        try:
            stories = {item["url"]: item for item in self.data["stories"]
                       if item["at"] > time.time() - DAY}
            failures = 0
            def publish(checked):
                ordered = sorted(stories.values(), key=lambda row: -row["at"])
                unique = {}
                now = time.time()
                for row in ordered:
                    if now - DAY < row["at"] <= now:
                        unique.setdefault(row["title"].casefold(), row)
                rows = sorted(unique.values(), key=lambda row: not row.get("india"))
                self.data = dict(stories=rows, checked=checked, failed=failures)
                return rows

            # Keep the first page usable if a later page fails. Each feed has
            # its own cursor; overlapping Indian categories share article URLs.
            deadline = time.monotonic() + 90
            with ThreadPoolExecutor(max_workers=10) as pool:
                tasks = {pool.submit(fetch, feed): (feed, 1, set()) for feed in FEEDS}
                while tasks:
                    task = next(as_completed(tasks))
                    feed, page, seen = tasks.pop(task)
                    try:
                        batch = task.result()
                    except Exception as exc:
                        failures += 1
                        log.warning("News feed %s page %s unavailable: %s", feed[2], page, exc)
                        continue
                    new_urls = {item["url"] for item in batch} - seen
                    if not new_urls:
                        continue
                    for item in batch:
                        previous = stories.get(item["url"])
                        if previous:
                            if previous["at"] == item["at"] and previous["title"] == item["title"]:
                                for key in ("image", "summary"):
                                    item[key] = item[key] or previous[key]
                            if previous.get("india") and not item.get("india") and previous["at"] >= item["at"]:
                                continue
                        stories[item["url"]] = item
                    publish(self.data["checked"])
                    if feed[2].startswith(AIR) and not self.stop.is_set():
                        if time.monotonic() >= deadline:
                            failures += 1
                            continue
                        following = (*feed[:2], feed[2] + f"?paged={page + 1}")
                        tasks[pool.submit(fetch, following)] = (feed, page + 1, seen | new_urls)
            now = int(time.time())
            rows = publish(now)
            enriched = [dict(row) for row in rows]
            missing = [row for row in enriched if not row["image"] or not row["summary"]]
            if self.stop.is_set():                 # WESLA is quitting: don't start new work
                return
            try:
                with ThreadPoolExecutor(max_workers=8) as pool:
                    missing.sort(key=lambda row: (not row.get("india"), not row.get("ai"), bool(row["summary"])))
                    list(pool.map(enrich, missing[:72]))
            except RuntimeError:                   # "cannot schedule new futures after interpreter shutdown"
                if self.stop.is_set():
                    return
                raise
            self.data = dict(stories=enriched, checked=now, failed=failures)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data), encoding="utf8")
            tmp.replace(self.path)
        finally:
            self.loading = False

    def run(self):
        while not self.stop.is_set():
            started = time.monotonic()
            try:
                self.refresh()
            except Exception:
                log.exception("News refresh failed")
            period = 120 if self.data["failed"] == len(FEEDS) else 3600
            delay = max(1, period - (time.monotonic() - started))
            self.next_check = int(time.time() + delay)
            self.stop.wait(delay)

    def snapshot(self):
        data = self.data
        now = time.time()
        return {**data, "next_check": self.next_check, "loading": self.loading, "total":len(FEEDS),
                "stories":[s for s in data["stories"] if now - DAY < s["at"] <= now]}


def install(app, directory):
    news = News(directory)
    app.get("/api/news")(news.snapshot)
    worker = Thread(target=news.run, name="wesla-news", daemon=True)
    worker.start()
    return news
