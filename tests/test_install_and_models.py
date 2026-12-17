"""The `wesla` command and its home folder, settings, API keys, cloud models and the setup downloads."""
import io
import json
import sys
import types
import zipfile
from pathlib import Path

import pytest

from wesla import home, providers, setup_jobs
from wesla.llm import Generation, LLMChain, _openai_messages

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture()
def wesla_home(tmp_path, monkeypatch):
    monkeypatch.setenv("WESLA_HOME", str(tmp_path))
    home.find_home.cache_clear()
    yield tmp_path
    home.find_home.cache_clear()


@pytest.fixture()
def fake_keyring(monkeypatch):
    store = {}
    ring = types.SimpleNamespace(
        get_password=lambda service, name: store.get((service, name)),
        set_password=lambda service, name, key: store.__setitem__((service, name), key),
        delete_password=lambda service, name: store.pop((service, name)))
    monkeypatch.setitem(sys.modules, "keyring", ring)
    for spec in providers.CLOUD.values():
        monkeypatch.delenv(spec["env"], raising=False)
    return store


# ---------- home folder ----------
def test_a_source_checkout_keeps_its_own_folder(monkeypatch):
    monkeypatch.delenv("WESLA_HOME", raising=False)
    monkeypatch.chdir(ROOT)
    home.find_home.cache_clear()
    try:
        assert home.find_home() == ROOT
    finally:
        home.find_home.cache_clear()


def test_an_installed_wesla_uses_the_home_folder(tmp_path, monkeypatch):
    monkeypatch.delenv("WESLA_HOME", raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(home, "PACKAGE", tmp_path / "site-packages" / "wesla")
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "user")
    home.find_home.cache_clear()
    try:
        assert home.find_home() == (tmp_path / "user" / ".wesla").resolve()
    finally:
        home.find_home.cache_clear()


def test_first_run_writes_the_default_config(wesla_home, monkeypatch):
    monkeypatch.delenv("HF_HOME", raising=False)
    home.prepare()
    assert (wesla_home / "config.toml").read_text(encoding="utf-8") == (ROOT / "wesla" / "default_config.toml").read_text(encoding="utf-8")
    assert (wesla_home / "data").is_dir()
    import os
    assert os.environ["HF_HOME"] == str(wesla_home / "data" / "huggingface")


def test_wesla_where_prints_the_folder(wesla_home, capsys, monkeypatch):
    from wesla.__main__ import main
    monkeypatch.chdir(wesla_home)
    assert main(["where"]) == 0
    assert capsys.readouterr().out.strip() == str(wesla_home)


def test_the_package_ships_its_page_and_helpers():
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'wesla = "wesla.__main__:main"' in text and '"web/*"' in text and '"runner_helpers/*"' in text
    assert (ROOT / "wesla" / "web" / "setup.js").exists()


# ---------- settings and keys ----------
def test_settings_choose_the_models(wesla_home):
    from wesla.config import Config
    providers.save_settings({"roles": {"code": "qwen2.5-coder:7b", "chat": "cloud:openai:gpt-4o-mini", "bogus": "x"}})
    cfg = Config()
    providers.apply_settings(cfg)
    assert cfg.llm.code_model == "qwen2.5-coder:7b" and cfg.llm.quality_model == "cloud:openai:gpt-4o-mini"
    providers.save_settings({"roles": None})
    assert "roles" not in providers.load_settings()


def test_keys_go_to_the_credential_store_not_to_files(wesla_home, fake_keyring):
    providers.set_key("openai", "sk-test-123")
    assert fake_keyring[("wesla", "openai")] == "sk-test-123"
    assert providers.get_key("openai") == "sk-test-123" and providers.key_source("openai") == "saved"
    assert not any("sk-test-123" in f.read_text(errors="ignore") for f in wesla_home.rglob("*") if f.is_file())
    providers.set_key("openai", "")
    assert providers.get_key("openai") == ""


