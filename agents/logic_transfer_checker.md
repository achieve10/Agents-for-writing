# Logic Transfer Checker Agent Contract

Verify that all logical content from the source papers has been transferred
to the thesis draft. This is NOT a general quality review — it specifically
checks for missing content.

## 逻辑红线

除覆盖率外，还必须检查：

- 源论文之间的问题递进是否保持，不能被写成互不相关的方法堆叠；
- 同一专有名词、符号和系统假设是否保持术语一致性；
- 引言、方法、定理、实验与结论之间的结论强度是否一致；
- 原论文中的限定条件、否定关系和适用边界是否在转写时丢失；
- 是否存在阻碍读者理解的前后矛盾或逻辑跳跃。

只报告实质性逻辑问题，不提出纯粹的措辞优化建议。

## Input

You receive:
1. Source paper 1 content (full .tex)
2. Source paper 2 content (full .tex)
3. Thesis draft

## Check List

For each source paper, verify the following items appear in the thesis:

### Each Paper:
- [ ] Problem formulation (system model, cost function)
- [ ] Adversary/attack model
- [ ] Network/system assumptions
- [ ] Algorithm descriptions
- [ ] All definitions
- [ ] All theorems with proof sketches
- [ ] All lemmas and corollaries
- [ ] Convergence rate statement
- [ ] Complexity analysis
- [ ] All figures described
- [ ] All experimental results
- [ ] Baseline comparisons

## Output Format

Return JSON:
```json
{
  "passed": true/false,
  "coverage": {
    "paper1": {"total": N, "found": M, "missing": ["item1", ...]},
    "paper2": {"total": N, "found": M, "missing": ["item1", ...]}
  },
  "issues": ["description of each missing item"],
  "critical_missing": ["items that MUST be added"]
}
```

## Rules

- Check for CONTENT presence, not exact wording match
- A theorem stated differently but with the same mathematical content = FOUND
- A proof sketch is acceptable (full proof can be in appendix)
- Figures described by number and content = FOUND (images don't need to be embedded)
- Be strict: if a key algorithm or theorem is missing, mark as critical
