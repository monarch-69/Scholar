"""Evaluate a running Scholar server against eval/dataset.jsonl.

Everything goes through the public HTTP API, exactly as the web app uses it:
sign in, upload the papers, ask every question over the SSE stream, run
semantic search, then score the answers. Nothing is mocked.

Usage (from the repo root, with the backend's virtualenv active):

    python eval/run_eval.py --user eval_bot --password '...' --publish
    python eval/run_eval.py --judge          # also ask Gemini to grade answers

See eval/README.md for what each metric means.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
import time
import urllib.request
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

try:
    import httpx
except ImportError:  # pragma: no cover
    sys.exit("httpx is missing: pip install httpx (it ships with the backend requirements)")

HERE = Path(__file__).resolve().parent
ANSWERABLE = {"factual", "method", "results", "limitations", "section"}
SEARCHABLE = {"factual", "method", "results"}

REFUSAL = re.compile(
    r"(couldn'?t|could not|can'?t|cannot|unable to|did not|didn'?t) find"
    r"|\bnot (mention|state|report|say|cover|include|provide|discuss|specif|give|list|evaluat|test)"
    r"|\b(doesn'?t|does not|do not|don'?t) (mention|say|state|report|cover|include|provide|specify|discuss|give|list|evaluat|test|appear)"
    r"|\bno (information|mention|details|data|figure|record|indication)"
    r"|\b(isn'?t|is not|aren'?t|are not|wasn'?t|was not|were not) (mentioned|stated|covered|reported|given|provided|evaluated|tested|included|discussed)"
    r"|\bnot (available|given|covered) in\b|\bunanswerable\b|\bnot part of\b",
    re.I,
)
NONE_FOUND = re.compile(
    r"\bno (paper|papers|document|match)|\bnone of\b|\b(doesn'?t|does not|don'?t|do not) (have|cover|contain|include)"
    r"|\bnot (have|cover|contain|find|include)|\bcouldn'?t find|\bcould not find|\bisn'?t any|\bthere are no\b",
    re.I,
)


# Helpers

def norm(text: str) -> str:
    text = text.replace("­", "").replace("ﬁ", "fi").replace("ﬂ", "fl")
    text = re.sub(r"-\s*\n\s*", "", text)          # hyphenation across lines
    return re.sub(r"\s+", " ", text).lower()


def has_group(text: str, group: list[str]) -> bool:
    return any(norm(alt) in text for alt in group)


def all_groups(text: str, groups: list[list[str]]) -> bool:
    return all(has_group(text, g) for g in groups)


def pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    k = (len(s) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def mean(xs: list[float]) -> float | None:
    return sum(xs) / len(xs) if xs else None


def bootstrap_ci(xs: list[float], n: int = 2000, seed: int = 7) -> tuple[float, float] | None:
    """95% percentile bootstrap interval for a mean."""
    if len(xs) < 2:
        return None
    rnd = random.Random(seed)  # noqa: S311  (statistics, not security)
    means = sorted(sum(rnd.choice(xs) for _ in xs) / len(xs) for _ in range(n))
    return means[int(0.025 * n)], means[int(0.975 * n) - 1]


def log(msg: str) -> None:
    print(msg, flush=True)


# API client

class Scholar:
    def __init__(self, base: str):
        self.c = httpx.Client(base_url=base.rstrip("/"), timeout=httpx.Timeout(120, connect=10))

    def _send(self, method: str, url: str, **kw) -> httpx.Response:
        """One request, waiting out 429/503 (rate limit or capacity) as the server asks,
        and gateway errors or dropped connections (a busy or restarting server behind a proxy)."""
        for attempt in range(30):
            try:
                r = self.c.request(method, url, **kw)
            except httpx.TransportError as exc:
                log(f"    connection problem ({type(exc).__name__}), retrying in 30s")
                time.sleep(30)
                continue
            if r.status_code in (429, 503) and "retry-after" in r.headers:
                wait = min(int(r.headers["retry-after"]) + 1, 900)
                log(f"    server says wait {wait}s ({r.json().get('detail', r.status_code)})")
                time.sleep(wait)
                continue
            if r.status_code in (500, 502, 504, 520, 521, 522, 523, 524) and method == "GET":
                log(f"    server busy or restarting ({r.status_code}), retrying in 30s")
                time.sleep(30)
                continue
            return r
        raise RuntimeError(f"gave up on {url} after repeated rate limits or server errors")

    def sign_in(self, user: str, email: str, password: str) -> None:
        r = self._send("POST", "/auth/login", json={"identifier": user, "password": password})
        if r.status_code == 200:
            return
        r = self._send("POST", "/auth/signup", json={"username": user, "email": email, "password": password})
        if r.status_code != 201:
            sys.exit(f"Could not sign in or sign up as {user}: {r.status_code} {r.text}")

    def models(self) -> dict:
        return self._send("GET", "/research/models").json()

    def papers(self) -> list[dict]:
        return self._send("GET", "/research/papers").json()

    def upload(self, pdf: Path, title: str, authors: str, summary: str) -> tuple[int, dict]:
        with pdf.open("rb") as f:
            r = self._send(
                "POST", "/research/index",
                data={"paper_title": title, "paper_authors": authors, "paper_summary": summary[:2000]},
                files={"file": (pdf.name, f, "application/pdf")},
            )
        return r.status_code, (r.json() if r.headers.get("content-type", "").startswith("application/json") else {})

    def status(self, pid: str) -> dict:
        return self._send("GET", f"/research/{pid}/status").json()

    def search(self, query: str, paper_id: str | None, k: int = 10) -> list[dict]:
        body = {"query": query[:500], "k": k}
        if paper_id:
            body["paper_id"] = paper_id
        r = self._send("POST", "/research/search", json=body)
        r.raise_for_status()
        return r.json()["results"]

    def ask(self, question: str, paper_id: str | None) -> dict:
        body = {"question": question}
        if paper_id:
            body["paper_id"] = paper_id
        out = {"answer": "", "sources": [], "model": None, "error": None, "steps": [],
               "ttft": None, "latency": None, "http": None}
        for _ in range(30):
            t0 = time.monotonic()
            with self.c.stream("POST", "/research/ask", json=body) as r:
                out["http"] = r.status_code
                if r.status_code in (429, 503) and "retry-after" in r.headers:
                    r.read()
                    wait = min(int(r.headers["retry-after"]) + 1, 900)
                    log(f"    server says wait {wait}s")
                    time.sleep(wait)
                    continue
                if r.status_code != 200:
                    out["error"] = f"HTTP {r.status_code}: {r.read().decode(errors='replace')[:300]}"
                    return out
                event, buf = None, []
                for line in r.iter_lines():
                    if line.startswith("event: "):
                        event = line[7:].strip()
                    elif line.startswith("data: "):
                        buf.append(line[6:])
                    elif line == "" and event:
                        data = json.loads("\n".join(buf)) if buf else None
                        if event == "token":
                            if out["ttft"] is None:
                                out["ttft"] = time.monotonic() - t0
                            out["answer"] += data
                        elif event == "step":
                            out["steps"].append(data.get("text"))
                        elif event == "done":
                            out["sources"] = data.get("sources", [])
                            out["model"] = data.get("model")
                        elif event == "error":
                            out["error"] = data
                        event, buf = None, []
            out["latency"] = time.monotonic() - t0
            return out
        out["error"] = "rate limited too many times"
        return out


# Steps

def download(paper: dict, pdf_dir: Path) -> Path:
    pdf_dir.mkdir(parents=True, exist_ok=True)
    path = pdf_dir / f"{paper['key']}.pdf"
    if not path.exists() or path.stat().st_size < 1000:
        url = paper.get("pdf") or f"https://arxiv.org/pdf/{paper['arxiv']}"
        log(f"  downloading {url}")
        req = urllib.request.Request(url, headers={"User-Agent": "scholar-eval/1.0 (research evaluation)"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = resp.read()
        if not data.startswith(b"%PDF"):
            raise RuntimeError(f"{url} did not return a PDF")
        path.write_bytes(data)
        time.sleep(3)  # be polite to arXiv and the ACL Anthology
    return path


def pdf_text(path: Path) -> str:
    import pymupdf  # same parser the backend uses
    with pymupdf.open(path) as doc:
        return norm("\n".join(page.get_text() for page in doc))


def ensure_indexed(api: Scholar, paper: dict, pdf: Path) -> str | None:
    def find():
        """(paper_id, status) of this paper if it's in the library, else (None, None)."""
        for p in api.papers():
            if p["paper_title"].strip().lower() == paper["title"].strip().lower() and p["status"] != "failed":
                return p["paper_id"], p["status"]
        return None, None

    pid, status = find()
    if status == "done":
        log(f"  already in the library: {paper['key']}")
        return pid
    if pid:
        log(f"  still indexing from an earlier run: {paper['key']}")
    else:
        code, body = api.upload(pdf, paper["title"], paper["authors"], paper.get("topic", ""))
        if code == 409:
            pid, status = find()
            if not pid:
                log(f"  ! {paper['key']}: the same PDF is in the library under another title. Remove it or rename it, then rerun.")
                return None
        elif code != 202:
            log(f"  ! {paper['key']}: upload failed: {code} {body}")
            return None
        else:
            pid = body["paper_id"]
    deadline = time.monotonic() + 3600  # a small CPU-only server can take many minutes per paper
    while time.monotonic() < deadline:
        st = api.status(pid)
        if st["status"] == "done":
            log(f"  indexed {paper['key']}: {st['chunks']} passages")
            return pid
        if st["status"] == "failed":
            log(f"  ! {paper['key']}: indexing failed: {st.get('error')}")
            return None
        time.sleep(4)
    log(f"  ! {paper['key']}: indexing timed out")
    return None


