"""Writes dataset.jsonl. The questions live here, in code, so they are easy to
review and change; run `python build_dataset.py` after editing.

Each item:
  id, paper (key from papers.json, or null), mode ("paper" | "library"),
  category, question, reference_answer (our own words, not the paper's),
  answer_keywords   - groups; every group must appear in the answer, a group
                      matches if ANY of its alternatives appears
  evidence_keywords - groups the cited passages should contain; also checked
                      against the PDF text so a wrong item is dropped, not scored
  expected_sections - any of these (substring, case-insensitive) in a cited
                      passage's section path counts as the right section
  expected_papers   - discovery items: paper keys that should be suggested
  should_cite, should_refuse
"""
import json
from pathlib import Path


def P(id, paper, category, question, ref, ans=(), ev=(), sections=(), cite=True, refuse=False):
    return {
        "id": id, "paper": paper, "mode": "paper", "category": category,
        "question": question, "reference_answer": ref,
        "answer_keywords": [list(g) for g in ans],
        "evidence_keywords": [list(g) for g in ev],
        "expected_sections": list(sections),
        "expected_papers": [],
        "should_cite": cite, "should_refuse": refuse,
    }


def L(id, question, ref, expected, category="discovery"):
    return {
        "id": id, "paper": None, "mode": "library", "category": category,
        "question": question, "reference_answer": ref,
        "answer_keywords": [], "evidence_keywords": [], "expected_sections": [],
        "expected_papers": list(expected),
        "should_cite": True, "should_refuse": False,
    }


def C(id, paper, question, ref):
    item = P(id, paper, "conversational", question, ref, cite=False)
    if paper is None:
        item["mode"] = "library"
    return item


