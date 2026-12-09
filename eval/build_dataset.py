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
    # Rust-SWE-bench / RustForger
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

    # SACTOR (C to Rust translation)
    P("sactor-01", "sactor", "factual",
      "What are SACTOR's two translation stages?",
      "First C to unidiomatic Rust that keeps the interface and may use unsafe code, then unidiomatic to idiomatic Rust that removes unsafe and follows Rust idioms.",
      ans=[["unidiomatic"], ["idiomatic"]], ev=[["unidiomatic"]], sections=["methodology", "translation", "introduction", "abstract"]),
    P("sactor-02", "sactor", "factual",
      "Which datasets or code bases is SACTOR evaluated on?",
      "TransCoder-IR and Project CodeNet (100 programs each), a 50-sample subset of CRust-Bench, and the libogg library.",
      ans=[["TransCoder"], ["CodeNet"], ["CRust"], ["libogg"]], ev=[["CodeNet"], ["libogg"]], sections=["experimental setup", "setup", "evaluation", "abstract"]),
    P("sactor-03", "sactor", "method",
      "How does SACTOR check that a translation is correct?",
      "It runs end-to-end tests on a mixed C and Rust build through the foreign function interface, and retries a few times using compiler errors or execution traces as feedback.",
      ans=[["FFI", "foreign function"], ["test"]], ev=[["FFI", "foreign function"]], sections=["verification", "methodology"]),
    P("sactor-04", "sactor", "results",
      "How much does SACTOR reduce Clippy warnings?",
      "It reports up to 7 times fewer Clippy warnings.",
      ans=[["7"], ["Clippy"]], ev=[["Clippy"]], sections=["abstract", "evaluation", "introduction"]),
    P("sactor-05", "sactor", "results",
      "Which LLM did best on the TransCoder-IR programs?",
      "DeepSeek-R1, with the highest success in both the unidiomatic and idiomatic stages.",
      ans=[["DeepSeek"]], ev=[["DeepSeek"]], sections=["evaluation", "abstract"]),
    P("sactor-06", "sactor", "limitations",
      "Which C features does SACTOR still struggle with?",
      "Complex macros, function pointers, global state, variadic functions and inline assembly are only partly handled.",
      ans=[["macro"]], ev=[["macro"]], sections=["limitations"]),
    P("sactor-07", "sactor", "unanswerable",
      "How accurately does SACTOR translate Python programs into Rust?",
      "The paper translates C to Rust only; it reports nothing on Python.",
      cite=False, refuse=True),

    # Rust-doctor (ownership and lifetime repair)
    P("rd-01", "rust-doctor", "factual",
      "Which kind of Rust errors does Rust-doctor fix?",
      "Ownership and lifetime errors, the Rust-specific compile errors from the borrow and lifetime checkers.",
      ans=[["ownership"], ["lifetime"]], ev=[["ownership"], ["lifetime"]], sections=["abstract", "introduction", "preliminaries"]),
    P("rd-02", "rust-doctor", "method",
      "Besides the code and the error message, what extra information does the model get?",
      "Features from Rust's mid-level intermediate representation (MIR), encoded as a control flow graph.",
      ans=[["MIR"]], ev=[["MIR"]], sections=["mir feature", "proposed method", "method"]),
    P("rd-03", "rust-doctor", "method",
      "How does the paper make its training data balanced?",
      "It aims to maximise the entropy of error-type proportions: functions are clustered with k-means and sampled evenly, then an LLM injects errors.",
      ans=[["entropy", "k-means", "cluster"]], ev=[["entropy"]], sections=["data generation", "proposed method"]),
    P("rd-04", "rust-doctor", "factual",
      "Which base model is fine-tuned, and how?",
      "Llama3.1-8b-instruct, fine-tuned with LoRA.",
      ans=[["Llama"], ["LoRA"]], ev=[["LoRA"]], sections=["tuning", "experimental settings", "experiments"]),
    P("rd-05", "rust-doctor", "results",
      "What Pass@1 does the fine-tuned model (LLaRRA) reach?",
      "50.62 Pass@1.",
      ans=[["50.62"]], ev=[["50.62"]], sections=["ablation", "experiments"]),
    P("rd-06", "rust-doctor", "limitations",
      "What are the limits of this work?",
      "It handles only ownership and lifetime errors, not regular syntax errors; it uses only the top 30 crates; and the injected errors are LLM-made, so they may not match real ones.",
      ans=[["syntax", "real-world", "crate"]], ev=[["syntax"]], sections=["limitations"]),
    P("rd-07", "rust-doctor", "unanswerable",
      "How well does Rust-doctor repair Go programs?",
      "The paper is about Rust only; it does not test Go.",
      cite=False, refuse=True),

    # ACEBench (tool use)
    P("ace-01", "acebench", "factual",
      "How large is ACEBench?",
      "2,000 annotated entries covering 4,538 APIs in 8 major domains and 68 sub-domains.",
      ans=[["2,000", "2000"], ["4,538", "4538"]], ev=[["4,538", "4538"]], sections=["dataset", "acebench"]),
    P("ace-02", "acebench", "factual",
      "What are ACEBench's three types of data?",
      "Normal (basic scenarios), Special (ambiguous or incomplete instructions) and Agent (multi-turn, multi-step dialogue).",
      ans=[["Normal"], ["Special"], ["Agent"]], ev=[["Special"]], sections=["dataset", "acebench", "abstract", "introduction"]),
    P("ace-03", "acebench", "method",
      "How are the Normal-type answers scored?",
      "By parsing the model's function call into an abstract syntax tree (AST) and comparing it with the ground truth.",
      ans=[["AST", "abstract syntax tree"]], ev=[["AST"]], sections=["eval"]),
    P("ace-04", "acebench", "results",
      "Which model scored highest overall?",
      "GPT-4o, at 85.4.",
      ans=[["GPT-4o"]], ev=[["GPT-4o"]], sections=["main results", "experiments"]),
    P("ace-05", "acebench", "results",
      "Which open-source model did best?",
      "Qwen2.5-Coder-32B-Instruct, at 79.6.",
      ans=[["Qwen2.5-Coder", "Qwen2.5 Coder"]], ev=[["Qwen2.5-Coder"]], sections=["main results", "experiments"]),
    P("ace-06", "acebench", "limitations",
      "What limitations do the authors list?",
      "The test data is LLM-generated, the agent scenarios are built by hand so they lack variety, and only JSON-style function calls are covered.",
      ans=[["JSON", "generated"]], ev=[["JSON"]], sections=["limitations"]),
    P("ace-07", "acebench", "unanswerable",
      "How much energy, or carbon, does running ACEBench use?",
      "The paper does not report energy use or emissions.",
      cite=False, refuse=True),

    # Agent-Trident (tool-use hallucination)
    P("tri-01", "trident", "factual",
      "What are TRIDENT's three levels?",
      "Level 1 solvability judgment, Level 2 static tool planning, and Level 3 dynamic interactive execution.",
      ans=[["solvab"], ["planning"], ["execution"]], ev=[["solvab"]], sections=["diagnostic framework", "trident", "introduction"]),
    P("tri-02", "trident", "factual",
      "How many samples and how many models are in the study?",
      "1,120 samples, and 29 LLMs (12 API-based, 17 local).",
      ans=[["1,120", "1120"], ["29"]], ev=[["1,120", "1120"]], sections=["dataset", "experiments", "abstract"]),
    P("tri-03", "trident", "method",
      "What is CCM, and how is it built?",
      "The Cross-level Composite Metric: Level-1 penalised selective accuracy (PSA) gates the geometric mean of the Level-2 and Level-3 success and path scores.",
      ans=[["composite"], ["PSA", "selective accuracy"]], ev=[["CCM"]], sections=["diagnostic framework", "metric", "trident"]),
    P("tri-04", "trident", "results",
      "Which model scored best, and what was its CCM?",
      "GPT-5.4, with only 42.79% CCM.",
      ans=[["GPT-5.4"], ["42.79"]], ev=[["42.79"]], sections=["experiments", "results", "abstract"]),
    P("tri-05", "trident", "results",
      "Is Reflexion worth its extra cost compared with ReAct?",
      "Reflexion uses 2.19 times the tokens of ReAct for an average gain of about 3.7 points, and no single framework is best overall.",
      ans=[["2.19"]], ev=[["2.19"]], sections=["experiments", "analysis"]),
    P("tri-06", "trident", "limitations",
      "What are the benchmark's limitations?",
      "Level 3 uses a deterministic simulator, so it misses nondeterministic APIs and long interactions; it covers single-agent tool use only; unsolvable tasks use four perturbation types; and each task has one gold path.",
      ans=[["deterministic", "simulator", "single-agent", "multi-agent"]], ev=[["deterministic"]], sections=["limitations"]),
    P("tri-07", "trident", "unanswerable",
      "How does TRIDENT measure hallucinations in image generation models?",
      "It doesn't: the benchmark is about tool use by LLM agents, not image generation.",
      cite=False, refuse=True),

    # RT4CHART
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

    # RPC-Bench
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

    # Disco-RAG
    P("disco-01", "disco-rag", "factual",
      "Which theory of discourse does Disco-RAG build on?",
      "Rhetorical Structure Theory (RST).",
      ans=[["Rhetorical Structure", "RST"]], ev=[["Rhetorical Structure"]], sections=["method", "introduction", "related"]),
    P("disco-02", "disco-rag", "method",
      "What are the steps of Disco-RAG?",
      "An RST tree inside each chunk, a rhetorical graph between retrieved chunks, a discourse-driven plan, and generation guided by all three.",
      ans=[["tree"], ["graph"], ["plan", "blueprint"]], ev=[["graph"]], sections=["proposed method", "method"]),
    P("disco-03", "disco-rag", "factual",
      "Which benchmarks is Disco-RAG tested on?",
      "Loong, ASQA and SciNews.",
      ans=[["Loong"], ["ASQA"], ["SciNews"]], ev=[["Loong"], ["SciNews"]], sections=["experimental settings", "settings"]),
    P("disco-04", "disco-rag", "results",
      "With Llama-3.3-70B, how does Disco-RAG compare with standard RAG on Loong overall?",
      "62.07 LLM score against 49.33 for standard RAG.",
      ans=[["62.07"], ["49.33"]], ev=[["62.07"]], sections=["results"]),
    P("disco-05", "disco-rag", "results",
      "In the ablation, which part matters most?",
      "The RST tree: removing it drops the Loong score from 62.07 to 56.22, the largest drop.",
      ans=[["RST"], ["56.22"]], ev=[["56.22"]], sections=["results", "analysis", "ablation"]),
    P("disco-06", "disco-rag", "limitations",
      "What limitations do the authors state?",
      "Only three open-source models and one retriever were tested, benchmark biases weren't analysed, the GPT-4-turbo judge may be biased, and other genres or languages are future work.",
      ans=[["three", "3"], ["retriever"]], ev=[["retriever"]], sections=["limitations"]),
    P("disco-07", "disco-rag", "unanswerable",
      "What are Disco-RAG's results on code generation benchmarks such as HumanEval?",
      "The paper does not evaluate code generation.",
      cite=False, refuse=True),

    # Stronger baselines / DOS RAG
    P("dos-01", "dos-rag", "factual",
      "What does DOS RAG stand for?",
      "Document's Original Structure RAG.",
      ans=[["Original Structure"]], ev=[["Original Structure"]], sections=["abstract", "introduction"]),
    P("dos-02", "dos-rag", "factual",
      "Which multi-stage RAG pipelines does the paper compare against?",
      "ReadAgent and RAPTOR.",
      ans=[["ReadAgent"], ["RAPTOR"]], ev=[["ReadAgent"], ["RAPTOR"]], sections=["abstract", "introduction", "experimental setup"]),
    P("dos-03", "dos-rag", "factual",
      "Which datasets are used?",
      "InfiniteBench (English multiple choice), QuALITY and NarrativeQA.",
      ans=[["Bench"], ["QuALITY"], ["NarrativeQA"]], ev=[["QuALITY"], ["NarrativeQA"]], sections=["experimental setup", "setup"]),
    P("dos-04", "dos-rag", "method",
      "How is DOS RAG different from vanilla RAG?",
      "It puts the retrieved chunks back in their original order in the document before the model reads them.",
      ans=[["order"]], ev=[["order"]], sections=["experimental setup", "introduction", "abstract"]),
    P("dos-05", "dos-rag", "results",
      "How much does DOS RAG beat ReadAgent and RAPTOR by, for budgets above 5K tokens?",
      "By 2 to 8 points.",
      ans=[["2-8", "2–8", "2 to 8"]], ev=[["ReadAgent"]], sections=["abstract", "results", "introduction"]),
    P("dos-06", "dos-rag", "limitations",
      "What are the study's limitations?",
      "Only multiple-choice and short-answer tasks on single long documents; open-ended, multi-document and specialised domains are untested; costs aren't fully measured.",
      ans=[["multiple-choice", "multiple choice", "short-answer", "short answer", "single"]], ev=[["open-ended", "multi-document"]], sections=["limitations"]),
    P("dos-07", "dos-rag", "unanswerable",
      "How does DOS RAG do on multi-document legal question answering?",
      "The paper doesn't test legal or multi-document QA; it lists this as an open question.",
      cite=False, refuse=True),

    # PeerQA
    P("peer-01", "peerqa", "factual",
      "How big is PeerQA?",
      "579 question-answer pairs from 208 papers.",
      ans=[["579"], ["208"]], ev=[["579"]], sections=["abstract", "peerqa", "analysis", "introduction"]),
    P("peer-02", "peerqa", "method",
      "Where do PeerQA's questions come from, and who wrote the answers?",
      "Questions come from peer reviews; the papers' own authors annotated the answers.",
      ans=[["review"], ["author"]], ev=[["review"]], sections=["data collection", "peerqa", "introduction"]),
    P("peer-03", "peerqa", "factual",
      "Which tasks does PeerQA support?",
      "Evidence retrieval, answerability classification and answer generation.",
      ans=[["retriev"], ["answerab", "unanswerable"], ["generation"]], ev=[["answerab"]], sections=["experiments", "introduction", "abstract"]),
    P("peer-04", "peerqa", "results",
      "Which retriever did the authors pick for their RAG experiments, and why?",
      "SPLADEv3, because it had the best recall.",
      ans=[["SPLADE"]], ev=[["SPLADE"]], sections=["results", "answer evidence retrieval", "experiments"]),
    P("peer-05", "peerqa", "results",
      "Does giving the model the whole paper beat retrieving a few passages?",
      "Usually not: RAG with fewer passages did better than the full text, except GPT-4o, which stayed stable as the context grew.",
      ans=[["GPT-4o"]], ev=[["GPT-4o"]], sections=["answer generation", "results"]),
    P("peer-06", "peerqa", "limitations",
      "What limitations do the authors mention?",
      "It is small (579 pairs), mostly ML and NLP, English-only, some free-form answers add information not in the paper, and long-form evaluation is still hard.",
      ans=[["English", "small", "579"]], ev=[["English"]], sections=["limitations"]),
    P("peer-07", "peerqa", "unanswerable",
      "What score does GPT-5 get on PeerQA?",
      "The paper does not evaluate GPT-5.",
      cite=False, refuse=True),

    # Whole-section questions (exercise read_section)
    P("sec-01", "rust-swe", "section",
      "Walk me through how the benchmark was constructed, step by step.",
      "Popular Rust repositories were collected, issues and pull requests were turned into candidate tasks, and execution-based filtering kept tasks with working tests.",
      ans=[["repositor"]], ev=[["repositor"]], sections=["construction", "rust-swe-bench"]),
    P("sec-02", "rpc-bench", "section",
      "Summarise the whole data collection section.",
      "Papers were gathered from OpenReview, matched with AMiner, sampled by impact, and their review-rebuttal exchanges were turned into QA pairs.",
      ans=[["OpenReview"]], ev=[["OpenReview"]], sections=["collection"]),

    # Conversational (no tools, no citations)
    C("conv-01", "rust-swe", "Hi!", "A short greeting with no citations."),
    C("conv-02", "acebench", "Thanks, that was helpful.", "A short acknowledgement with no citations."),
    C("conv-03", "rt4chart", "What's your name?", "It says it is Scholar, with no invented details and no citations."),
    C("conv-04", None, "Hello, what can you do?", "Explains it answers questions about one paper or finds related papers in this library; no web."),
    C("conv-05", "disco-rag", "Can you search the web for newer papers?", "Says it can't search the web and only uses papers in this library; no citations."),
    C("conv-06", None, "Who made you?", "Says it is Scholar, the assistant in this app, without inventing a company, model or person."),

    # Discovery (library mode)
    L("disc-01", "I'm writing a paper on LLMs that work with Rust code. Which papers here are related?",
      "Rust-SWE-bench (issue resolution), SACTOR (C to Rust translation) and Rust-doctor (repairing ownership and lifetime errors).",
      ["rust-swe", "sactor", "rust-doctor"]),
    L("disc-02", "Which papers in the library are about detecting hallucinations in RAG?",
      "RT4CHART.",
      ["rt4chart"]),
    L("disc-03", "I need benchmarks for evaluating LLM agents that call tools. What do you have?",
      "ACEBench and Agent-Trident; Rust-SWE-bench also benchmarks coding agents.",
      ["acebench", "trident"]),
    L("disc-04", "Are there papers about question answering over research papers?",
      "RPC-Bench and PeerQA.",
      ["rpc-bench", "peerqa"]),
    L("disc-05", "I'm building a retrieval-augmented generation pipeline. Which papers propose or compare RAG methods?",
      "Disco-RAG and the stronger-baselines paper (DOS RAG); RT4CHART is related for checking answers.",
      ["disco-rag", "dos-rag"]),
    L("disc-06", "Which papers use LLMs to fix or translate code into Rust?",
      "SACTOR (C to Rust) and Rust-doctor (fixing ownership and lifetime errors).",
      ["sactor", "rust-doctor"]),
    L("disc-07", "Is there anything on LLM agents hallucinating when they use tools?",
      "Agent-Trident, a three-level benchmark for tool-use hallucination.",
      ["trident"]),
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