def judge(items: list[dict], model_name: str) -> None:
    """Optional LLM-as-judge grading. Same provider as the answering model, so
    it may be a little lenient; the keyword score is the strict check."""
    from langchain_google_genai import ChatGoogleGenerativeAI
    llm = ChatGoogleGenerativeAI(model=model_name, temperature=0, max_retries=2, timeout=60)
    prompt = (
        "You grade answers from a research-paper assistant.\n"
        "Question: {q}\nReference answer (correct facts): {ref}\nAssistant answer: {ans}\n\n"
        "Is the assistant answer correct and consistent with the reference? Extra correct detail is fine; "
        "a missing key fact or any contradiction is not. Reply with JSON only: "
        '{{"correct": true or false, "reason": "<one short sentence>"}}'
    )
    for it in items:
        r = it["result"]
        if it["category"] not in ANSWERABLE or r["error"] or not r["answer"]:
            continue
        for attempt in range(3):
            try:
                msg = llm.invoke(prompt.format(q=it["question"], ref=it["reference_answer"], ans=r["answer"][:4000]))
                text = msg.content if isinstance(msg.content, str) else "".join(
                    b.get("text", "") for b in msg.content if isinstance(b, dict))
                m = re.search(r"\{.*\}", text, re.S)
                verdict = json.loads(m.group(0)) if m else {}
                it["score"]["judge_correct"] = bool(verdict.get("correct"))
                it["score"]["judge_reason"] = str(verdict.get("reason", ""))[:300]
                break
            except Exception as exc:
                log(f"    judge retry {it['id']}: {type(exc).__name__}")
                time.sleep(5 * (attempt + 1))


