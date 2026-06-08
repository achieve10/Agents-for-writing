# PaperSpine Audit Report — 当前 Workflow 审计

审计时间: 2026-05-30
审计标准: PaperSpine skill suite (paper-spine-audit, paper-spine-build, paper-spine-citation, paper-spine-research)

---

## 总评

当前 workflow 在 **信息采集** 和 **基本写作** 方面有基础，但与 PaperSpine 标准相比，缺少多个关键阶段。以下按严重程度分类。

---

## 🔴 BLOCKED — 必须修复

### 1. 缺少 `writing_rationale_matrix.md`（写作理由矩阵）

**PaperSpine 要求**：写作前必须创建执行计划，按段落级写作单元拆分，每行包含：
- Row ID / Manuscript Unit / Function / Motivation Link / Reference-SOTA Pattern / Target Scene / Evidence Anchor / Planned Text Move / Final Text Check

**当前状态**：直接从 outline → chapter_writer，没有细粒度的写作计划。

**影响**：写作缺乏结构化指导，容易写成泛泛而谈而非针对每个段落的精确设计。

**修复方案**：在 `outline_agent` 和 `chapter_writer` 之间插入 `blueprint_agent`：
- 读取 outline + source papers + literature notes
- 为每章每节生成 paragraph-level 写作计划
- 输出 `drafts/writing_rationale_matrix.md`

---

### 2. 缺少用户确认动机环节

**PaperSpine 要求**：研究完成后必须停止，让用户确认 `confirmed_motivation.md`，然后才能写作。

**当前状态**：全自动流程，从 thesis_mainline 直接到写作，无用户确认点。

**影响**：可能写偏方向，浪费 LLM 调用。

**修复方案**：在 `thesis_mainline_builder` 之后添加 `human_confirm` 节点，暂停等待用户确认论文主线。

---

### 3. 缺少 `citation_support_bank.md`（引用支持库）

**PaperSpine 要求**：
- 生成 `citation_target_count × 3` 个候选引用（默认 60 个）
- 每个候选配对一个 support sentence
- 80% 应为近 3 年文献
- 需要经过 `citation_quality_audit.py` 验证

**当前状态**：
- `references.bib` 只有通过 API 搜到的文献，没有结构化的 support sentence
- 没有验证流程（DOI 检查、链接存活检查）
- 没有按 section 分配引用

**修复方案**：增强 `literature_agent`，生成结构化引用库表格，包含 support sentence 和 verification 状态。

---

### 4. 缺少 `evidence_bank.md`（证据库）

**PaperSpine 要求**：将所有用户证据（实验结果、数据、图表）结构化为可引用的证据条目。

**当前状态**：`experiment_evidence.md` 只是文件路径列表，`experiment_evidence_map.md` 是文字描述，都不是结构化证据库。

**修复方案**：experiment_summarizer 应输出结构化表格：
| Evidence ID | Type | Description | Source File | Figure/Table | Key Numbers | Verified |

---

### 5. 缺少逻辑转移审计

**PaperSpine 要求**：检查源材料中的逻辑、论证、证据是否完整转移到最终论文中。

**当前状态**：没有此检查。thesis_reviewer 只做通用审查，不检查逻辑转移完整性。

**修复方案**：添加 `logic_transfer_checker`，对比 source papers 中的每个 theorem/proof/algorithm/result 是否在 thesis 中出现。

---

## 🟡 MAJOR — 应该修复

### 6. 缺少研究阶段（Scene Analysis + Exemplar Learning + SOTA Mapping）

**PaperSpine 要求**：写作前必须：
- Scene Analyst：分析目标期刊/会议的格式要求
- Exemplar Learner：学习 3-6 篇范文的结构模式
- SOTA Mapper：映射领域现状和差距

**当前状态**：只有 source_reader 读两篇自己的论文，没有研究目标场景和范文。

**影响**：写出的论文可能不符合目标期刊的风格和结构要求。

**修复方案**：如果是投期刊，在 outline 之前添加 scene_analysis 节点。

---

### 7. 缺少 `style_profile.md`（风格档案）

**PaperSpine 要求**：从范文中提取写作风格维度（register、conventions、patterns）。

**当前状态**：无。写作风格完全依赖 agent 自身。

---

### 8. 缺少 `section_blueprints.md`（章节蓝图）

**PaperSpine 要求**：每章每节的详细蓝图，不是简单的 TOC。

**当前状态**：`outline_agent` 只生成 TOC 级大纲，没有每节的内容蓝图。

**修复方案**：增强 outline_agent，为每节生成 2-3 句的内容描述和论证逻辑。

---

### 9. 缺少完整性审计（Integrity Audit）

