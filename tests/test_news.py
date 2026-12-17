from wesla import news

FEED = ("Publisher", "World", "https://news.example.org/feed")
NOW = 1767225600


def rss(url="/article", date="Wed, 31 Dec 2025 18:00:00 GMT"):
    return f"""<rss><channel><item><title>Schools reopen</title>
    <link>{url}</link><pubDate>{date}</pubDate>
    <description><![CDATA[<p>New term</p><script>bad()</script>]]></description>
    </item></channel></rss>""".encode()


def test_feed_boundary_and_domain():
    story, = news.parse_feed(FEED, rss(), NOW)
    assert story["topic"] == "Education"
    assert story["summary"] == "New term"
    assert story["url"] == "https://news.example.org/article"
    for url in ["http://news.example.org", "https://news.example.org.evil.org/", "//other.org"]:
        assert not list(news.parse_feed(FEED, rss(url), NOW))
    for date in ["bad", "2026-01-01T00:00:01Z", "2025-12-31T00:00:00Z"]:
        assert not list(news.parse_feed(FEED, rss(date=date), NOW))


def test_atom_update():
    raw = b"""<feed xmlns="http://www.w3.org/2005/Atom"><entry>
    <title>Report</title><link href="/item"/><updated>2025-12-31T19:00:00Z</updated>
    <summary>Details</summary></entry></feed>"""
    story, = news.parse_feed(FEED, raw, NOW)
    assert story["updated"] and story["summary"] == "Details"


def test_cache_expiry_and_failures(tmp_path, monkeypatch):
    monkeypatch.setattr(news.time, "time", lambda: NOW)
    monkeypatch.setattr(news, "FEEDS", [FEED, FEED])
    monkeypatch.setattr(news, "fetch", lambda feed: list(news.parse_feed(feed, rss(), NOW)))
    monkeypatch.setattr(news, "enrich", lambda item: None)
    news.News(tmp_path).refresh()
    service = news.News(tmp_path)
    assert len(service.snapshot()["stories"]) == 1

    def offline(feed):
        raise ConnectionError()

    monkeypatch.setattr(news, "fetch", offline)
    service.refresh()
    assert service.snapshot()["failed"] == 2
    assert len(service.snapshot()["stories"]) == 1
    monkeypatch.setattr(news.time, "time", lambda: NOW + 86400)
    assert not service.snapshot()["stories"]


def test_refresh_on_start_and_hourly(tmp_path, monkeypatch):
    service = news.News(tmp_path)
    calls = []
    monkeypatch.setattr(service, "refresh", lambda: calls.append("refresh"))
    monkeypatch.setattr(news.time, "monotonic", lambda: 42)

    def wait(seconds):
        calls.append(seconds)
        service.stop.set()

    monkeypatch.setattr(service.stop, "wait", wait)
    service.run()
    assert calls == ["refresh", 3600]



def test_india_and_ai_can_overlap():
    raw = rss().replace(b"Schools reopen", b"AI research programme opens")
    feed = ("Akashvani", "India", news.AIR + "national/feed/")
    story, = news.parse_feed(feed, raw, NOW)
    assert story["india"] and story["ai"] and story["topic"] == "AI"
    other, = news.parse_feed(FEED, rss(), NOW)
    assert not other["india"] and not other["ai"]


def test_rbi_local_time_only_for_rbi():
    raw = rss(date="Wed, 31 Dec 2025 23:30:00")
    feed = ("Reserve Bank of India", "Finance", "https://www.rbi.org.in/pressreleases_rss.xml")
    story, = news.parse_feed(feed, raw, NOW)
    assert story["at"] == NOW - 6 * 3600
    assert not list(news.parse_feed(FEED, raw, NOW))


def test_akashvani_featured_photo(monkeypatch):
    class Article:
        status_code = 200
        headers = {"Content-Type": "text/html"}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def iter_content(self, size):
            yield b'<img src="/logo.png"><img class="attachment-full size-full" src="/article.jpg">'

    monkeypatch.setattr(news.requests, "get", lambda *a, **kw: Article())
    item = dict(source="Akashvani", url="https://newsonair.gov.in/story/", image="", summary="Text")
    news.enrich(item)
    assert item["image"] == "https://newsonair.gov.in/article.jpg"


def test_pages_stop_at_duplicate_and_keep_partial_results(tmp_path, monkeypatch):
    feed = ("Akashvani", "India", news.AIR + "national/feed/")
    monkeypatch.setattr(news, "FEEDS", [feed])
    monkeypatch.setattr(news.time, "time", lambda: NOW)
    monkeypatch.setattr(news, "enrich", lambda item: None)
    calls = []

    def page(source):
        calls.append(source[2])
        assert len(calls) <= 3
        number = min(len(calls), 2)
        raw = rss(f"/story-{number}").replace(b"Schools reopen", f"Story {number}".encode())
        return list(news.parse_feed(source, raw, NOW))

    monkeypatch.setattr(news, "fetch", page)
    service = news.News(tmp_path)
    service.refresh()
    assert calls == [feed[2], feed[2] + "?paged=2", feed[2] + "?paged=3"]
    assert len(service.snapshot()["stories"]) == 2
    assert service.snapshot()["failed"] == 0

    def offline(source):
        if "?paged" in source[2]:
            raise ConnectionError()
        return list(news.parse_feed(source, rss(), NOW))

    monkeypatch.setattr(news, "fetch", offline)
    service.refresh()
    assert service.snapshot()["failed"] == 1
    assert len(service.snapshot()["stories"]) == 3
