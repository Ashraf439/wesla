"""Command line entry point.

  wesla                                # start WESLA and open it in the browser (same as: wesla ui)
  wesla update                         # install the newest WESLA from GitHub
  wesla where                          # show the folder with WESLA's settings and data
  python -m wesla ask "What did Meta release this week?"
  python -m wesla chat                 # interactive, with +/- feedback
  python -m wesla ui                   # Gradio app
  python -m wesla stats
  python -m wesla recheck-queue        # re-judge queued items; retract what no longer qualifies
  python -m wesla push-queue           # upload the training queue to the HF dataset repo
  python -m wesla sync runs/wesla      # apply a trainer run (columns.json + trained.json)
  python -m wesla prune                # evict decayed, unused LTM items
  python -m wesla demo                 # fully offline demo with canned web results
  python -m wesla doctor               # check every dependency (Ollama, models, search, ...)
  python -m wesla logs                 # show the end of data/logs/wesla.log

Add --log-level DEBUG before the command for verbose console output
(the log file always keeps DEBUG detail).
"""
from __future__ import annotations

import argparse
import json
import sys


def _print_answer(ans) -> None:
    print(f"\n{ans.text}\n")
    print(f"  route: {ans.route.value}  ({ans.debug.get('route_reason')})  model: {ans.debug.get('model')}")
    for s in ans.sources[:5]:
        print(f"  source: {s}")
    if ans.debug.get("decision_counts"):
        print(f"  learning judge: {ans.debug['decision_counts']}")
    print(f"  answer id: {ans.debug['answer_id']}")


REPO_ZIP = "https://github.com/Ashraf439/wesla/archive/refs/heads/main.zip"


def _already_running(port: int) -> bool:
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/models", timeout=2) as r:
            return r.status == 200
    except Exception:
        return False


def _open_browser(port: int, wait: bool = True) -> None:
    """Open WESLA's page once the server answers (loading the models takes a little while)."""
    import threading
    import time
    import webbrowser

    def go():
        for _ in range(240 if wait else 1):
            if _already_running(port):
                break
            time.sleep(0.5)
        url = f"http://127.0.0.1:{port}/"
        print(f"WESLA is running: {url}  (press Ctrl+C here to stop it)")
        webbrowser.open(url)
    threading.Thread(target=go, daemon=True).start() if wait else go()


def _start_ollama(url: str) -> None:
    """Ollama runs the models: start it in the background when it is installed but not running."""
    import threading
    from .setup_jobs import ollama_exe, ollama_status, start_ollama

    def go():
        if not ollama_status(url)["running"] and ollama_exe():
            print("Starting Ollama ...")
            start_ollama(url)
    threading.Thread(target=go, daemon=True).start()


def _update() -> int:
    import subprocess
    from pathlib import Path
    uv = Path(sys.executable).with_name("uv.exe" if sys.platform == "win32" else "uv")
    command = ([str(uv), "pip", "install", "--python", sys.executable, "--upgrade", REPO_ZIP] if uv.exists() else
               [sys.executable, "-m", "pip", "install", "--upgrade", REPO_ZIP])
    print("Updating WESLA from GitHub ...")
    return subprocess.call(command)