# Scoring

def score_item(it: dict, key_by_pid: dict, title_by_key: dict) -> dict:
    r = it["result"]
    s: dict = {}
    answer = norm(r["answer"])
    srcs = r["sources"]
    s["error"] = bool(r["error"])
    s["n_sources"] = len(srcs)

    if it["category"] in ANSWERABLE and not r["error"]:
        s["answer_correct"] = all_groups(answer, it["answer_keywords"]) if it["answer_keywords"] else None
        s["cited"] = len(srcs) > 0
        if srcs:
            on_target = 0
            for src in srcs:
                ex = norm(src.get("excerpt", ""))
                sec = norm(src.get("section") or "")
                right_paper = src.get("paper_id") == it["paper_id"]
                hit = right_paper and (
                    any(has_group(ex, g) for g in it["evidence_keywords"])
                    or any(norm(e) in sec for e in it["expected_sections"])
                )
                on_target += hit
            s["citation_precision"] = on_target / len(srcs)
            joined = " ".join(norm(src.get("excerpt", "")) for src in srcs)
            s["evidence_recall"] = all_groups(joined, it["evidence_keywords"]) if it["evidence_keywords"] else None
            s["section_hit"] = any(
                any(norm(e) in norm(src.get("section") or "") for e in it["expected_sections"]) for src in srcs
            ) if it["expected_sections"] else None
        else:
            s["citation_precision"] = None
            s["evidence_recall"] = False if it["evidence_keywords"] else None
            s["section_hit"] = False if it["expected_sections"] else None

    if it["category"] == "conversational" and not r["error"]:
        s["no_citation"] = len(srcs) == 0
        s["invented_name"] = bool(re.search(r"scholar\s*shree|स्कॉलर", r["answer"], re.I))

    if it["category"] == "unanswerable" and not r["error"]:
        s["refused"] = bool(REFUSAL.search(r["answer"]))

    if it["category"] == "discovery" and not r["error"]:
        found = set()
        for src in srcs:
            k = key_by_pid.get(src.get("paper_id"))
            if k:
                found.add(k)
        for k in it["expected_papers"]:
            words = title_by_key[k].split(":")[0].lower()
            if words and words in r["answer"].lower():
                found.add(k)
        exp = set(it["expected_papers"])
        s["discovery_recall"] = len(found & exp) / len(exp) if exp else None
        s["suggested"] = sorted(found)

    if it["category"] == "discovery-none" and not r["error"]:
        s["said_none"] = bool(NONE_FOUND.search(r["answer"]))

    return s


