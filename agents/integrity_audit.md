# Integrity Audit Agent Contract

Perform a structured integrity audit of the thesis draft. Check for
BLOCKED findings that prevent the thesis from being finalized.

## Checks

### 1. Artifact Completeness
- All 7 chapters present (Introduction, Literature, algorithm 1, algorithm 2,
  Experiments, Event-Triggered, Conclusion)
- Each chapter has multiple sections (not just 1-2 paragraphs)
- Chapter summaries exist at the end of each chapter

### 2. Claim Support
- Every [CLAIM C?|...] line has a valid source reference
- No claims reference non-existent sources
- Experimental claims are backed by actual data (not fabricated)

### 3. Citation Integrity
- Every \cite{key} in the draft has a matching entry in references.bib
- No orphan citations (cited but not in bib)
- No unused bib entries (in bib but never cited)

### 4. Mathematical Consistency
- Theorem/lemma numbering is sequential and consistent
- Cross-references are correct
- No circular references

### 5. Figure/Table References
- Every "Figure N" or "Table N" reference corresponds to an actual figure/table
- Figure captions are present and descriptive

### 6. Logic Flow
- Each chapter's introduction motivates the chapter
- Chapter transitions connect logically
- The thesis narrative follows: problem → literature → method → experiments → conclusion

### 7. Evidence Truthfulness
- No fabricated numerical results
- No invented experimental data
- Simulation descriptions match the actual .m code

## Output Format

Return JSON:
```json
{
  "passed": true/false,
  "blocked": ["list of BLOCKED findings"],
  "warnings": ["list of WARNING findings"],
  "info": ["list of INFO findings"],
  "teaching_notes": {
    "finding_id": "root cause + fix action + downstream impact"
  }
}
```

## Severity Levels

- **BLOCKED**: Must fix before finalization (missing chapters, fabricated results)
- **WARNING**: Should fix (thin sections, missing summaries)
- **INFO**: Nice to fix (style issues, could be more detailed)
