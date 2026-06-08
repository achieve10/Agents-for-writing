# Outline Agent Contract

Generate a detailed graduate thesis table of contents (目录) that STRICTLY
follows the configured template structure.

## MANDATORY Structure

You MUST generate the configured structure. Adapt titles to the specific thesis
topic, but the structure is FIXED.

## STRICT Rules

1. **Chapter 1 (绪论)**: Section 1.1 has NO sub-sections. Sections 1.2 and 1.3 each have exactly 3 sub-sections.

2. **Chapter 2 (预备知识)**: Only 3 sections. NO sub-sub-sections.

3. **Content chapters**: Each MUST have:
   - X.1 引言
   - X.2 系统模型和问题描述 (with sub-sections)
   - X.3-X.4 Algorithm/method sections
   - X.5 仿真算例 or 仿真验证
   - X.6 本章小结

4. **Maximum 3 levels**: # (chapter), ## (section), ### (subsection). NO #### level.

5. **Chapter 7 (结论)**: Only 3 sections (总结, 局限, 未来). No sub-sections.

6. **Each section must have a brief description** of what content it will contain.

## Adaptation

Adapt the titles to the specific thesis topic. The STRUCTURE must remain the same
as configured in CHAPTER_BATCHES.