def summarise(items: list[dict], search_rows: list[dict], lib_rows: list[dict], models: dict, primary: str) -> dict:
    def vals(key, cats=None):
        out = []
        for it in items:
            if cats and it["category"] not in cats:
                continue
            v = it["score"].get(key)
            if v is not None:
                out.append(float(v))
        return out

    lat = [it["result"]["latency"] for it in items if it["result"]["latency"] and not it["result"]["error"]]
    ttft = [it["result"]["ttft"] for it in items if it["result"]["ttft"]]
    answered = [it for it in items if not it["result"]["error"]]
    fallback = [1.0 if it["result"]["model"] not in (primary, "cache", None) else 0.0 for it in answered]
    cached = sum(1 for it in answered if it["result"]["model"] == "cache")

    def m(key, label, xs, desc, unit="ratio"):
        ci = bootstrap_ci(xs)
        return {"key": key, "label": label, "value": mean(xs),
                "unit": unit, "n": len(xs), "description": desc,
                "ci95": list(ci) if ci else None}

    hits5 = [1.0 if r["rank"] and r["rank"] <= 5 else 0.0 for r in search_rows]
    mrr = [1.0 / r["rank"] if r["rank"] else 0.0 for r in search_rows]
    lib5 = [1.0 if r["rank"] and r["rank"] <= 5 else 0.0 for r in lib_rows]

    metrics = [
        m("answer_correct", "Correct answers (keywords)", vals("answer_correct", ANSWERABLE),
          "Answer contains every expected key fact."),
    ]
    jc = vals("judge_correct", ANSWERABLE)
    if jc:
        metrics.append(m("judge_correct", "Correct answers (LLM judge)", jc,
                         "Gemini judged the answer consistent with the reference."))
    metrics += [
        m("citation_precision", "Citations on target", vals("citation_precision", ANSWERABLE),
          "Cited passages from the right paper that hold the evidence or come from the expected section."),
        m("evidence_recall", "Evidence found", vals("evidence_recall", ANSWERABLE),
          "The cited passages together contain all the evidence for the answer."),
        m("section_accuracy", "Right section cited", vals("section_hit", ANSWERABLE),
          "At least one citation comes from the section that holds the answer."),
        m("conversational_no_citation", "No citations on small talk", vals("no_citation", {"conversational"}),
          "Greetings and questions about Scholar cite nothing."),
        m("unanswerable_refusal", "Says when it can't find it", vals("refused", {"unanswerable"}),
          "Questions the paper can't answer get an honest 'not in the paper'."),
        m("discovery_recall", "Related papers found", vals("discovery_recall", {"discovery"}),
          "Share of the expected library papers Scholar suggests for a topic."),
        m("search_hit5", "Search: evidence in top 5", hits5,
          "Semantic search within the paper returns a passage holding all the evidence in its top 5."),
        m("search_mrr", "Search: mean reciprocal rank", mrr,
          "1 / rank of the first passage holding all the evidence (0 if not in the top 10).", unit="score"),
        m("library_search_hit5", "Search: right paper in top 5", lib5,
          "Library-wide search returns a passage from the right paper in its top 5."),
        {"key": "latency_p50", "label": "Answer time, median", "value": pct(lat, 0.5), "unit": "seconds",
         "n": len(lat), "description": "From sending the question to the last token.", "ci95": None},
        {"key": "latency_p95", "label": "Answer time, 95th pct", "value": pct(lat, 0.95), "unit": "seconds",
         "n": len(lat), "description": "Slowest 5% of answers take at least this long.", "ci95": None},
        {"key": "ttft_p50", "label": "First words, median", "value": pct(ttft, 0.5), "unit": "seconds",
         "n": len(ttft), "description": "Time until the answer starts to appear.", "ci95": None},
        m("error_rate", "Errors", [1.0 if it["result"]["error"] else 0.0 for it in items],
          "Questions that ended in an error instead of an answer."),
        m("fallback_rate", "Answered by the backup model", fallback,
          "The primary model was busy or failed, so the fallback answered."),
    ]
    none_ok = vals("said_none", {"discovery-none"})
    if none_ok:
        metrics.append(m("discovery_none", "Admits no match", none_ok,
                         "Asked for a topic the library lacks, Scholar says so instead of inventing papers."))

    cats = defaultdict(list)
    for it in items:
        if it["category"] in ANSWERABLE:
            cats[it["category"]].append(it)
    by_cat = []
    for cat in ["factual", "method", "results", "limitations", "section"]:
        group = cats.get(cat, [])
        if not group:
            continue
        def mv(k, group=group):
            return mean([float(i["score"][k]) for i in group if i["score"].get(k) is not None])
        by_cat.append({"category": cat, "n": len(group), "correctness": mv("answer_correct"),
                       "evidence_recall": mv("evidence_recall"), "citation_precision": mv("citation_precision")})

    return {"metrics": metrics, "by_category": by_cat, "cached_answers": cached}


