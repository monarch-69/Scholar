# Scholar evaluation

This folder holds a test set for Scholar and the script that runs it. The
script uses the running app's public API, the same way the website does.
Nothing is mocked. You get real numbers from your own server, models and
papers.

| File | What it is |
|---|---|
| `papers.json` | The 10 papers: arXiv id, title, authors, topic, licence |
| `build_dataset.py` | The questions, written as code so they are easy to review |
| `dataset.jsonl` | The questions in JSON Lines (made by `build_dataset.py`) |
| `run_eval.py` | Signs in, uploads the papers, asks every question, runs search, scores, writes reports |
| `results/` | Reports from your runs (`REPORT.md` and one detailed JSON per run) |

## The papers

Ten recent papers (January to June 2026) from arXiv, chosen to fit what
Scholar is for. There are three groups, so the "find related papers" questions
have a real answer:

| Key | Paper | Group |
|---|---|---|
| `rust-swe` | Evaluating and Improving Automated Repository-Level Rust Issue Resolution with LLM-based Agents (2602.22764) | LLMs + Rust |
| `crypto-rust` | An Empirical Security Evaluation of LLM-Generated Cryptographic Rust Code (2604.27001) | LLMs + Rust |
| `crate-hallucination` | When LLMs Invent Rust Crates (2606.08444) | LLMs + Rust |
| `agencybench` | AgencyBench (2601.11044) | LLM agents |
| `general-agentbench` | Evaluating Test-Time Scaling of General LLM Agents (2602.18998) | LLM agents |
| `r2rag` | RMIT-ADM+S at the MMU-RAG NeurIPS 2025 Competition (2602.20735) | RAG |
| `rt4chart` | RT4CHART: Retromorphic Testing for Hallucination Detection in RAG (2603.27752) | RAG |
| `egc` | Evidence Graph Consistency in RAG (2606.06748) | RAG |
| `rpc-bench` | RPC-Bench: Research Paper Comprehension (2601.14289) | Paper QA |
| `papermind` | PaperMind (2604.21304) | Paper QA |

The PDFs are **not** stored in this repo. `run_eval.py` downloads each one
from arXiv. Licences are listed in `papers.json` as shown on arXiv; check a
paper's own page before you reuse its text. The dataset contains only our
questions, short reference answers in our own words, and short keyword facts
(names and numbers). It does not copy passages from the papers.

## The questions

71 questions in 9 types:

| Type | Count | What it tests |
|---|---|---|
| factual | 13 | A specific fact: a number, a name, a list |
| method | 13 | How something was done |
| results | 13 | What the paper found |
| limitations | 6 | What the authors say the work can't do |
| section | 2 | "Walk me through the whole X section" (uses `read_section`) |
| unanswerable | 10 | Plausible questions the paper does not answer. Scholar should say so, not guess |
| conversational | 6 | Greetings and questions about Scholar. No citations expected |
| discovery | 7 | Library mode: "I'm writing about X, which papers here are related?" |
| discovery-none | 1 | Library mode, a topic the library doesn't have. Scholar should not invent papers |

Each item records (see the top of `build_dataset.py`):

- `answer_keywords`: facts the answer must contain. Each group can list
  alternatives, such as `["2,675", "2675"]`.
- `evidence_keywords`: facts the **cited passages** should contain.
- `expected_sections`: where in the paper the answer lives.
- `expected_papers`: for discovery questions.
- `reference_answer`: a short correct answer in our words, used by the
  optional judge.

### How the questions were made, and how they are checked

The facts come from reading each paper's arXiv page (abstract and HTML full
text) in December 2026. The reference answers are paraphrased. Before scoring,
`run_eval.py` checks **every evidence keyword against the text of the
downloaded PDF**. If a keyword is missing, for example because we misread a
number or a newer version of the paper changed it, the item is **dropped and
listed in the report**. It is not scored. So a mistake in the dataset can't
quietly lower, or raise, the numbers.

## Metrics

All of these are computed from the server's real responses.

| Metric | Over | Definition |
|---|---|---|
| Correct answers (keywords) | factual, method, results, limitations, section | Every `answer_keywords` group appears in the answer (case-insensitive) |
| Correct answers (LLM judge) | same | Optional (`--judge`). Gemini compares the answer with the reference answer and returns correct or incorrect |
| Citations on target | same | Of the passages the answer cited, the share from the right paper that contain an evidence keyword or come from an expected section |
| Evidence found | same | The cited passages together contain every evidence group |
| Right section cited | same | At least one cited passage's section path matches an expected section |
| No citations on small talk | conversational | The answer cited nothing |
| Says when it can't find it | unanswerable | The answer says the paper doesn't cover it (regex in `run_eval.py`) |
| Related papers found | discovery | Share of `expected_papers` that Scholar cited or named |
| Admits no match | discovery-none | Scholar says no paper in the library fits |
| Search: evidence in top 5 | factual, method, results | `/research/search` inside the paper returns a passage with all the evidence in the top 5 |
| Search: mean reciprocal rank | same | 1 / rank of that passage (0 if not in the top 10) |
| Search: right paper in top 5 | same | Library-wide search ranks a passage from the right paper in the top 5 |
| Answer time (median, p95), first words (median) | all answered | Wall-clock time measured by the client, including the network |
| Errors | all | The stream ended in an error event or an HTTP error |
| Answered by the backup model | all answered | `model` in the done event was the fallback |

Ratio metrics come with a **95% bootstrap confidence interval** (2,000
resamples, fixed seed). With 6 to 50 items per metric the intervals are wide.
Read them as "about this good", not as exact scores.

### Known limits of these metrics

- Keyword matching is strict. A correct answer that uses a synonym the
  dataset didn't list counts as wrong. The judge helps with this but is
  lenient in its own way.
- The judge is a Gemini model grading a Gemini model, so it may favour its own
  style. Report the keyword score next to it.
- "Says when it can't find it" uses a phrase list, so an unusual wording of a
  refusal can be missed.
- Ten papers is a small sample. The numbers describe this set, not every paper.
- Section names come from Scholar's own heading detection. If a PDF's headings
  are unusual, "right section cited" can fail even when the passage is correct.

## Running it

1. Start Ollama, Postgres and the backend. Restart the backend first so the
   answer cache is empty and timings are clean.
2. Uploads are limited to 5 per hour per user by default. For the run, raise
   the limit in `backend/.env`, then restart:

   ```env
   RATE_INDEX=20/3600,40/86400
   ```

   The script also waits whenever the server says "try again in N seconds", so
   with the default limit it still finishes. It just takes longer.
3. Run it from the repo root with the backend's virtualenv active:

   ```bash
   python eval/run_eval.py --user eval_bot --password 'choose-a-long-password' --publish
   python eval/run_eval.py --password '...' --judge --publish    # with the LLM judge
   python eval/run_eval.py --password '...' --only rust-swe-01,disc-01   # a few items
   ```

   The first run creates the `eval_bot` account. `--publish` writes
   `frontend/public/eval-results.json`, which the website's evaluation section
   shows. Without it, the site says no results are published yet.
4. Read `eval/results/REPORT.md`. Each `run-*.json` holds every answer, the
   passages it cited and its score, so any number can be traced to the
   questions behind it.

Papers larger than `UPLOAD_FILE_LIMIT` (10 MB by default) are skipped and
reported. Raise the limit if that happens.

## Citing the papers

If you publish results, cite the ten papers by their arXiv ids above. The
questions and scripts in this folder are part of Scholar.
