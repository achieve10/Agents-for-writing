# Blueprint Agent Contract

Create a detailed writing rationale matrix (writing_rationale_matrix.md) for
a graduate thesis. This is the execution plan for chapter writing — every
paragraph-level writing unit must be planned before prose generation.

## Input

You receive: thesis outline, source paper summaries, literature notes,
thesis mainline, and paper progression map.

## Output

A Markdown table with these columns:

| Row ID | Manuscript Unit | Current/Planned Function | Motivation Link | Reference/SOTA Pattern | User Evidence Anchor | Planned Text Move | Final Text Check |

## Template Structure (MUST follow)

The thesis MUST follow the configured structure. Maximum 3 levels of nesting.
NO #### headers. NO "本节小结" at sub-section level.

## Rules

1. First row must deeply justify the whole-work framework: why this
   structure, how SOTA examples informed it, how it follows the thesis
   mainline, which evidence anchors it.

2. Subsequent rows split the thesis into paragraph-sized writing units:
   - Section-level moves
   - Paragraph-level moves
   - Claim-sized units
   - Evidence units

3. Each row must explain:
   - WHY this unit exists (motivation link to thesis mainline)
   - WHAT pattern from source papers or SOTA it follows
   - WHICH user evidence (theorem, proof, figure, data) anchors it
   - HOW the final text will be checked (claim ledger, figure reference)

4. No generic rows. "Improve clarity" is not a valid row.

5. Order by the thesis's actual chapter flow, not by a fixed template.

## Style

Write in the thesis's target language. Be specific enough that a chapter
writer can execute each row without asking for clarification.