**PaperSpine 要求**：运行 `integrity_audit.py` 检查：
- Artifact 完整性
- 无 BLOCKED finding 才能继续
- 每个 finding 包含 root cause、fix action、downstream impact、teaching note

**当前状态**：`thesis_reviewer` 做通用审查，但没有结构化的完整性检查清单。

---

### 10. 缺少结构化多 Agent 审查

**PaperSpine 要求**：
- 3 个独立 reviewer agent 并行审查
- 每个 reviewer 只看自己的 prompt 和论文
- 检查交叉污染（text similarity）
- Editor Synthesis 合并三个审查

**当前状态**：只有 1 个 thesis_reviewer，且与 thesis_reviser 是串行的。

**修复方案**：可以保留当前的 reviewer-reviser 循环，但增加 reviewer 的检查维度。

---

## 🟢 MINOR — 可以优化

### 11. 缺少 LaTeX 编译

**PaperSpine 要求**：最终输出必须有编译后的 PDF。

**当前状态**：只导出 .tex 和 .docx，没有编译 PDF。

**修复方案**：如果系统有 TeX 引擎，在 exporter 中添加编译步骤。

---

### 12. 缺少翻译支持

**PaperSpine 要求**：如果 `translation_package` 是 `zh`，需要完整翻译。

**当前状态**：无翻译功能。

---

### 13. 缺少 `final_artifact_manifest.md`

**PaperSpine 要求**：最终产物清单，列出手工检查的每个输出。

**当前状态**：无。

---

### 14. 缺少 `figure_asset_map.md`

**PaperSpine 要求**：图片资产映射，记录每张图的来源、用途、caption。

**当前状态**：experiment_summarizer 列出图片文件名，但没有结构化映射。

---

### 15. 缺少 `claim_register.md`

**PaperSpine 要求**：声明注册表，每个 claim 有 ID、类型、来源、支持证据、验证状态。

**当前状态**：`[CLAIM C?|type|source]` 标记在草稿中，`claim_source_matrix.md` 在 citation_checker 中生成，但不是预先规划的。

---

## 当前 Workflow 的优势

| 优势 | 说明 |
|------|------|
| ✅ 动态文献搜索 | chapter_writer 可按需搜索文献，这是 PaperSpine 没有的创新 |
| ✅ 视觉模型集成 | experiment_summarizer 可用视觉模型分析图片 |
| ✅ 多查询文献覆盖 | 8 个查询覆盖论文所有主题，比 PaperSpine 的 Crossref 搜索更全面 |
| ✅ 审查-修订循环 | 最多 3 轮自动修订，PaperSpine 也是类似机制 |
| ✅ 重叠检查 | overlap_checker 防止大段复制，PaperSpine 的 integrity_audit 也检查此项 |
| ✅ Claim ledger | [CLAIM] 标记系统便于追踪声明来源 |

---

## 优先修复建议

按投入产出比排序：

| 优先级 | 修复项 | 工作量 | 收益 |
|--------|--------|--------|------|
| P0 | writing_rationale_matrix | 中 | 从泛泛写作 → 段落级精确设计 |
| P0 | evidence_bank 结构化 | 小 | 实验描述从猜测 → 有据可查 |
| P0 | citation_support_bank | 中 | 引用从随机搜索 → 结构化支持 |
| P1 | 用户确认动机节点 | 小 | 防止写偏 |
| P1 | logic_transfer_checker | 中 | 确保源论文内容完整转移 |
| P1 | section_blueprints 增强 | 小 | 大纲从 TOC → 内容蓝图 |
| P2 | scene_analysis | 中 | 适配目标期刊风格 |
| P2 | 多 reviewer 并行 | 大 | 审查更全面 |
| P2 | LaTeX 编译 | 小 | 最终产出 PDF |
| P3 | 翻译支持 | 中 | 中英文互译 |

---

## 建议的 Workflow 升级路线图

```
当前 Workflow
    │
    ▼
Phase A: 结构化写作 (P0)
  ├─ 新增 blueprint_agent → writing_rationale_matrix.md
  ├─ 增强 experiment_summarizer → evidence_bank.md
  ├─ 增强 literature_agent → citation_support_bank.md
  └─ 增强 outline_agent → section_blueprints.md
    │
    ▼
Phase B: 质量控制 (P1)
  ├─ 新增 human_confirm 节点
  ├─ 新增 logic_transfer_checker
  └─ 增强 thesis_reviewer 检查维度
    │
    ▼
Phase C: 场景适配 (P2)
  ├─ 新增 scene_analysis（如果投期刊）
  ├─ 新增 style_profile
  └─ 多 reviewer 并行审查
    │
    ▼
Phase D: 输出增强 (P2-P3)
  ├─ LaTeX 编译
  ├─ 翻译支持
  └─ final_artifact_manifest
```
