# Scholar evaluation, 2026-12-12

Dataset **scholar-eval v2.0**: 84 questions over 10 papers. Answer model: `gemini-3.5-flash-lite` (fallback `gemini-3.6-flash`).

| Metric | Value | 95% CI | n |
|---|---|---|---|
| Correct answers (keywords) | 84.6% | 69–96% | 26 |
| Citations on target | 92.6% | 86–98% | 26 |
| Evidence found | 84.6% | 69–96% | 26 |
| Right section cited | 100.0% | 100–100% | 26 |
| No citations on small talk | 100.0% | 100–100% | 3 |
| Says when it can't find it | 33.3% | 0–100% | 3 |
| Related papers found | 100.0% | 100–100% | 6 |
| Search: evidence in top 5 | 64.6% | 50–77% | 48 |
| Search: mean reciprocal rank | 0.507 | 0.39–0.62 | 48 |
| Search: right paper in top 5 | 87.5% | 77–96% | 48 |
| Answer time, median | 4.34 s |  | 39 |
| Answer time, 95th pct | 12.76 s |  | 39 |
| First words, median | 3.78 s |  | 58 |
| Errors | 53.6% | 43–64% | 84 |
| Answered by the backup model | 2.6% | 0–8% | 39 |
| Admits no match | 100.0% |  | 1 |

| Type | n | Correct | Evidence found | Citations on target |
|---|---|---|---|---|
| factual | 18 | 88% | 88% | 93% |
| method | 14 | 100% | 100% | 94% |
| results | 16 | 70% | 70% | 90% |
| limitations | 10 | 100% | 100% | 100% |
| section | 2 | n/a | n/a | n/a |

Note: 1 answers came from the semantic cache. Restart the server before a run for clean timings.