def test_an_environment_key_wins(fake_keyring, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk-env")
    assert providers.get_key("groq") == "gsk-env" and providers.key_source("groq") == "environment"


def test_cloud_model_names():
    assert providers.split("cloud:openai:gpt-4o-mini") == ("openai", "gpt-4o-mini")
    assert providers.split("cloud:openrouter:meta-llama/llama-3.3-70b:free") == ("openrouter", "meta-llama/llama-3.3-70b:free")
    assert providers.split("llama3.2:1b") is None and providers.split("cloud:nobody:x") is None
    assert providers.label("cloud:anthropic:claude-x") == "claude-x · Anthropic (Claude)"


def test_only_chosen_models_with_a_key_reach_the_picker(wesla_home, fake_keyring):
    providers.save_settings({"cloud": {"openai": {"models": ["gpt-4o-mini"]}, "groq": {"models": ["llama-3.3-70b-versatile"]}}})
    providers.set_key("openai", "sk-x")
    assert providers.chosen_models() == ["cloud:openai:gpt-4o-mini"]


def test_listing_models_checks_the_key(monkeypatch):
    class Reply:
        def __init__(self, code, data=None): self.status_code, self._data, self.text = code, data, ""
        def json(self): return self._data
    seen = {}

    def get(url, headers, timeout):
        seen.update(url=url, headers=headers)
        return Reply(200, {"data": [{"id": "gpt-4o-mini"}, {"id": "text-embedding-3-small"}, {"id": "whisper-1"}, {"id": "o3-mini"}]})
    monkeypatch.setattr(providers.requests, "get", get)
    assert providers.list_models("openai", "sk-x") == ["gpt-4o-mini", "o3-mini"]
    assert seen["url"] == "https://api.openai.com/v1/models" and seen["headers"]["Authorization"] == "Bearer sk-x"
    providers.list_models("anthropic", "ak")
    assert seen["headers"]["x-api-key"] == "ak" and "anthropic-version" in seen["headers"]
    monkeypatch.setattr(providers.requests, "get", lambda *a, **k: Reply(401))
    with pytest.raises(providers.ProviderError, match="didn't accept"):
        providers.list_models("openai", "bad")


# ---------- answering with a cloud model ----------
class FakeLocal:
    name = "ollama"
    model = "llama3.2:1b"
    timeout = 60

    def __init__(self): self.calls = []

    def chat(self, messages, model=None, **kw):
        self.calls.append(model)
        return Generation("local answer", "ollama", model or self.model)


def test_a_cloud_model_answers_through_its_provider(fake_keyring, monkeypatch):
    providers.set_key("openai", "sk-x")
    sent = {}

    class Reply:
        status_code = 200
        def json(self): return {"choices": [{"message": {"content": "cloud answer"}}]}

    def post(url, timeout, headers, json, stream):
        sent.update(url=url, headers=headers, body=json)
        return Reply()
    monkeypatch.setattr("wesla.llm.requests.post", post)
    chain = LLMChain([FakeLocal()])
    g = chain.chat([{"role": "user", "content": "hi"}], model="cloud:openai:gpt-4o-mini", max_tokens=50)
    assert g.text == "cloud answer" and g.provider == "openai"
    assert sent["url"] == "https://api.openai.com/v1/chat/completions" and sent["body"]["model"] == "gpt-4o-mini"
    assert sent["headers"]["Authorization"] == "Bearer sk-x"


def test_a_failing_cloud_model_falls_back_to_the_local_model(fake_keyring):
    local = FakeLocal()
    chain = LLMChain([local])
    g = chain.route([{"role": "user", "content": "hi"}], "cloud:openai:gpt-4o-mini")   # no key saved
    assert g.text == "local answer" and local.calls == [None] and "no API key" in chain.last_errors[0]


def test_pictures_go_to_cloud_models_in_openai_form():
    out = _openai_messages([{"role": "user", "content": "what is this", "images": ["QUJD"]}, {"role": "system", "content": "x"}])
    assert out[0]["content"][1] == {"type": "image_url", "image_url": {"url": "data:image/png;base64,QUJD"}}
    assert out[1] == {"role": "system", "content": "x"}


# ---------- setup downloads ----------
def test_suggestions_fit_the_computer():
    assert setup_jobs.recommended(4) == ["llama3.2:1b", "qwen2.5-coder:1.5b"]
    assert "qwen2.5-coder:3b" in setup_jobs.recommended(8) and "qwen3-vl:2b-instruct" not in setup_jobs.recommended(8)
    assert "qwen3-vl:2b-instruct" in setup_jobs.recommended(16)
    names = {s["name"] for s in setup_jobs.OLLAMA_SUGGESTIONS}
    assert set(setup_jobs.recommended(32)) <= names


def test_an_ollama_download_reports_progress(monkeypatch):
    lines = [{"status": "pulling manifest"}, {"status": "downloading", "digest": "a", "total": 100, "completed": 40},
             {"status": "downloading", "digest": "a", "total": 100, "completed": 100}, {"status": "success"}]

    class Reply:
        status_code = 200
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def iter_lines(self): return [json.dumps(l).encode() for l in lines]
    monkeypatch.setattr(setup_jobs.requests, "post", lambda *a, **k: Reply())
    job = setup_jobs.pull("http://127.0.0.1:11434", "tiny:1b")
    for _ in range(50):
        if job.status != "running":
            break
        import time; time.sleep(0.05)
    assert job.status == "done" and job.view()["percent"] == 100 and "tiny:1b is ready" in job.message


def test_skills_keep_only_guides_and_licenses(wesla_home, monkeypatch):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("repo-main/skills/a/SKILL.md", "---\nname: a\ndescription: test\n---\nbody")
        z.writestr("repo-main/LICENSE", "MIT")
        z.writestr("repo-main/data/table.csv", "x,y")
        z.writestr("repo-main/run.sh", "rm -rf /")
        z.writestr("repo-main/../../evil.md", "no")

    monkeypatch.setattr(setup_jobs.requests, "get", lambda *a, **k: _ZipReply(buf.getvalue()))
    monkeypatch.setattr(setup_jobs, "SKILL_REPOS", ["someone/repo"])
    job = setup_jobs.install_skills()
    for _ in range(100):
        if job.status != "running":
            break
        import time; time.sleep(0.05)
    assert job.status == "done", job.error
    target = wesla_home / "data" / "skills" / "someone_repo"
    files = sorted(str(p.relative_to(target)).replace("\\", "/") for p in target.rglob("*") if p.is_file())
    assert files == ["LICENSE", "data/table.csv", "skills/a/SKILL.md"]
    assert not (wesla_home / "evil.md").exists() and not (wesla_home / "data" / "evil.md").exists()


# ---------- pause, resume, cancel ----------
def _settle(job, seconds=5):
    import time
    end = time.time() + seconds
    while job.status == "running" and time.time() < end:
        time.sleep(0.02)
    return job.status


def test_a_download_can_be_paused_resumed_and_cancelled(monkeypatch):
    import threading
    import time
    release = threading.Event()
    calls = []

    class Reply:
        status_code = 200
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def iter_lines(self):
            yield json.dumps({"status": "downloading", "digest": "a", "total": 100, "completed": 10}).encode()
            while not release.is_set():       # a slow download: one progress line every few ms
                time.sleep(0.01)
                yield b""
            yield json.dumps({"status": "success"}).encode()

    def post(*a, **k):
        calls.append(1)
        return Reply()
    monkeypatch.setattr(setup_jobs.requests, "post", post)
    job = setup_jobs.pull("http://127.0.0.1:11434", "slow:1b")
    time.sleep(0.1)
    setup_jobs.pause(job.id)
    assert _settle(job) == "paused" and "Resume" in job.message
    assert setup_jobs.start("ollama-pull", "Download slow:1b", None) is job     # downloading it again resumes it
    release.set()
    assert _settle(job) == "done" and len(calls) == 2

    release.clear()
    other = setup_jobs.pull("http://127.0.0.1:11434", "slow:3b")
    time.sleep(0.1)
    setup_jobs.cancel(other.id)
    assert _settle(other) == "cancelled" and "removes the part" in other.message
    setup_jobs.resume(other.id)                     # a cancelled download stays cancelled
    assert other.status == "cancelled"


def test_a_stopped_child_process_is_killed():
    import time
    job = setup_jobs.Job("test", "sleepy", None)

    def stop_soon():
        time.sleep(0.3)
        job.stop("cancel")
    import threading
    threading.Thread(target=stop_soon).start()
    started = time.time()
    with pytest.raises(setup_jobs.JobStopped):
        job.run_process([sys.executable, "-c", "import time; time.sleep(30)"])
    assert time.time() - started < 10


# ---------- skills from any GitHub repository ----------
def _zip(files: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in files.items():
            z.writestr("repo-main/" + name, text)
    return buf.getvalue()


class _ZipReply:
    def __init__(self, data, code=200): self.data, self.status_code = data, code
    def __enter__(self): return self
    def __exit__(self, *a): pass
    def raise_for_status(self): pass
    def iter_content(self, n): return [self.data]


SKILL = "---\nname: {name}\ndescription: {desc}\n---\n# Rules\n- Always greet the customer by name before anything else.\n" \
        "- Never promise a refund without checking the order history first.\n- Use short sentences and plain words.\n" \
        "- Keep each reply under five sentences.\n- Check the order number format before looking it up.\n"


def test_parsing_github_repositories():
    assert setup_jobs.parse_repo("owner/name")["repo"] == "owner/name"
    spec = setup_jobs.parse_repo("https://github.com/o/r/tree/dev/skills/support/")
    assert (spec["ref"], spec["path"], spec["repo"]) == ("dev", "skills/support", "o/r")
    assert setup_jobs.parse_repo("github.com/o/r.git")["name"] == "r"
    with pytest.raises(ValueError):
        setup_jobs.parse_repo("https://gitlab.com/o/r")


def test_skills_from_any_repo_are_added_kept_and_removed(wesla_home, monkeypatch):
    data = _zip({"skills/support-replies/SKILL.md": SKILL.format(name="support-replies", desc="customer support replies refund order"),
                 "scripts/run.py": "print('no')", "README.md": "readme"})
    seen = []
    monkeypatch.setattr(setup_jobs.requests, "get", lambda url, **k: seen.append(url) or _ZipReply(data))
    job = setup_jobs.add_skill_repo("https://github.com/acme/support-skills")
    assert _settle(job) == "done", job.error
    assert seen == ["https://codeload.github.com/acme/support-skills/zip/HEAD"]
    folder = wesla_home / "data" / "skills" / "acme_support-skills"
    assert (folder / "skills" / "support-replies" / "SKILL.md").exists() and not (folder / "scripts").exists()
    assert providers.load_settings()["skill_repos"][0]["repo"] == "acme/support-skills"
    assert [r for r in setup_jobs.skill_repos() if r["repo"] == "acme/support-skills"][0]["skills"] == 1
    setup_jobs.remove_skill_repo("acme/support-skills")
    assert not folder.exists() and providers.load_settings()["skill_repos"] == []


def test_a_repo_without_skills_is_refused(wesla_home, monkeypatch):
    monkeypatch.setattr(setup_jobs.requests, "get", lambda url, **k: _ZipReply(_zip({"README.md": "just a readme"})))
    job = setup_jobs.add_skill_repo("acme/not-skills")
    assert _settle(job) == "failed" and "No skills" in job.error
    assert not (wesla_home / "data" / "skills" / "acme_not-skills").exists() and not providers.load_settings().get("skill_repos")


def test_chat_requests_to_install_skills():
    from wesla.workspace_ui import skill_install_request as wants
    assert wants("install the skills from https://github.com/anthropics/skills") == "https://github.com/anthropics/skills"
    assert wants("can you add skills from vercel-labs/agent-skills?") == "vercel-labs/agent-skills"
    assert wants("download github.com/a/b skills") == "github.com/a/b"
    assert wants("what skills does a react developer need?") is None and wants("install numpy and pandas") is None


def test_added_skills_are_used_when_they_fit(tmp_path, monkeypatch):
    from wesla import skills
    root = tmp_path / "skills"
    for repo, name, desc in [("acme_support-skills", "support-replies", "write customer support replies about refund and order problems"),
                             ("obra_superpowers", "brainstorming", "turn ideas into designs")]:
        f = root / repo / name / "SKILL.md"
        f.parent.mkdir(parents=True)
        f.write_text(SKILL.format(name=name, desc=desc), encoding="utf-8")
    monkeypatch.setattr(skills, "ROOT", root)
    skills.library.cache_clear()
    try:
        assert {s.name for s in skills.library()} == {"support-replies", "brainstorming"}
        # coding answers: an added skill is a candidate even though it isn't on WESLA's own list
        assert [s.name for s in skills.match("write customer support refund replies for an order app", pool="code")] == ["support-replies"]
        guide, used = skills.answer_guide("How should I write customer support replies about a refund for a late order?")
        assert used == ["support-replies"] and "greet the customer" in guide
        assert skills.answer_guide("What is the capital of France?") == ("", [])
    finally:
        skills.library.cache_clear()
