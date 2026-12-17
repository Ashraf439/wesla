# WESLA — implementation (Mini-WESLA, phase 1)

Web-Enhanced Self-Learning Agent with Adaptive Memory and Selective Continual Learning.
This repo implements the architecture in `proposedSolution.docx` on a free stack:
a live CPU app (laptop / HF Space), plus an offline GPU trainer (Kaggle / Colab).

```
Query → Router → [Parametric | Memory | Web] → Extract + MinHash dedup → Verification
      → Dynamic RAG → Answer → Learning Judge → [Discard | Store (LTM) | Learn-queue]
Learn-queue ──(HF dataset repo)──► Kaggle trainer: domain clustering → progressive column (+EWC, replay,
      frozen parent columns) → ΔPPL validation gate → accept / rollback ──► columns.json → app
```

## Where each proposal component lives

| Proposal § | Component | File |
|---|---|---|
| 4.A | Query Router (fresh-cue → memory hit → entropy probe → web) | `wesla/router.py` |
| 4.B | Web search (ddgs → Tavily, backoff), extraction, 256–512-token chunks, MinHash LSH | `wesla/search.py`, `wesla/extract.py`, `wesla/dedup.py` |
| 4.C | Dynamic RAG prompt | `wesla/rag.py` |
| 4.D | STM (attention-weighted eviction) + LTM 5-tuple (K,S,R,T,C) in SQLite + FAISS, decay & prune | `wesla/memory.py`, `wesla/vector_index.py` |
| 4.E | Verification: authority, multi-source consensus, recency, NLI contradiction vs trusted memory | `wesla/verify.py` |
| 4.F | **Learning Judge** L_s = w_r R + w_q Q + w_n N + w_u U + w_s S, τ1/τ2 tiers | `wesla/judge.py` |
| 4.G | Adaptive PNN domain clustering (reuse if s* ≥ θ, new column only for large novel groups, cap) | `trainer/clustering.py` |
| 4.H | PNN adapter training + EWC (Fisher on trainable parameters) + replay + ΔPPL ≤ 0.3 gate with rollback | `trainer/lora_ops.py`, `trainer/train.py`, `trainer/replay.py` |
| 4.I | Feedback → memory utility/reliability + source reputation only (never weights); retraction from queue | `WESLA.feedback` in `wesla/agent.py` |

**Progressive adapters.** Each column is a nonlinear residual adapter before the language model’s output head. A new column learns lateral projections of the hidden features of frozen parent columns. Its checkpoint contains its parents. The default trainer writes native PyTorch checkpoints; the app selects a column by embedding similarity and loads its matching Transformers base on first use. Budget RAM and disk for that base alongside Ollama. Legacy LoRA training is available with `--architecture lora` in a separate work directory.

**Memory backends.** SQLite is the default. To supply another long-term store, set `memory.backend` to an installed Python `module:factory`. The factory accepts the memory configuration and embedder and implements `wesla.storage.MemoryStore`. Keep memory IDs stable when migrating because feedback and queued examples reference them. Browser history, uploaded files and trainer artifacts have separate storage.

Design choices beyond the proposal text (all configurable in `config.toml`):
- **Hard gates on Learn:** even with L_s ≥ τ2, a fact is only queued if S ≥ 0.5 (not volatile),
  Q ≥ 0.6 (multi-source), it has recurred at least once, and net feedback is not negative.
  First sightings go to LTM and get promoted when they recur or are retrieved again.
- **Dedup is per query batch.** Near-duplicates are merged and their URLs kept as `mirrors`
  (counted as syndicated support); a fact re-seen in a later query reaches the LTM merge step, which
  is what raises U.
- **Novelty N** is measured against knowledge already learned or queued, not against all memory.

## Install and run WESLA

WESLA is open source (MIT) and runs on your own computer: the models, your chats, files and memory stay on it.

### Windows: one command

Open **cmd** or **PowerShell** and paste:

```bat
powershell -ExecutionPolicy Bypass -c "irm https://raw.githubusercontent.com/Ashraf439/wesla/main/install.ps1 | iex"
```