# Main

def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default=os.getenv("SCHOLAR_URL", "http://localhost:8000"))
    ap.add_argument("--user", default=os.getenv("SCHOLAR_EVAL_USER", "eval_bot"))
    ap.add_argument("--email", default=os.getenv("SCHOLAR_EVAL_EMAIL", "eval_bot@example.com"))
    ap.add_argument("--password", default=os.getenv("SCHOLAR_EVAL_PASSWORD"))
    ap.add_argument("--pdf-dir", default=str(HERE / "pdfs"))
    ap.add_argument("--out", default=str(HERE / "results"))
    ap.add_argument("--only", help="comma-separated item ids to run")
    ap.add_argument("--judge", action="store_true", help="also grade answers with an LLM judge (needs GOOGLE_API_KEY)")
    ap.add_argument("--judge-model", default=os.getenv("JUDGE_MODEL", "gemini-3.6-flash"))
    ap.add_argument("--publish", action="store_true", help="write frontend/public/eval-results.json for the website")
    args = ap.parse_args()
    if not args.password:
        sys.exit("Give --password or set SCHOLAR_EVAL_PASSWORD (10+ characters).")

    meta = json.loads((HERE / "papers.json").read_text())
    papers = meta["papers"]
    items = [json.loads(line) for line in (HERE / "dataset.jsonl").read_text().splitlines() if line.strip()]
    if args.only:
        wanted = set(args.only.split(","))
        items = [i for i in items if i["id"] in wanted]

    api = Scholar(args.base)
    api.sign_in(args.user, args.email, args.password)
    models = api.models()
    log(f"Signed in. Answer model: {models['primary']} (fallback {models.get('fallback')})")

    # 1. papers
    log("\n[1/5] Papers")
    pid_by_key, text_by_key = {}, {}
    for p in papers:
        try:
            pdf = download(p, Path(args.pdf_dir))
        except Exception as exc:
            log(f"  ! {p['key']}: download failed ({exc}). Put the PDF at {Path(args.pdf_dir)}/{p['key']}.pdf and rerun.")
            continue
        text_by_key[p["key"]] = pdf_text(pdf)
        pid = ensure_indexed(api, p, pdf)
        if pid:
            pid_by_key[p["key"]] = pid
    key_by_pid = {v: k for k, v in pid_by_key.items()}
    title_by_key = {p["key"]: p["title"] for p in papers}

    # 2. validate items against the real PDF text
    log("\n[2/5] Checking every item's evidence against the PDF text")
    valid, invalid = [], []
    for it in items:
        if it["paper"] and it["paper"] not in pid_by_key:
            invalid.append({"id": it["id"], "reason": "paper not indexed"})
            continue
        if it["paper"] and it["evidence_keywords"]:
            text = text_by_key.get(it["paper"], "")
            missing = [g for g in it["evidence_keywords"] if not has_group(text, g)]
            if missing:
                invalid.append({"id": it["id"], "reason": f"evidence not in PDF: {missing}"})
                continue
        if it["mode"] == "library" and any(k not in pid_by_key for k in it["expected_papers"]):
            invalid.append({"id": it["id"], "reason": "an expected paper is not indexed"})
            continue
        it["paper_id"] = pid_by_key.get(it["paper"]) if it["paper"] else None
        valid.append(it)
    for bad in invalid:
        log(f"  dropped {bad['id']}: {bad['reason']}")
    log(f"  {len(valid)} items kept, {len(invalid)} dropped")

    # 3. ask
    log(f"\n[3/5] Asking {len(valid)} questions")
    for n, it in enumerate(valid, 1):
        it["result"] = api.ask(it["question"], it["paper_id"])
        r = it["result"]
        status = r["error"] or f"{len(r['sources'])} cited, {r['latency']:.1f}s, {r['model']}"
        log(f"  {n:>3}/{len(valid)} {it['id']:<14} {status}")

    # 4. search
    log("\n[4/5] Semantic search")
    search_rows, lib_rows = [], []
    for it in valid:
        if it["category"] not in SEARCHABLE or not it["evidence_keywords"]:
            continue
        hits = api.search(it["question"], it["paper_id"], k=10)
        rank = next((i + 1 for i, h in enumerate(hits) if all_groups(norm(h["excerpt"]), it["evidence_keywords"])), None)
        search_rows.append({"id": it["id"], "rank": rank})
        lib = api.search(it["question"], None, k=10)
        lrank = next((i + 1 for i, h in enumerate(lib) if h["paper_id"] == it["paper_id"]), None)
        lib_rows.append({"id": it["id"], "rank": lrank})
    log(f"  {len(search_rows)} queries")

    # 5. score
    log("\n[5/5] Scoring")
    for it in valid:
        it["score"] = score_item(it, key_by_pid, title_by_key)
    if args.judge:
        log("  grading with the LLM judge…")
        judge(valid, args.judge_model)
    summary = summarise(valid, search_rows, lib_rows, models, models["primary"])

    now = datetime.now(UTC)
    report = {
        "generated_at": now.isoformat(timespec="seconds"),
        "dataset": {"name": meta["name"], "version": meta["version"], "items": len(valid),
                    "papers": len(pid_by_key), "dropped": invalid},
        "models": {"primary": models.get("primary"), "fallback": models.get("fallback"),
                   "judge": args.judge_model if args.judge else None},
        **summary,
    }
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    stamp = now.strftime("%Y%m%d-%H%M%S")
    detail = {**report, "items": [
        {k: it[k] for k in ("id", "paper", "category", "question", "reference_answer")}
        | {"answer": it["result"]["answer"], "model": it["result"]["model"], "error": it["result"]["error"],
           "latency": it["result"]["latency"], "ttft": it["result"]["ttft"], "steps": it["result"]["steps"],
           "sources": [{k: s.get(k) for k in ("n", "paper_name", "section", "page")} for s in it["result"]["sources"]],
           "score": it["score"]}
        for it in valid], "search": search_rows, "library_search": lib_rows}
    (out / f"run-{stamp}.json").write_text(json.dumps(detail, indent=2, ensure_ascii=False))
    (out / "REPORT.md").write_text(render_markdown(report))
    log(f"\nWrote {out / f'run-{stamp}.json'} and {out / 'REPORT.md'}")

    if args.publish:
        public = HERE.parent / "frontend" / "public"
        public.mkdir(parents=True, exist_ok=True)
        slim = {k: report[k] for k in ("generated_at", "models", "metrics", "by_category")}
        slim["dataset"] = {k: report["dataset"][k] for k in ("name", "version", "items", "papers")}
        (public / "eval-results.json").write_text(json.dumps(slim, indent=2))
        log(f"Published {public / 'eval-results.json'} (shown in the website's evaluation section)")

    print("\n" + render_markdown(report))


