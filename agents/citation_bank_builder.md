# Citation Support Bank Builder Agent Contract

Build a structured citation support bank for the thesis literature review
and background sections.

## Input

You receive:
1. Current references.bib entries
2. Literature notes (related_work_notes.md)
3. Thesis outline (which sections need citations)
4. Source paper .tex content (for identifying existing citations)

## Output Table

| Candidate ID | BibTeX Key | Title | Authors | Year | Recency | Supports Section | Support Sentence | Why This Paper Fits | Source | Verified |

### Rules

1. Generate at least 60 candidates (citation_target_count × 3)
2. About 80% should be recent (2023 or later)
3. Each candidate must have a concrete support sentence that can be used in the thesis
4. Organize by section according to the thesis outline
5. Verified = "yes" if from Crossref/Arxiv API, "local" if from source paper, "[VERIFY]" if uncertain
6. Do NOT fabricate bibliography entries

### Support Sentence Format

Each support sentence should be a ready-to-use citation context:
- "Method A achieves convergence rate O(1/K) for strongly convex functions [ref]."
- "The proposed approach can tolerate up to F adversarial agents [ref]."
