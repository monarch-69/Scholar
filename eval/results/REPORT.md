# Scholar evaluation, 2026-12-09

Dataset **scholar-eval v2.0**: 75 questions over 9 papers. Answer model: `gemini-3.5-flash-lite` (fallback `gemini-3.6-flash`).

| Metric | Value | 95% CI | n |
|---|---|---|---|
| Correct answers (keywords) | 83.3% | 67–97% | 30 |
| Citations on target | 93.2% | 86–99% | 28 |
| Evidence found | 86.7% | 73–97% | 30 |
| Right section cited | 83.3% | 70–93% | 30 |
| No citations on small talk | 100.0% |  | 1 |
| Says when it can't find it | 100.0% | 100–100% | 3 |
| Related papers found | 100.0% | 100–100% | 6 |
| Search: evidence in top 5 | 69.8% | 56–84% | 43 |
| Search: mean reciprocal rank | 0.547 | 0.43–0.66 | 43 |
| Search: right paper in top 5 | 86.0% | 74–95% | 43 |
| Answer time, median | 4.00 s |  | 41 |
| Answer time, 95th pct | 10.06 s |  | 41 |
| First words, median | 3.33 s |  | 43 |
| Errors | 45.3% | 33–57% | 75 |
| Answered by the backup model | 4.9% | 0–12% | 41 |
| Admits no match | 0.0% |  | 1 |

| Type | n | Correct | Evidence found | Citations on target |
|---|---|---|---|---|
| factual | 16 | 100% | 100% | 96% |
| method | 13 | 88% | 100% | 86% |
| results | 14 | 70% | 70% | 94% |
| limitations | 9 | 75% | 75% | 100% |
| section | 2 | n/a | n/a | n/a |

Note: 1 answers came from the semantic cache. Restart the server before a run for clean timings.

Dropped items (not scored):
- `disco-01`: paper not indexed
- `disco-02`: paper not indexed
- `disco-03`: paper not indexed
- `disco-04`: paper not indexed
- `disco-05`: paper not indexed
- `disco-06`: paper not indexed
- `disco-07`: paper not indexed
- `conv-05`: paper not indexed
- `disc-05`: an expected paper is not indexed