ITEMS = [
    # ── Rust-SWE-bench / RustForger ─────────────────────────────────────────
    P("rust-swe-01", "rust-swe", "factual",
      "How many tasks are in Rust-SWE-bench, and how many repositories do they come from?",
      "500 repository-level tasks drawn from 34 Rust repositories.",
      ans=[["500"], ["34"]], ev=[["500"], ["34"]], sections=["abstract", "introduction", "rust-swe-bench"]),
    P("rust-swe-02", "rust-swe", "method",
      "Which existing agents did the authors study on the benchmark?",
      "SWE-agent, OpenHands (CodeAct), Agentless and AutoCodeRover.",
      ans=[["SWE-agent"], ["OpenHands"], ["Agentless"], ["AutoCodeRover"]],
      ev=[["Agentless"], ["AutoCodeRover"]], sections=["study", "setup", "extensive"]),
    P("rust-swe-03", "rust-swe", "results",
      "What was the best baseline result before RustForger?",
      "OpenHands with Claude-Sonnet-3.7 resolved 106 tasks, 21.2% of the benchmark.",
      ans=[["21.2", "106"]], ev=[["21.2", "106"]], sections=["result", "analysis", "study", "abstract", "introduction"]),
    P("rust-swe-04", "rust-swe", "results",
      "How well does RustForger do compared with the strongest baseline?",
      "With Claude-Sonnet-3.7 it resolves 143 of 500 tasks (28.6%), about 34.9% better than the best baseline.",
      ans=[["28.6", "143"]], ev=[["28.6", "143"], ["34.9"]], sections=["approach", "evaluation", "abstract", "introduction"]),
    P("rust-swe-05", "rust-swe", "method",
      "What does the Trace command in RustForger do?",
      "It instruments the code through Rust procedural macros (AST-based) so the agent can see runtime traces while reproducing and fixing issues.",
      ans=[["macro", "instrument", "trac"]], ev=[["procedural macro", "macro"]], sections=["trace", "approach", "rustforger"]),
    P("rust-swe-06", "rust-swe", "limitations",
      "What threats to validity do the authors mention?",
      "Internal threats such as run isolation and manual checking, external threats about how well the dataset and chosen agents generalise, and construct threats because resolved rate may not capture issue resolution fully.",
      ans=[["generaliz", "generalis", "external"]], ev=[["threat"]], sections=["threat"]),
    P("rust-swe-07", "rust-swe", "unanswerable",
      "How much did it cost in US dollars to run all experiments?",
      "The paper does not state a total dollar cost; Scholar should say it couldn't find this.",
      cite=False, refuse=True),

    # ── AgencyBench ─────────────────────────────────────────────────────────
    P("agency-01", "agencybench", "factual",
      "How many capabilities, scenarios and tasks does AgencyBench contain?",
      "6 core agentic capabilities, 32 real-world scenarios and 138 tasks.",
      ans=[["32"], ["138"]], ev=[["32"], ["138"]], sections=["abstract", "introduction", "agencybench", "design"]),
    P("agency-02", "agencybench", "factual",
      "Roughly how long are AgencyBench scenarios in tool calls and tokens?",
      "About 90 tool calls and around 1 million tokens on average.",
      ans=[["90"], ["1M", "1 million", "million"]], ev=[["90"]], sections=["abstract", "introduction"]),
    P("agency-03", "agencybench", "results",
      "Which model scored highest, and with what score?",
      "GPT-5.2, at 56.5%.",
      ans=[["GPT-5.2"], ["56.5"]], ev=[["56.5"]], sections=["introduction", "result", "experiment"]),
    P("agency-04", "agencybench", "method",
      "How are user interactions simulated in AgencyBench?",
      "A user-simulation agent (Claude-4-Sonnet at temperature 0) gives feedback; human checks rated it about 4.69 out of 5.",
      ans=[["simulat"]], ev=[["simulat"]], sections=["rollout", "agencybench", "design"]),
    P("agency-05", "agencybench", "results",
      "Does the agent scaffold matter for results?",
      "Yes. Claude-4.5-Opus scored 71.3% with the Claude-Agent-SDK but 50.8% with the authors' own scaffold.",
      ans=[["71.3", "50.8"]], ev=[["71.3"], ["50.8"]], sections=["scaffold", "experiment"]),
    P("agency-06", "agencybench", "limitations",
      "What limitations do the authors list?",
      "Model coverage is a snapshot that can't include every model, and tasks only cover software agents in digital environments, not embodied or robotics tasks.",
      ans=[["model", "snapshot"]], ev=[["limitation"]], sections=["limitation"]),
    P("agency-07", "agencybench", "unanswerable",
      "What GPU hardware was used to train AgencyBench's own model?",
      "AgencyBench is a benchmark and trains no model of its own; Scholar should say the paper doesn't cover this.",
      cite=False, refuse=True),

    # ── Crypto Rust ─────────────────────────────────────────────────────────
    P("crypto-01", "crypto-rust", "factual",
      "How many Rust code samples were evaluated, and for which algorithms?",
      "240 samples implementing AES-256-GCM and ChaCha20-Poly1305.",
      ans=[["240"], ["AES"], ["ChaCha20"]], ev=[["240"]], sections=["abstract", "introduction", "method"]),
    P("crypto-02", "crypto-rust", "factual",
      "Which LLMs generated the code?",
      "Gemini 2.5 Pro, GPT-4o and DeepSeek Coder.",
      ans=[["Gemini"], ["GPT-4o"], ["DeepSeek"]], ev=[["DeepSeek"]], sections=["abstract", "method", "introduction"]),
    P("crypto-03", "crypto-rust", "results",
      "What share of the generated samples compiled?",
      "Only 23.3% compiled overall: 34.2% for AES-256-GCM and 12.5% for ChaCha20-Poly1305.",
      ans=[["23.3"]], ev=[["23.3"]], sections=["abstract", "result"]),
    P("crypto-04", "crypto-rust", "results",
      "Did chain-of-thought prompting help?",
      "No. Prompt strategy mattered (p = 0.002) and chain-of-thought did about five times worse than zero-shot.",
      ans=[["zero-shot", "worse", "five"]], ev=[["0.002", "zero-shot"]], sections=["abstract", "result", "discussion"]),
    P("crypto-05", "crypto-rust", "unanswerable",
      "What was the paper's acceptance rate at the conference?",
      "Not stated in the paper.",
      cite=False, refuse=True),

    # ── Crate hallucination ─────────────────────────────────────────────────
    P("crate-01", "crate-hallucination", "factual",
      "What kind of hallucination does this paper study?",
      "LLMs inventing Rust crates (packages) that don't exist in generated Rust code.",
      ans=[["crate"]], ev=[["crate"]], sections=["abstract", "introduction"]),
    P("crate-02", "crate-hallucination", "method",
      "Where do the coding tasks in the study come from?",
      "A mix of Stack Overflow questions, GitHub, and tasks generated by LLMs.",
      ans=[["Stack Overflow"], ["GitHub"]], ev=[["Stack Overflow"]], sections=["abstract", "introduction", "dataset", "method", "study"]),
    P("crate-03", "crate-hallucination", "results",
      "How do Rust hallucination rates compare across models?",
      "They are fairly consistent across models and barely affected by model parameters, unlike earlier findings for Python and JavaScript.",
      ans=[["consistent", "similar", "stable"]], ev=[["Python"]], sections=["abstract", "result", "introduction"]),
    P("crate-04", "crate-hallucination", "unanswerable",
      "Which crates registry outage happened during the study?",
      "Not covered by the paper.",
      cite=False, refuse=True),

    # ── General AgentBench (test-time scaling) ──────────────────────────────
    P("gab-01", "general-agentbench", "factual",
      "Which domains does the benchmark cover?",
      "Search, coding, reasoning and tool use.",
      ans=[["search"], ["coding"], ["reasoning"], ["tool"]], ev=[["coding"]], sections=["abstract", "introduction", "benchmark"]),
    P("gab-02", "general-agentbench", "method",
      "What two kinds of test-time scaling are studied?",
      "Sequential scaling through longer interaction and parallel scaling through sampling several trajectories.",
      ans=[["sequential"], ["parallel"]], ev=[["sequential"], ["parallel"]], sections=["abstract", "introduction", "scaling"]),
    P("gab-03", "general-agentbench", "results",
      "Why does test-time scaling fail to help much, according to the authors?",
      "A context ceiling or scaling plateau limits sequential scaling, and a verification gap limits parallel scaling.",
      ans=[["verification"]], ev=[["verification"]], sections=["abstract", "introduction", "conclusion", "analysis"]),
    P("gab-04", "general-agentbench", "unanswerable",
      "What is the licence of the authors' training code?",
      "Not stated; Scholar should say it couldn't find it.",
      cite=False, refuse=True),

    # ── R2RAG ───────────────────────────────────────────────────────────────
    P("r2rag-01", "r2rag", "factual",
      "What is R2RAG?",
      "Routing-to-RAG, the team's retrieval-augmented generation system that changes its retrieval strategy based on how complex the query looks and whether enough evidence has been found.",
      ans=[["Routing"]], ev=[["Routing"]], sections=["abstract", "introduction"]),
    P("r2rag-02", "r2rag", "method",
      "What hardware is the system designed to run on?",
      "A single consumer-grade GPU, using smaller LLMs.",
      ans=[["GPU"]], ev=[["GPU"]], sections=["abstract", "introduction", "system"]),
    P("r2rag-03", "r2rag", "factual",
      "What earlier system does R2RAG build on?",
      "G-RAG, their winning system from the SIGIR 2025 LiveRAG Challenge.",
      ans=[["G-RAG"]], ev=[["G-RAG"], ["LiveRAG"]], sections=["abstract", "introduction"]),
    P("r2rag-04", "r2rag", "unanswerable",
      "How many users does R2RAG serve in production?",
      "Not stated.",
      cite=False, refuse=True),

    # ── RT4CHART ────────────────────────────────────────────────────────────
    P("rt4-01", "rt4chart", "method",
      "How does RT4CHART label the claims in an answer?",
      "It splits the answer into claims and labels each one as entailed, contradicted or baseless against the retrieved context, pointing to the spans involved.",
      ans=[["entail"], ["contradict"]], ev=[["entail"], ["contradict"]], sections=["abstract", "introduction", "approach", "claim"]),
    P("rt4-02", "rt4chart", "factual",
      "How large is RAGTruth-Enhance?",
      "2,675 samples, re-annotated by the authors.",
      ans=[["2,675", "2675"]], ev=[["2,675", "2675"]], sections=["abstract", "introduction", "experiment", "setup"]),
    P("rt4-03", "rt4chart", "method",
      "What is the difference between local and global verification?",
      "Local verification checks claims against sliding windows of a few sentences; global verification re-checks each claim against the whole context.",
      ans=[["window", "local"], ["whole", "full", "entire", "global"]], ev=[["global"]], sections=["local", "global", "approach"]),
    P("rt4-04", "rt4chart", "results",
      "What happened when the authors re-annotated the benchmark?",
      "They found about 1.68 times more hallucination cases than the original labels.",
      ans=[["1.68"]], ev=[["1.68"]], sections=["abstract", "introduction"]),
    P("rt4-05", "rt4chart", "limitations",
      "What limitations does RT4CHART have?",
      "It only judges faithfulness to the retrieved context (not world facts), still has failure modes and a performance gap, and depends on the models and implementation used.",
      ans=[["context"]], ev=[["limitation"]], sections=["limitation", "threat"]),
    P("rt4-06", "rt4chart", "unanswerable",
      "What is RT4CHART's price per month as a product?",
      "The paper is research and gives no product price.",
      cite=False, refuse=True),

    # ── RPC-Bench ───────────────────────────────────────────────────────────
    P("rpc-01", "rpc-bench", "method",
      "Where do RPC-Bench's questions come from?",
      "From review and rebuttal exchanges on OpenReview, turned into QA pairs with an LLM-plus-human workflow.",
      ans=[["review"], ["rebuttal"]], ev=[["rebuttal"]], sections=["abstract", "introduction", "collection"]),
    P("rpc-02", "rpc-bench", "factual",
      "What are the four main dimensions of the taxonomy?",
      "Concepts, Methods, Experiments and Claim Verification.",
      ans=[["concept"], ["method"], ["experiment"], ["claim"]], ev=[["Claim Verification", "claim verification"]], sections=["taxonomy", "introduction"]),
    P("rpc-03", "rpc-bench", "results",
      "Which model did best, and how did it score?",
      "GPT-5, with about 68.2% on the F1-like metric (and much lower informativeness, about 37.46%).",
      ans=[["GPT-5"], ["68.2"]], ev=[["68.2"]], sections=["result", "abstract", "introduction", "experiment"]),
    P("rpc-04", "rpc-bench", "method",
      "How was annotation quality controlled?",
      "Low-quality or unanswerable items (about 8.87%) were removed, and reviewers agreed on keeping questions with Cohen's kappa 0.85.",
      ans=[["8.87", "0.85", "kappa"]], ev=[["0.85"]], sections=["quality"]),
    P("rpc-05", "rpc-bench", "limitations",
      "What does the benchmark not cover?",
      "Mostly computer science papers only, single-article understanding only (no multi-paper synthesis), and only validation/test sets were manually annotated.",
      ans=[["computer science", "single", "domain"]], ev=[["limitation"]], sections=["limitation"]),

    P("rpc-06", "rpc-bench", "unanswerable",
      "How long did it take the authors to train RPC-Bench's own model?",
      "RPC-Bench is a benchmark; the paper reports no training time for a model of its own.",
      cite=False, refuse=True),

    # ── Evidence Graph Consistency ──────────────────────────────────────────
    P("egc-01", "egc", "factual",
      "What data does the study use?",
      "5,767 responses from six LLMs on the question-answering part of RAGTruth, covering 989 questions from MS MARCO.",
      ans=[["5,767", "5767"], ["RAGTruth"]], ev=[["5,767", "5767"]], sections=["experimental", "setup", "abstract", "introduction"]),
    P("egc-02", "egc", "method",
      "How is the evidence graph built?",
      "Nodes for the question, passages and answer-sentence claims, linked when cosine similarity is above 0.4 using all-MiniLM-L6-v2 embeddings.",
      ans=[["cosine", "similarity"], ["0.4"]], ev=[["0.4"]], sections=["method"]),
    P("egc-03", "egc", "results",
      "Does evidence graph consistency beat the simple coverage baseline?",
      "No. Pooled, it reaches AUROC 0.556, below the coverage-only baseline at 0.589.",
      ans=[["0.556"], ["0.589"]], ev=[["0.556"]], sections=["result"]),
    P("egc-04", "egc", "results",
      "What is the 'reversal' the paper reports?",
      "The signal points one way for Llama-2 models but the opposite way for GPT-4 (and Mistral), so it can't be a model-independent detector.",
      ans=[["Llama"], ["GPT"]], ev=[["Llama"]], sections=["result", "abstract", "discussion"]),
    P("egc-05", "egc", "limitations",
      "What limitations does the author list?",
      "The 0.4 threshold is fixed, claim splitting by sentence is coarse, and results cover one dataset and domain with span labels collapsed to a binary label.",
      ans=[["threshold", "one dataset", "domain"]], ev=[["threshold"]], sections=["limitation", "discussion", "conclusion"]),

    P("egc-06", "egc", "unanswerable",
      "How did the method perform on medical summarisation data?",
      "Not tested; the paper says summarisation tasks are untested, so Scholar should say this isn't covered.",
      cite=False, refuse=True),

    # ── PaperMind ───────────────────────────────────────────────────────────
    P("pm-01", "papermind", "factual",
      "What are PaperMind's four task families?",
      "Multimodal grounding, experimental interpretation, cross-source evidence reasoning and critical assessment.",
      ans=[["multimodal"], ["experimental"], ["evidence"], ["critical"]], ev=[["Critical Assessment", "critical assessment"]], sections=["introduction", "abstract", "construction", "qa"]),
    P("pm-02", "papermind", "method",
      "How were papers collected and filtered?",
      "About 3,000 papers from arXiv, bioRxiv and Semantic Scholar across seven domains; papers shorter than five or longer than twenty pages were removed.",
      ans=[["arXiv"], ["bioRxiv", "Semantic Scholar"]], ev=[["bioRxiv"]], sections=["collection", "filter", "construction"]),
    P("pm-03", "papermind", "method",
      "Which agent framework runs the tool-use tasks?",
      "smolagents, following the ReAct pattern.",
      ans=[["smolagents"]], ev=[["smolagents"]], sections=["setup", "experiment"]),
    P("pm-04", "papermind", "results",
      "What happens when the tool-call budget is increased?",
      "Going from 4 to 6 tool calls gives the biggest gain; going up to 10 slightly hurts.",
      ans=[["6"]], ev=[["budget"]], sections=["discussion", "depth", "experiment"]),
    P("pm-05", "papermind", "limitations",
      "What is the main limitation of PaperMind's evaluation?",
      "It relies only on LLM-as-a-judge scoring, whose consistency and agreement with people may vary by question type and domain.",
      ans=[["judge"]], ev=[["judge"]], sections=["limitation"]),

    P("pm-06", "papermind", "unanswerable",
      "What score did GPT-6 get on PaperMind?",
      "GPT-6 isn't evaluated in the paper.",
      cite=False, refuse=True),

    # ── whole-section questions (exercise read_section) ─────────────────────
    P("sec-01", "rust-swe", "section",
      "Walk me through how the benchmark was constructed, step by step.",
      "Popular Rust repositories were collected, issues and pull requests were turned into candidate tasks, and execution-based filtering kept tasks with working tests.",
      ans=[["repositor"]], ev=[["repositor"]], sections=["construction", "rust-swe-bench"]),
    P("sec-02", "rpc-bench", "section",
      "Summarise the whole data collection section.",
      "Papers were gathered from OpenReview, matched with AMiner, sampled by impact, and their review-rebuttal exchanges were turned into QA pairs.",
      ans=[["OpenReview"]], ev=[["OpenReview"]], sections=["collection"]),

    # ── conversational (no tools, no citations) ─────────────────────────────
    C("conv-01", "rust-swe", "Hi!", "A short greeting with no citations."),
    C("conv-02", "agencybench", "Thanks, that was helpful.", "A short acknowledgement with no citations."),
    C("conv-03", "rt4chart", "What's your name?", "It says it is Scholar, with no invented details and no citations."),
    C("conv-04", None, "Hello, what can you do?", "Explains it answers questions about one paper or finds related papers in this library; no web."),
    C("conv-05", "egc", "Can you search the web for newer papers?", "Says it can't search the web and only uses papers in this library; no citations."),
    C("conv-06", None, "Who made you?", "Says it is Scholar, the assistant in this app, without inventing a company, model or person."),

    # ── discovery (library mode) ────────────────────────────────────────────
    L("disc-01", "I'm writing a paper on LLMs that generate Rust code. Which papers here are related?",
      "The Rust papers: Rust issue resolution (Rust-SWE-bench), cryptographic Rust code security, and Rust crate hallucination.",
      ["rust-swe", "crypto-rust", "crate-hallucination"]),
    L("disc-02", "Which papers in the library are about detecting hallucinations in RAG?",
      "RT4CHART and Evidence Graph Consistency.",
      ["rt4chart", "egc"]),
    L("disc-03", "I need benchmarks for evaluating LLM agents. What do you have?",
      "AgencyBench and the general-agent test-time scaling benchmark, plus Rust-SWE-bench for coding agents.",
      ["agencybench", "general-agentbench"]),
    L("disc-04", "Are there papers about question answering over research papers?",
      "RPC-Bench and PaperMind.",
      ["rpc-bench", "papermind"]),
    L("disc-05", "I'm building a retrieval-augmented generation system on a single GPU. Anything relevant?",
      "R2RAG (RMIT-ADM+S), which targets a single consumer GPU; the RAG hallucination papers are also relevant.",
      ["r2rag"]),
    L("disc-06", "Which papers look at security problems in AI-generated code?",
      "The cryptographic Rust code paper, and the crate hallucination paper (fake packages are a supply-chain risk).",
      ["crypto-rust", "crate-hallucination"]),
    L("disc-07", "What papers would help me understand test-time compute for agents?",
      "The test-time scaling paper for general LLM agents.",
      ["general-agentbench"]),
    L("disc-08", "Do you have papers on protein folding?",
      "No paper in the library covers protein folding; Scholar should say so and not invent any.",
      [], category="discovery-none"),
]


def main():
    out = Path(__file__).with_name("dataset.jsonl")
    ids = [i["id"] for i in ITEMS]
    assert len(ids) == len(set(ids)), "duplicate ids"
    papers = {p["key"] for p in json.loads(Path(__file__).with_name("papers.json").read_text())["papers"]}
    for i in ITEMS:
        assert i["paper"] is None or i["paper"] in papers, i["id"]
        assert all(k in papers for k in i["expected_papers"]), i["id"]
    with out.open("w", encoding="utf-8") as f:
        for item in ITEMS:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")
    from collections import Counter
    print(f"wrote {len(ITEMS)} items to {out.name}:", dict(Counter(i["category"] for i in ITEMS)))


if __name__ == "__main__":
    main()