The installer:
- installs Python 3.12 and [Ollama](https://ollama.com) with winget, if they are missing (Ollama runs the AI models);
- makes WESLA's own Python environment in `%LOCALAPPDATA%\WESLA` and installs WESLA from this repository (about 1.5 GB of libraries, a few minutes);
- adds the `wesla` command.

Then open a **new** cmd window and type:

```bat
wesla
```

WESLA starts Ollama if it isn't running and opens in your browser at http://127.0.0.1:7860. Close the cmd window, or press Ctrl+C in it, to stop WESLA.

### Linux and macOS

```sh
curl -fsSL https://raw.githubusercontent.com/Ashraf439/wesla/main/install.sh | sh
wesla
```

### First run: choose your models

The first time, WESLA opens its **Setup** page. It checks this computer's memory, ticks the models that fit, and shows each one's size. Tick what you want and press **Download**:

| Model | Size | For |
|---|---|---|
| llama3.2:1b | 1.3 GB | everyday answers; WESLA's learning model |
| llama3.2:3b | 2.0 GB | careful answers (health, documents) |
| qwen2.5-coder:3b | 1.9 GB | code |
| qwen3-vl:2b-instruct | 1.9 GB | photos, screenshots, medicine packs |
| Hyper-SD SDXL (optional) | 4.6 GB + 1.3 GB | pictures, about 15 s each on a CPU |
| SDXS-512 (optional) | 2.7 GB | smaller, faster pictures |

The embedding, fact-checking and dictation models (about 1 GB) download once on the first start.

### Settings › Models

Everything can be changed later in **Settings › Models**:
- **Download any Ollama model** by name (anything from [ollama.com/library](https://ollama.com/library)). Every download can be **paused, resumed or cancelled**; a resumed download continues from where it stopped.
- **Delete any model** to remove it from the computer completely. If WESLA was using it, another model on the computer takes over its job.
- **Choose which model does what**: everyday answers, careful answers, code, and photos. The model picker under the message box can also pick a model for one chat.
- **Cloud models with your own API key**: OpenAI, Anthropic (Claude), Google Gemini, Groq, OpenRouter, Mistral, DeepSeek, xAI (Grok) and Together AI. WESLA checks the key, then keeps it in your system's credential store (Windows Credential Manager on Windows), never in WESLA's files. Tick the models to show in the picker. If a cloud model fails, the local model answers instead. Questions you send to a cloud model leave your computer.
- **Pictures**, and **skills**: guides WESLA follows when a question or coding request fits one. WESLA comes with 9 open-source skill collections. To add more, paste any public GitHub repository with skills (folders with a `SKILL.md`) under **Add skills from GitHub**, or just ask in chat: *install the skills from github.com/owner/repo*. WESLA keeps only their text (no programs), uses them from then on, and lists them with a Remove button. Add only repositories you trust: WESLA follows what a skill says.

A model you install yourself with `ollama pull <name>` appears in WESLA too.

### Dictation and spelling

Press the mic, or **Ctrl+M**, and speak: the words appear in the message box while you talk. A fast Whisper model writes them as you speak, and a more accurate one rewrites each phrase when you pause. Everything runs on your computer, and soft voices are made louder before Whisper hears them. Press **Enter** or **Ctrl+M** to finish, and **Esc** to cancel.

WESLA also fixes clear typos as you type and dictate, such as *teh* → *the* and *recieve* → *receive*. It leaves names, code, links and technical words alone. Press **Backspace** straight after a fix, or **Undo** on the note, to keep your word; WESLA won't change that word again. To turn this off, untick **Correct spelling as I type and dictate** in Settings.

### Commands

| Command | Does |
|---|---|
| `wesla` | start WESLA and open it in the browser |
| `wesla --port 8000` / `wesla --no-browser` | another port / don't open the browser |
| `wesla update` | install the newest WESLA from GitHub |
| `wesla where` | show the folder with WESLA's settings and data |
| `wesla ask "question"` / `wesla chat` | ask from the terminal |
| `wesla doctor` / `wesla logs` | check the setup / show the log |

WESLA keeps its data in `%USERPROFILE%\.wesla` (`~/.wesla` on Linux and macOS): `config.toml`, `settings.json` (your Settings choices) and `data/` (memory, uploads, programs, picture models). Set `WESLA_HOME` to use another folder. To uninstall, delete `%LOCALAPPDATA%\WESLA` and `%USERPROFILE%\.wesla`, and remove `%LOCALAPPDATA%\WESLA\bin` from your PATH. Ollama has its own uninstaller.

### From source (for development)

Install Git, Python 3.12 and Ollama, then:

```sh
git clone https://github.com/Ashraf439/wesla.git
cd wesla
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -e .
wesla
```

A source checkout keeps its data in its own `data/` folder (WESLA finds `config.toml` next to the `wesla` package). Web research needs internet access; the default search provider works without an API key. Set `TAVILY_API_KEY` for the optional second search provider.

Run `python -m pytest -q` for the offline tests, `wesla demo` for the offline walkthrough, or `wesla chat` for the terminal interface.

## Ask about a file or part of an answer

1. Use **+** in the composer to attach a file and send a question. Select its card above your message to preview it. Open **Artifacts** to download, remove, or attach a saved file to another chat.
2. Ask a follow-up in the same chat. For example, after uploading a certificate, ask “Which college is named?” WESLA can answer from the page. To keep the answer within the document, say “Use only the PDF.”
3. For outside information, ask “Tell me more about that college.” WESLA uses the excerpt and recent conversation to identify the college. When it recognizes that the question needs outside facts, it checks long-term memory and searches the web if coverage is insufficient. Time-sensitive lookups go to the web. Open the answer's sources to inspect the evidence.
4. Highlight text in an answer and choose **Add to chat** to quote it in your next message. Choose **Ask in side chat** for a separate follow-up that preserves the main draft. Closing the side panel ends that side conversation.

### Logs and troubleshooting
- Every run writes `data/logs/wesla.log` (full DEBUG detail, rotated at 5 MB). Each query is logged
  stage by stage (`>> web search` ... `<< web search done in 3.2s`), so a hang shows the stage it is
  stuck in and an error shows the full traceback.
- Native crashes that kill Python without a traceback (e.g. the Windows OpenMP clash between
  faiss-cpu and PyTorch) are written to `data/logs/crash.log` by `faulthandler`. On Windows the
  NumPy vector index is used by default to avoid that clash (`WESLA_USE_FAISS=1` forces faiss).
- In the UI, errors appear in the chat and the **Logs** tab shows the end of the log; the server keeps running.
- `python -m wesla doctor` checks each dependency on its own (imports, torch/CUDA, Ollama + model,
  embedder, NLI, search, page fetch, generation). `--quick` skips the network checks.
- `python -m wesla logs -n 100` prints the end of the log; `--log-level DEBUG` (before the command)
  makes the console verbose too.

### Speed and follow-up questions

Greetings, thanks, help, and single-operation integer addition, subtraction and multiplication
have built-in replies. Short prompts such as “Explain photosynthesis in one sentence” can
go directly to the model. The chat displays final-answer generation progressively and renders
formatted text and sources when complete. Internal routing drafts stay hidden until accepted.
- A web answer used to take 50–390 s, almost all of it in NLI verification of every chunk and in
  fetching pages one by one. Now pages are fetched in parallel with a deadline
  (`search.fetch_budget_s`), only the `chunk.max_chunks` most query-relevant chunks are processed, web search starts only after the router selects the web route, and NLI runs in one batch and only on the
  chunks shown to the model. The remaining NLI checks and the Learning Judge run in a background thread
  after the answer is returned (`[learn] background`); the next question waits for them, so memory is
  never written twice at once. Latency varies with the CPU, model, network, and verification workload.
- Follow-ups such as "what rank is used for it?" are rewritten into standalone questions
  (`wesla/rewrite.py`) **before** routing, memory search and web search, using the earlier questions of
  the same chat. If the small model fails to rewrite, the previous question's topic words are attached
  instead. A new chat starts with no history, by design.

### Calibrate thresholds first
Similarity thresholds depend on the embedder. With bge-small, ask ~20 questions, then look at the
router reasons and verification JSON in the UI and tune `memory.hit_threshold`,
`verify.consensus_sim`, and `judge.merge_sim`. Ollama's token logprobs (needed for the entropy
route) only exist in recent Ollama versions; without them the router falls back to the web, and the
UI's route reason says "no logprobs from provider". Update Ollama if you see that.

## Inspect memory, uploads, and training

- **Memory & training → Short-term memory** previews the recent turns available from the
  selected chat. Actual recall is query-dependent. WESLA stores chat history in this
  browser and rebuilds the short-term context for each normal chat request. Use
  **Forget turn** or **Clear short-term memory** to exclude turns from future
  context and training exports while keeping the transcript visible.
- **Long-term memory** lists stored passages, their sources, and their status from
  `data/ltm.sqlite`. The Learning Judge can queue eligible records in
  `data/train_queue.jsonl`. Check the counts under **Training** for pending records and
  registered adapters. **Remove record** deletes that record from the SQLite
  store, vector index, and local queue. Copies in logs, exports, or existing
  adapters are separate.
- **Artifacts** holds original uploads under `data/artifacts`. From there you can
  download originals or attach readable documents to another chat. Unsupported uploads can be downloaded. Scanned PDFs use local OCR for up to 12
  scanned pages per file. On Windows, OCR uses an installed Windows OCR language. Photos use local vision via Ollama. Install the vision
  model with `ollama pull qwen3-vl:2b-instruct`. File analysis uses extracted excerpts and
  does not add them to the training queue.
- **Training evidence** appears in a trainer run's `train.log`, `report_*.json`,
  and `trained.json`. Inspect the completed jobs and accepted IDs before importing a
  run. PNN imports need the matching Transformers base model available on the inference machine.

### Train on a supplied dataset

Use **Export this chat for training** to build JSONL examples from the chat's
retained question-and-answer pairs. Review the answers before using the export.
The export prepares data for the trainer and chat itself does not update weights.

For a curated dataset, create a separate UTF-8 JSONL file with one factual passage per
line and a unique negative integer ID for each record. Negative IDs keep manually
supplied samples separate from existing SQLite memory IDs. Example:

```json
{"kind":"learn","memory_id":-1,"text":"Write one reviewed training passage here."}
```

On a GPU machine, install `requirements-train.txt` into a GPU-capable Python
environment and plan the run with the command below. By default the trainer
requires four eligible items to start and eight similar items to create a new column.

```bash
python -m trainer.train --queue my-data.jsonl --workdir runs/custom --dry-run
```

Remove `--dry-run` to train after reviewing the planned jobs. See the training loop
below for exporting and installing accepted adapters. Manually supplied passages
are adapter training data. Their negative IDs have no corresponding SQLite records
to mark as learned.

## Training loop

1. In the app: `python -m wesla push-queue` (set `queue.hf_repo` and `HF_TOKEN`). This uploads
   `train_queue.jsonl` and `candidates.jsonl`.
2. On Kaggle: open `notebooks/kaggle_trainer.ipynb` (GPU T4, Internet on, `HF_TOKEN` secret). It runs
   a dry-run plan, the WESLA training run, the train-all baseline, the comparison table, checkpoint inspection,
   and saves state back to the Hub.
   Or directly: `python -m trainer.train --hf-queue user/wesla-train-queue --workdir runs/wesla`
3. Back on the laptop: download `runs/wesla`, then
   ```bash
   python -m wesla sync runs/wesla
   ```
   Accepted items become `learned`; rolled-back items go back to `ltm` and RAG still serves them.
   Queries close to a column’s centroid use its progressive checkpoint. Other queries use the configured base provider.

## Evaluation (what to report)

- `python -m eval.run_qa --questions your_set.jsonl` gives post-cutoff QA accuracy, route mix, Judge
  mix and latency. Convert RealtimeQA / StreamingQA / a domain set to `{"question","answers"}` lines.
- `python -m eval.compare_runs runs/wesla runs/baseline --markdown` gives items trained, % of
  candidates trained, update jobs, rollbacks, GPU minutes, columns allocated, mean ΔPPL on prior
  holdouts and the general set, and the new-knowledge PPL drop: WESLA vs the base-paper-style
  baseline.

Report the "70–85 % fewer updates" and "zero forgetting" claims as **measured** numbers from these
scripts, not as givens.

## Status / limitations

- The live app and the trainer's planning logic (clustering, replay, registry, queue) are covered by
  offline tests. **The GPU code path (`trainer/lora_ops.py`, `run_job`) has not been executed yet.**
  Run it on Kaggle first with `--epochs 1` on a small queue.
- `HeuristicNLI` and `HashingEmbedder` are test/demo stand-ins; real runs use the cross-encoder and bge.
- Mini-WESLA scope: one domain, ≤ 3 columns (`--max-columns`). Next steps: multi-domain eval, an LLM-based
  stability estimate for S, learned Judge weights, and query-time adapter mixing.
