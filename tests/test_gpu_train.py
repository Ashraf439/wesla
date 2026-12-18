"""`wesla train`: picks the right CUDA PyTorch, sets up once, and explains every failure."""
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from wesla import gpu_train as G

SMI_HEADER = "| NVIDIA-SMI 572.16                 Driver Version: 572.16         CUDA Version: 12.8     |"


def test_reads_the_driver_cuda_version():
    assert G.driver_cuda(SMI_HEADER) == (12, 8)
    assert G.driver_cuda("NVIDIA-SMI has failed") is None


@pytest.mark.parametrize("cuda, build", [((12, 8), "cu126"), ((13, 2), "cu130"), ((12, 6), "cu126"),
                                         ((12, 4), "cu124"), ((11, 8), "cu118"), ((11, 4), None), (None, None)])
def test_picks_the_newest_build_the_driver_runs(cuda, build):
    # this laptop: driver 572.16 = CUDA 12.8, so cu126 (cu130 needs a newer driver, cu132 crashed)
    assert G.cuda_build(cuda) == build


def test_batches_fit_the_gpu_memory():
    assert G.batch_settings(6.0) == ["--batch-size", "2", "--grad-accum", "8"]     # RTX 3050 6 GB
    assert G.batch_settings(16) == ["--batch-size", "8", "--grad-accum", "2"]
    for vram in (4, 8, 24):                  # the effective batch stays 16, so results don't depend on the GPU
        s = G.batch_settings(vram)
        assert int(s[1]) * int(s[3]) == 16


def cfg(tmp_path):
    return SimpleNamespace(data_dir=str(tmp_path / "data"), llm=SimpleNamespace(ollama_url="http://127.0.0.1:9"))


def test_no_gpu_says_what_to_do(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(G, "driver_cuda", lambda: None)
    assert G.train(cfg(tmp_path), []) == 1
    out = capsys.readouterr().out
    assert "No NVIDIA GPU" in out and "--cpu" in out and "Kaggle" in out


def test_old_driver_says_to_update(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(G, "driver_cuda", lambda: (11, 2))
    assert G.train(cfg(tmp_path), []) == 1
    assert "Update the driver" in capsys.readouterr().out


def test_empty_queue_is_explained(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert G.train(cfg(tmp_path), [], dry_run=True) == 1
    assert "Nothing to train" in capsys.readouterr().out


def test_ready_environment_is_reused_without_downloads(tmp_path, monkeypatch):
    env = tmp_path / ".venv-train"
    python = G.env_python(env)
    python.parent.mkdir(parents=True)
    python.write_text("")
    (env / G.READY).write_text(json.dumps({"build": "cu126", "torch": "2.14.1+cu126", "gpu": "RTX", "vram_gb": 6.0}))
    monkeypatch.setattr(G, "_run", lambda *a, **k: pytest.fail("must not install again"))
    assert G.prepare_env(env, "cu126")["torch"] == "2.14.1+cu126"


def test_a_driver_update_to_a_new_build_sets_up_again(tmp_path, monkeypatch):
    env = tmp_path / ".venv-train"
    G.env_python(env).parent.mkdir(parents=True)
    G.env_python(env).write_text("")
    (env / G.READY).write_text(json.dumps({"build": "cu126"}))
    steps = []
    monkeypatch.setattr(G, "_run", lambda cmd, what, **k: steps.append(what))
    monkeypatch.setattr(G, "check_gpu", lambda python: {"torch": "2.14.1+cu130", "cuda": "13.0", "gpu": "RTX", "vram_gb": 6.0})
    ready = G.prepare_env(env, "cu130")
    assert ready["build"] == "cu130" and any("cu130" in s for s in steps)
    assert json.loads((env / G.READY).read_text())["build"] == "cu130"


def test_gpu_crash_is_reported_not_fatal(tmp_path, monkeypatch):
    # the old cu132 build died silently; a crashing check must become a clear message
    def crashed(cmd, **kw):
        return subprocess.CompletedProcess(cmd, 3221225477, "", "")      # 0xC0000005 access violation
    monkeypatch.setattr(G.subprocess, "run", crashed)
    with pytest.raises(G.TrainError, match="--reinstall"):
        G.check_gpu(Path(sys.executable))


def test_trainer_is_copied_apart_from_the_app(tmp_path):
    path = G.trainer_path(tmp_path)
    assert (path / "trainer" / "train.py").exists()
    assert not (path / "wesla").exists()     # the app (and its CPU PyTorch) stays off the training path


def test_launcher_and_ignore_rules():
    root = Path(__file__).resolve().parents[1]
    assert "-m wesla train" in (root / "Train-WESLA.cmd").read_text(encoding="utf-8")
    assert ".venv-train/" in (root / ".gitignore").read_text(encoding="utf-8")


def test_imports_the_run_that_was_trained():
    assert G.option(["--queue", "my.jsonl", "--workdir", "runs/custom"], "--workdir", "runs/wesla") == "runs/custom"
    assert G.option(["--workdir=runs/x"], "--workdir", "runs/wesla") == "runs/x"
    assert G.option([], "--workdir", "runs/wesla") == "runs/wesla"