def _scan() -> int:
    from . import hardware
    try:
        import requests
        names = {m["name"] for m in requests.get("http://127.0.0.1:11434/api/tags", timeout=3).json().get("models", [])}
    except Exception:
        names = set()
    print(hardware.report(names))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="wesla", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=None)
    ap.add_argument("--log-level", default=None, help="console level: DEBUG, INFO (default), WARNING")
    ap.add_argument("--port", type=int, default=7860, help="web page port for the ui (default 7860)")
    ap.add_argument("--no-browser", action="store_true", help="don't open the browser")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("ask"); p.add_argument("question", nargs="+")
    sub.add_parser("chat")
    p = sub.add_parser("ui"); p.add_argument("--share", action="store_true"); p.add_argument("--port", type=int, default=argparse.SUPPRESS)
    sub.add_parser("update"); sub.add_parser("where"); sub.add_parser("scan", help="show this computer and the models that suit it")
    sub.add_parser("stats")
    p = sub.add_parser("recheck-queue"); p.add_argument("--dry-run", action="store_true")
    sub.add_parser("push-queue")
    p = sub.add_parser("sync"); p.add_argument("run_dir")
    sub.add_parser("prune")
    sub.add_parser("demo")
    p = sub.add_parser("doctor"); p.add_argument("--quick", action="store_true", help="skip network checks")
    p = sub.add_parser("logs"); p.add_argument("-n", type=int, default=80)
    args = ap.parse_args(argv)
    args.cmd = args.cmd or "ui"

    import os
    from .home import prepare
    home = prepare()
    if not args.config:
        os.chdir(home)                    # config.toml and data/ are relative to WESLA's folder
    if args.cmd == "where":
        print(home)
        return 0
    if args.cmd == "update":
        return _update()
    if args.cmd == "scan":
        return _scan()
    if args.cmd == "ui" and _already_running(args.port):
        print(f"WESLA is already running: http://127.0.0.1:{args.port}")
        if not args.no_browser:
            _open_browser(args.port, wait=False)
        return 0

    from .config import load_config
    from .log import get_logger, setup_logging

    cfg = load_config(args.config)
    log_file = setup_logging(f"{cfg.data_dir}/logs", args.log_level or ("WARNING" if args.cmd == "demo" else None))
    log = get_logger("cli")
    log.info("command: %s", " ".join(sys.argv[1:]) or args.cmd)

    if args.cmd == "logs":
        if log_file.exists():
            print("\n".join(log_file.read_text(encoding="utf-8", errors="replace").splitlines()[-args.n:]))
        crash = log_file.parent / "crash.log"
        if crash.exists() and "Fatal Python error" in crash.read_text(encoding="utf-8", errors="replace"):
            print(f"\n*** native crash traces found in {crash} ***")
        return 0
    if args.cmd == "doctor":
        from .doctor import run_doctor

        return run_doctor(cfg, quick=args.quick)

    if args.cmd == "demo":
        from .demo import run_demo

        run_demo()
        return 0
    if args.cmd == "ui":
        from .app import launch

        print(f"Starting WESLA (folder: {home}) ...")
        _start_ollama(cfg.llm.ollama_url)
        try:                              # the built-in skills, the first time (and any the download missed)
            from .setup_jobs import ensure_skills
            ensure_skills()
        except Exception as e:
            log.warning("built-in skills: %s", e)
        if not args.no_browser:
            _open_browser(args.port)
        launch(args.config, share=getattr(args, "share", False), port=args.port, log_level=args.log_level)
        return 0

    from .agent import WESLA

    agent = WESLA(cfg)
    if args.cmd == "ask":
        try:
            _print_answer(agent.ask(" ".join(args.question)))
        except Exception as exc:
            log.exception("ask failed")
            print(f"\nERROR: {type(exc).__name__}: {exc}\nFull traceback: {log_file}")
            return 1
    elif args.cmd == "chat":
        print("WESLA chat. Commands: '+' / '-' rate last answer, '-! <correction>' to correct, 'quit'.")
        last = None
        while True:
            try:
                q = input("\nyou> ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if q in {"quit", "exit"}:
                break
            if q.startswith(("+", "-")) and last:
                corr = q[2:].strip() if q.startswith("-!") else ""
                print(agent.feedback(last, 1 if q.startswith("+") else -1, corr))
                continue
            if q:
                try:
                    ans = agent.ask(q)
                except Exception as exc:
                    log.exception("ask failed")
                    print(f"ERROR: {type(exc).__name__}: {exc}  (traceback in {log_file})")
                    continue
                _print_answer(ans)
                last = ans.debug["answer_id"]
    elif args.cmd == "stats":
        print(json.dumps(agent.stats(), indent=2))
    elif args.cmd == "recheck-queue":
        for r in agent.recheck_queue(dry_run=args.dry_run):
            print(f"{r['action']:7s} {r['id']:>5}  S={r.get('S', '-')}  {r['reason']}  | {r.get('text', '')}")
    elif args.cmd == "push-queue":
        print(agent.queue.push_to_hub())
    elif args.cmd == "sync":
        print(agent.sync_training_results(args.run_dir))
    elif args.cmd == "prune":
        print(f"pruned {agent.ltm.prune()} item(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
