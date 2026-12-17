"""The computer check that picks models, and the built-in skills that come by default but can be removed."""
import io
import zipfile

import pytest

from wesla import hardware, home, providers, setup_jobs


def computer(ram=16, cores=8, gpu=None, vram=None, vendor="nvidia", free=400):
    gpus = [hardware._judge(dict(name=gpu, vendor=vendor, vram_gb=vram))] if gpu else []
    usable = next((g for g in gpus if g["usable"]), None)
    return dict(os="Test", cpu=dict(name="Test CPU", cores=cores, threads=cores * 2), ram_gb=ram, ram_free_gb=ram / 2, gpus=gpus,
                gpu=usable, runs_on=("apple" if vendor == "apple" else "gpu") if usable else "cpu",
                disk=dict(path="C:/models", drive="C:", free_gb=free, total_gb=500))


@pytest.mark.parametrize("hw, picks", [
    (computer(ram=4), ["llama3.2:1b", "qwen2.5-coder:1.5b"]),
    (computer(ram=8), ["llama3.2:1b", "llama3.2:3b", "qwen2.5-coder:3b"]),
    (computer(ram=16), ["llama3.2:1b", "llama3.2:3b", "qwen2.5-coder:3b", "qwen3-vl:2b-instruct"]),
    (computer(ram=32, cores=8), ["llama3.2:1b", "llama3.1:8b", "qwen2.5-coder:7b", "qwen3-vl:4b-instruct"]),
    (computer(gpu="NVIDIA GeForce RTX 4060", vram=8), ["llama3.2:1b", "llama3.1:8b", "qwen2.5-coder:7b", "qwen3-vl:4b-instruct"]),
    (computer(gpu="NVIDIA GeForce RTX 3060", vram=12), ["llama3.2:1b", "gemma3:12b", "qwen2.5-coder:7b", "qwen3-vl:8b-instruct"]),
    (computer(ram=64, gpu="NVIDIA GeForce RTX 4090", vram=24), ["llama3.2:1b", "gemma3:27b", "qwen2.5-coder:14b", "qwen3-vl:8b-instruct"]),
    (computer(ram=18, gpu="Apple M3 Pro GPU", vendor="apple"), ["llama3.2:1b", "gemma3:12b", "qwen2.5-coder:7b", "qwen3-vl:8b-instruct"]),
])
def test_the_best_models_for_each_computer(hw, picks):
    assert hardware.suggest(hw)["picks"] == picks


def test_built_in_and_small_graphics_run_models_on_the_processor():
    for hw in (computer(gpu="Intel UHD Graphics", vram=2, vendor="intel"), computer(gpu="NVIDIA GeForce MX450", vram=2)):
        assert hw["runs_on"] == "cpu" and not hw["gpus"][0]["usable"]
        assert hardware.suggest(hw)["picks"] == hardware.suggest(computer())["picks"]


def test_every_model_says_how_it_fits():
    advice = hardware.suggest(computer(ram=16))
    fit = {m["name"]: m for m in advice["models"]}
    assert fit["llama3.2:3b"]["fit"] == "fast" and fit["llama3.1:8b"]["fit"] == "slow"
    assert fit["gemma3:27b"]["fit"] == "too-big" and "16 GB" in fit["gemma3:27b"]["note"]
    assert advice["download_gb"] == pytest.approx(1.32 + 2.02 + 1.93 + 1.93)
    gpu = {m["name"]: m for m in hardware.suggest(computer(gpu="NVIDIA GeForce RTX 4060", vram=8))["models"]}
    assert "RTX 4060" in gpu["llama3.1:8b"]["note"] and gpu["gemma3:12b"]["fit"] == "slow"


def test_a_nearly_full_disk_gets_fewer_models():
    advice = hardware.suggest(computer(ram=16, free=6))
    assert advice["picks"] == ["llama3.2:1b", "llama3.2:3b"]
    assert any("disk" in n for n in advice["notes"])
    assert {m["name"]: m["fit"] for m in advice["models"]}["qwen2.5-coder:7b"] == "no-disk"


