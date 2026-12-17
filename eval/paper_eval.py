"""Paper evaluation: base-paper-style parametric LLaMA 3.2 vs full WESLA (cold, then warm memory).
Run from the repo root:  .venv/Scripts/python.exe <this> <questions.jsonl> <out_dir>
"""
import json
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, ".")
from eval.run_qa import correct  # same scoring rule as the project's own eval
from wesla.agent import WESLA
from wesla.config import load_config

qpath, out = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
rows = [json.loads(l) for l in qpath.read_text(encoding="utf-8").splitlines() if l.strip()]

cfg = load_config()
fresh = out / "wesla_data"           # fresh memory: no prior knowledge from the live app
cfg.data_dir = str(fresh)
cfg.memory.db_path = str(fresh / "ltm.sqlite")
cfg.queue.path = str(fresh / "train_queue.jsonl")
cfg.learn.background = False
agent = WESLA(cfg)


def summarize(name, per):
    by = {}
    for s in ("recent", "stable"):
        sub = [p for p in per if p["subset"] == s]
        by[s] = {"n": len(sub), "correct": sum(p["ok"] for p in sub)}
    rep = {"condition": name, "n": len(per), "correct": sum(p["ok"] for p in per),
           "by_subset": by, "routes": dict(Counter(p["route"] for p in per)),
           "mean_latency_s": round(sum(p["latency_s"] for p in per) / len(per), 2),
           "with_sources": sum(p["n_sources"] > 0 for p in per), "items": per}
    (out / f"{name}.json").write_text(json.dumps(rep, indent=1, default=str), encoding="utf-8")
    print(f"== {name}: {rep['correct']}/{rep['n']}  {by}  routes={rep['routes']}  "
          f"latency={rep['mean_latency_s']}s", flush=True)
    return rep


# 1) base-paper-style: LLaMA 3.2 answers from its weights alone (no retrieval at inference)
per = []
for r in rows:
    t0 = time.time()
    g = agent.llm.chat([{"role": "system", "content": "Answer the question concisely."},
                        {"role": "user", "content": r["question"]}],
                       model=cfg.llm.ollama_model, max_tokens=128, temperature=cfg.llm.temperature)
    dt = time.time() - t0
    ok = correct(g.text, r["answers"])
    per.append({"subset": r["subset"], "q": r["question"], "ok": ok, "route": "parametric-only",
                "latency_s": round(dt, 2), "n_sources": 0, "pred": g.text[:300], "gen": f"{g.provider}:{g.model}"})
    print(f"[base {'OK' if ok else '--'}] {dt:5.1f}s {r['question'][:60]}", flush=True)
summarize("baseline_parametric", per)

# 2) WESLA, cold memory  3) WESLA again, warm memory (what pass 1 stored)
for name in ("wesla_cold", "wesla_warm"):
    per = []
    for r in rows:
        agent.stm.turns.clear() if hasattr(agent.stm, "turns") else None   # questions are independent
        t0 = time.time()
        try:
            ans = agent.ask(r["question"])
            text, route, srcs, gen = ans.text, ans.route.value, ans.sources, ans.debug.get("generator")
        except Exception as e:
            text, route, srcs, gen = f"ERROR {e}", "error", [], None
        dt = time.time() - t0
        ok = correct(text, r["answers"])
        per.append({"subset": r["subset"], "q": r["question"], "ok": ok, "route": route,
                    "latency_s": round(dt, 2), "n_sources": len(srcs), "sources": srcs[:3],
                    "pred": text[:300], "gen": gen})
        print(f"[{name} {'OK' if ok else '--'}] {route:10s} {dt:5.1f}s {r['question'][:60]}", flush=True)
    summarize(name, per)
    (out / f"{name}_stats.json").write_text(json.dumps(agent.stats(), indent=1, default=str), encoding="utf-8")
print("DONE", flush=True)