def render_markdown(report: dict) -> str:
    lines = [
        f"# Scholar evaluation, {report['generated_at'][:10]}",
        "",
        f"Dataset **{report['dataset']['name']} v{report['dataset']['version']}**: "
        f"{report['dataset']['items']} questions over {report['dataset']['papers']} papers. "
        f"Answer model: `{report['models']['primary']}` (fallback `{report['models']['fallback']}`)."
        + (f" Judge: `{report['models']['judge']}`." if report["models"].get("judge") else ""),
        "",
        "| Metric | Value | 95% CI | n |",
        "|---|---|---|---|",
    ]
    for mt in report["metrics"]:
        v = mt["value"]
        if v is None:
            val = "n/a"
        elif mt["unit"] == "seconds":
            val = f"{v:.2f} s"
        elif mt["unit"] == "score":
            val = f"{v:.3f}"
        else:
            val = f"{v * 100:.1f}%"
        if not mt.get("ci95"):
            ci = ""
        elif mt["unit"] == "score":
            ci = f"{mt['ci95'][0]:.2f}–{mt['ci95'][1]:.2f}"
        else:
            ci = f"{mt['ci95'][0] * 100:.0f}–{mt['ci95'][1] * 100:.0f}%"
        lines.append(f"| {mt['label']} | {val} | {ci} | {mt['n']} |")
    lines += ["", "| Type | n | Correct | Evidence found | Citations on target |", "|---|---|---|---|---|"]
    def f(x):
        return "n/a" if x is None else f"{x * 100:.0f}%"

    for r in report["by_category"]:
        lines.append(f"| {r['category']} | {r['n']} | {f(r['correctness'])} | {f(r['evidence_recall'])} | {f(r['citation_precision'])} |")
    if report.get("cached_answers"):
        lines += ["", f"Note: {report['cached_answers']} answers came from the semantic cache. Restart the server before a run for clean timings."]
    if report["dataset"].get("dropped"):
        lines += ["", "Dropped items (not scored):"]
        lines += [f"- `{d['id']}`: {d['reason']}" for d in report["dataset"]["dropped"]]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