def test_models_already_here_need_no_disk():
    have = {"llama3.2:1b", "llama3.2:3b", "qwen2.5-coder:3b", "qwen3-vl:2b-instruct"}
    advice = hardware.suggest(computer(ram=16, free=3), have)
    assert advice["picks"] == ["llama3.2:1b", "llama3.2:3b", "qwen2.5-coder:3b", "qwen3-vl:2b-instruct"]
    assert advice["download_gb"] == 0


def test_this_computer_is_read():
    hw = hardware.scan()
    assert hw["ram_gb"] > 0 and hw["cpu"]["threads"] >= 1 and hw["runs_on"] in ("cpu", "gpu", "apple")
    labels = [label for label, _ in hardware.summary(hw)]
    assert labels[:2] == ["Processor", "Memory"] and "Graphics" in labels
    assert "Suggested models" in hardware.report()


def test_names_are_tidied():
    assert hardware._tidy("12th Gen Intel(R) Core(TM) i5-12450H") == "12th Gen Intel Core i5-12450H"
    assert hardware._tidy("AMD Ryzen 7 5800H with Radeon Graphics") == "AMD Ryzen 7 5800H"
    assert hardware._tidy("Intel(R) Core(TM) i7-8550U CPU @ 1.80GHz") == "Intel Core i7-8550U"
    assert hardware._vendor("NVIDIA GeForce RTX 3060 Laptop GPU") == "nvidia" and hardware._vendor("AMD Radeon RX 7600") == "amd"


# ---------- built-in skills ----------
@pytest.fixture()
def wesla_home(tmp_path, monkeypatch):
    monkeypatch.setenv("WESLA_HOME", str(tmp_path))
    home.find_home.cache_clear()
    yield tmp_path
    home.find_home.cache_clear()


class _Reply:
    status_code = 200

    def __init__(self, data):
        self.data = data

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def raise_for_status(self):
        pass

    def iter_content(self, n):
        yield self.data


def _skills_zip(name):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(f"repo-main/skills/{name}/SKILL.md", f"---\nname: {name}\ndescription: test skill\n---\nbody")
    return buf.getvalue()


def _settle(job):
    import time
    end = time.time() + 5
    while job.status == "running" and time.time() < end:
        time.sleep(0.02)
    return job.status


def test_built_in_skills_come_by_default_and_can_be_removed_and_added_back(wesla_home, monkeypatch):
    got = []
    monkeypatch.setattr(setup_jobs, "SKILL_REPOS", ["one/a", "two/b"])
    monkeypatch.setattr(setup_jobs.requests, "get", lambda url, **k: got.append(url) or _Reply(_skills_zip(url.split("/")[4])))
    assert setup_jobs.missing_builtin() == ["one/a", "two/b"]
    assert _settle(setup_jobs.ensure_skills()) == "done"                      # the first start downloads them
    assert setup_jobs.missing_builtin() == [] and setup_jobs.ensure_skills() is None
    setup_jobs.remove_skill_repo("one/a")                                     # built in, but the user doesn't want it
    assert setup_jobs.removed_builtin() == {"one/a"} and not (wesla_home / "data" / "skills" / "one_a").exists()
    assert setup_jobs.ensure_skills() is None                                # not downloaded again at the next start
    got.clear()
    assert _settle(setup_jobs.install_skills()) == "done"                     # "Update all" leaves it out too
    assert [u.split("/")[3] for u in got] == ["two"]
    row = next(r for r in setup_jobs.skill_repos() if r["repo"] == "one/a")
    assert row["builtin"] and row["removed"] and row["skills"] == 0
    assert _settle(setup_jobs.add_skill_repo("one/a")) == "done"              # Add back
    assert setup_jobs.removed_builtin() == set() and "skill_repos" not in providers.load_settings()


def test_no_internet_says_so(wesla_home, monkeypatch):
    def offline(*a, **k):
        raise setup_jobs.requests.ConnectionError("no route")
    monkeypatch.setattr(setup_jobs, "SKILL_REPOS", ["one/a"])
    monkeypatch.setattr(setup_jobs.requests, "get", offline)
    job = setup_jobs.ensure_skills()
    assert _settle(job) == "failed" and "internet" in job.error
