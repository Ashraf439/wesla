"""Pasted links (Agent-Reach / MarkItDown), MarkItDown file conversion and several-file answers."""
import io
import json

import pytest

from wesla import links
from wesla.attachments import extract
from wesla.workspace_ui import wants_overview


def test_find_urls_and_platforms():
    text = "https://youtu.be/5YTGk1hUZyo?si=NqK4_WSyPt7vvHxA analyze this. Also see (https://x.com/someone)."
    assert links.find_urls(text) == ["https://youtu.be/5YTGk1hUZyo?si=NqK4_WSyPt7vvHxA", "https://x.com/someone"]
    assert links.platform_of("https://www.youtube.com/watch?v=1") == "YouTube"
    assert links.platform_of("https://m.reddit.com/r/india") == "Reddit"
    assert links.platform_of("https://www.who.int/x") == "Web page"


@pytest.mark.parametrize("url", ["http://127.0.0.1:7860/api/overview", "http://localhost/", "http://192.168.1.1/",
                                 "http://169.254.169.254/latest/meta-data", "file:///C:/Windows/win.ini"])
def test_private_addresses_are_refused(url, tmp_path):
    assert not links.is_public(url)
    with pytest.raises(links.LinkError, match="public internet"):
        links.LinkReader(tmp_path).read(url)


def test_follow_up_questions_reuse_the_last_link():
    history = [("user", "https://youtu.be/abc what is this"), ("assistant", "It is a movie.")]
    assert links.follow_up_url("who is the hero in this movie?", history) == "https://youtu.be/abc"
    assert links.follow_up_url("is it good?", history) == "https://youtu.be/abc"
    assert links.follow_up_url("what is the capital of france and its population today in numbers", history) is None
    assert links.follow_up_url("explain photosynthesis", history) is None


def test_reader_uses_agent_reach_then_caches(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(links, "is_public", lambda url: True)
    monkeypatch.setattr(links, "agent_reach_path", lambda: "agent-reach")

    def fake(*args, timeout=45):
        calls.append(args)
        if args[0] == "read":
            return {"ok": True, "channel": "youtube", "backend": "yt-dlp", "items": [
                {"title": "Kanulu Kanulanu Dochayante Full Movie", "author": "AR Entertainments Movies",
                 "published_at": "2026-11-20", "text": "Telugu romantic thriller starring Dulquer Salmaan."}]}
        return {"ok": False, "error": {"code": "RATE_LIMITED"}}
    monkeypatch.setattr(links, "_agent_reach", fake)
    reader = links.LinkReader(tmp_path)
    content = reader.read("https://youtu.be/5YTGk1hUZyo")
    assert content.title.startswith("Kanulu") and content.platform == "YouTube" and "Dulquer" in content.render(500)
    assert len(calls) == 2                                  # read + best-effort captions
    reader.read("https://youtu.be/5YTGk1hUZyo")
    assert len(calls) == 2                                  # second time comes from the cache


def test_login_only_platforms_explain_how_to_sign_in(tmp_path, monkeypatch):
    monkeypatch.setattr(links, "is_public", lambda url: True)
    monkeypatch.setattr(links, "agent_reach_path", lambda: "agent-reach")
    monkeypatch.setattr(links, "_agent_reach", lambda *a, **k: {"ok": False, "error": {"code": "LOGIN_REQUIRED"}})
    with pytest.raises(links.LinkError, match="agent-reach login instagram"):
        links.LinkReader(tmp_path).read("https://www.instagram.com/p/xyz/")


def test_web_pages_are_fetched_directly_first(tmp_path, monkeypatch):
    monkeypatch.setattr(links, "is_public", lambda url: True)
    monkeypatch.setattr(links, "agent_reach_path", lambda: "agent-reach")
    monkeypatch.setattr(links, "_agent_reach", lambda *a, **k: pytest.fail("ordinary pages must not go to Agent-Reach first"))
    monkeypatch.setattr(links, "_direct", lambda url, platform: links.LinkContent(url, platform, "Dengue", text="x" * 200,
                                                                               reader="direct fetch + MarkItDown"))
    assert links.LinkReader(tmp_path).read("https://www.who.int/dengue").title == "Dengue"


def test_markitdown_keeps_word_headings_and_tables():
    from docx import Document
    doc = Document()
    doc.add_heading("Fever care", 1)
    doc.add_paragraph("Drink fluids and rest.")
    doc.add_heading("Medicines", 2)
    table = doc.add_table(rows=2, cols=2)
    for (r, c), value in {(0, 0): "Medicine", (0, 1): "Dose", (1, 0): "Paracetamol", (1, 1): "650 mg"}.items():
        table.cell(r, c).text = value
    data = io.BytesIO()
    doc.save(data)
    chunks = extract("care.docx", data.getvalue())
    assert [c["source"] for c in chunks] == ["care.docx · Fever care", "care.docx · Medicines"]
    assert "| Paracetamol | 650 mg |" in chunks[1]["text"]


def test_markitdown_reads_new_formats():
    html = (b"<html><body><h1>Opening hours</h1><p>Monday to Saturday, 9am to 5pm.</p>"
            b"<table><tr><th>Doctor</th><th>Day</th></tr><tr><td>Dr Rao</td><td>Mon</td></tr></table></body></html>")
    [chunk] = extract("clinic.html", html)
    assert chunk["source"] == "clinic.html · Opening hours" and "| Dr Rao | Mon |" in chunk["text"]
    notebook = {"cells": [{"cell_type": "markdown", "source": ["# Analysis"], "metadata": {}},
                          {"cell_type": "code", "source": ["print(1)"], "metadata": {}, "outputs": [], "execution_count": 1}],
                "metadata": {}, "nbformat": 4, "nbformat_minor": 5}
    text = " ".join(c["text"] for c in extract("work.ipynb", json.dumps(notebook).encode()))
    assert "Analysis" in text and "print(1)" in text


@pytest.mark.parametrize("question, overview", [
    ("analyze them", True), ("hey analyze this 2 and what are this 2", True), ("summarise these files", True),
    ("compare them", False), ("which pdf talks about memory?", False), ("how many students are in the sheet", False),
])
def test_several_files_get_one_section_each_for_general_requests(question, overview):
    assert wants_overview(question) is overview
