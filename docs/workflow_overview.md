# Thesis Synthesis Workflow — 完整流程概览 (PaperSpine Compliant)

## 总体流程图

```
┌─────────────────────────────────────────────────────────────────────┐
│                        START                                        │
└────────────────────────┬────────────────────────────────────────────┘
                         ▼
┌─────────────────────────────────────────────────────────────────────┐
│  [1] entry / initialize                                             │
│      初始化工作空间，创建目录，加载配置                                   │
└────────────────────────┬────────────────────────────────────────────┘
                         ▼
╔═══════════════════════════════════════════════════════════════════════╗
║                    PHASE 1: 信息采集 (Research)                       ║
╚═══════════════════════════════════════════════════════════════════════╝
                         ▼
┌─────────────────────────────────────────────────────────────────────┐
│  [2] scan_sources         扫描所有输入文件                             │
│  [3] source_reader        深度阅读两篇源论文                           │
│  [4] reference_pdf_reader 读取参考文献 PDF                            │
│  [5] scene_analyst        分析目标场景要求                             │
│  [6] progression_mapper   分析论文递进关系                             │
│  [7] thesis_mainline_builder 构建论文主线                             │
│  [8] literature_agent     多关键词文献搜索 (8查询×2API)                 │
│  [9] citation_bank_builder 构建引用支持库                             │
│  [10] claim_source_builder 建立章节-来源映射                           │
└────────────────────────┬────────────────────────────────────────────┘
                         ▼
╔═══════════════════════════════════════════════════════════════════════╗
║                    GATE 1: 论文整合检查                                ║
╚═══════════════════════════════════════════════════════════════════════╝
                         ▼
┌─────────────────────────────────────────────────────────────────────┐
│  [11] thesis_integration_gate                                        │
│       ┌── PASS ───┐    ┌── FAIL ───┐                                │
│       │  继续      │    │ human_stop│                                 │
│       └─────┬──────┘    └──────────┘                                 │
└─────────────┼───────────────────────────────────────────────────────┘
              ▼
╔═══════════════════════════════════════════════════════════════════════╗
║                    PHASE 2: 规划 (Planning)                           ║
╚═══════════════════════════════════════════════════════════════════════╝
              ▼
┌─────────────────────────────────────────────────────────────────────┐
│  [12] outline_agent        生成详细大纲 (章-节-小节)                    │
│  [13] blueprint_agent      创建写作理由矩阵 (段落级执行计划)             │
│  [14] human_confirm        确认论文动机和计划                          │
└────────────────────────┬────────────────────────────────────────────┘
                         ▼
╔═══════════════════════════════════════════════════════════════════════╗
║          PHASE 3: 写作 (Writing) + 动态文献搜索                        ║
║  ┌────────────────────────────────────────────────────────────────┐  ║
║  │ [15] chapter_writer                                            │  ║
║  │   第1轮：生成初稿 + [LIT_SEARCH: 关键词 | 目的] 标记             │  ║
║  │   → 解析标记 → Crossref/Arxiv 搜索 → LLM 评估相关性             │  ║
║  │   → 命中文献加入 references.bib                                 │  ║
║  │   第2轮：修订稿，标记替换为 \cite{key}                           │  ║
║  │   最多2轮动态搜索循环                                            │  ║
║  └────────────────────────────────────────────────────────────────┘  ║
║  [16] transition_writer    添加章节过渡段                             ║
║  [17] experiment_summarizer 读代码+看图+读论文 → 实验总结              ║
║  [18] evidence_bank_builder 构建结构化证据库                          ║
║  [19] thesis_assembler     组装完整草稿                              ║
└────────────────────────┬────────────────────────────────────────────┘
                         ▼
╔═══════════════════════════════════════════════════════════════════════╗
║                    PHASE 4: 审查-修订循环                              ║
╚═══════════════════════════════════════════════════════════════════════╝
                         ▼
┌─────────────────────────────────────────────────────────────────────┐
│  [20] thesis_reviewer      审查论文质量                               │
│       ┌── PASS ──┐  ┌── FAIL (≤3轮) ──┐  ┌── FAIL (>3轮) ──┐       │
│       │ integrity │  │ thesis_reviser  │  │   human_stop    │       │
│       │ _audit    │  └───────┬─────────┘  └─────────────────┘       │
│       └────┬──────┘          │                                      │
└────────────┼─────────────────┼──────────────────────────────────────┘
             │                 ▼
             │  ┌──────────────────────────────────────────────────┐
             │  │  [21] thesis_reviser  逐条修订                     │
             │  │       ┌── 全部解决 ──┐  ┌── 有未解决 ──┐           │
             │  │       │ thesis_reviewer│  │ human_stop  │           │
             │  │       └──────┬────────┘  └─────────────┘           │
             │  └──────────────┼─────────────────────────────────────┘
             │                 └──→ 回到 [20] (循环，最多3轮)
             ▼
╔═══════════════════════════════════════════════════════════════════════╗
║                    PHASE 5: 质量门禁 (Quality Gates)                   ║
╚═══════════════════════════════════════════════════════════════════════╝
             ▼
┌─────────────────────────────────────────────────────────────────────┐
│  [22] integrity_audit      完整性审计 (artifact/claim/citation/math) │
│       ┌── PASS ──┐    ┌── FAIL ──┐                                  │
│       │ citation  │    │ reviser  │                                  │
│       │ _checker  │    │ 或 stop  │                                  │
│       └────┬──────┘    └─────────┘                                  │
└────────────┼────────────────────────────────────────────────────────┘
             ▼
┌─────────────────────────────────────────────────────────────────────┐
│  [23] citation_checker     验证引用完整性 + claim来源                  │
│       ┌── PASS ──┐    ┌── FAIL ───┐                                │
│       │ overlap   │    │ human_stop│                                 │
│       │ _checker  │    └──────────┘                                 │
│       └────┬──────┘                                                  │
└────────────┼────────────────────────────────────────────────────────┘
             ▼
┌─────────────────────────────────────────────────────────────────────┐
│  [24] overlap_checker      检查文字重叠率                             │
│       ┌── PASS ──┐    ┌── FAIL ──────────┐                         │
│       │ logic     │    │ thesis_reviser   │                         │
│       │ _transfer │    │ 或 human_stop   │                         │
│       └────┬──────┘    └─────────────────┘                          │
└────────────┼────────────────────────────────────────────────────────┘
             ▼
┌─────────────────────────────────────────────────────────────────────┐
│  [25] logic_transfer_checker 源论文→论文 逻辑转移完整性                │
│       ┌── PASS ──┐    ┌── FAIL → chapter_writer 补充 ──┐            │
│       │ exporter  │    │ 或 human_stop                  │            │
│       └────┬──────┘    └───────────────────────────────┘            │
└────────────┼────────────────────────────────────────────────────────┘
             ▼
╔═══════════════════════════════════════════════════════════════════════╗
║                    PHASE 6: 导出 (Export)                             ║
╚═══════════════════════════════════════════════════════════════════════╝
             ▼
┌─────────────────────────────────────────────────────────────────────┐
│  [26] exporter   导出 .tex + .docx + .bib                           │
│  [27] complete   工作流完成                                           │
└─────────────────────────────────────────────────────────────────────┘


═══════════════════════════════════════════════════════════════════════
异常停止点：human_stop
═══════════════════════════════════════════════════════════════════════
触发条件：
  - thesis_integration_gate FAIL
  - thesis_reviewer FAIL 超过3轮
  - integrity_audit 有 BLOCKED findings
  - citation_checker FAIL
  - overlap_checker FAIL 且有未解决冲突
  - logic_transfer_checker FAIL 且无法自动修复

处理方式：
  → 生成 memory/user_resolution_template.md
  → 用户填写 Decision 后用 --resume 恢复
```

---

## 各 Agent 详细说明

### Phase 1: 信息采集 (10 个节点)

| # | Agent | 功能 | 输入 | 输出 | 模型 |
|---|-------|------|------|------|------|
| 1 | `initialize` | 初始化工作空间 | config.yaml | memory 目录 | — |
| 2 | `scan_sources` | 扫描所有输入文件 | manuscripts, sim, refs | source_manifest.json | — |
| 3 | `source_reader` | 深度阅读源论文 | 两篇 .tex (120K chars) | paper1/2_summary.md | mimo-v2.5-pro |
| 4 | `reference_pdf_reader` | 读取参考文献 PDF | cankaowenxian/*.pdf | reference_pdf_notes.md | mimo-v2.5-pro |
| 5 | `scene_analyst` | 分析目标场景要求 | thesis mainline | scene_analysis.md | mimo-v2.5-pro |
| 6 | `progression_mapper` | 分析论文递进关系 | source_notes | paper_progression_map.md | mimo-v2.5-pro |
| 7 | `thesis_mainline_builder` | 构建论文主线 | progression_map | thesis_mainline.md | mimo-v2.5-pro |
| 8 | `literature_agent` | 多关键词文献搜索 | 8 queries × 2 APIs | references.bib, related_work_notes.md | mimo-v2.5-pro |
| 9 | `citation_bank_builder` | 构建引用支持库 | refs + lit_notes + outline | citation_support_bank.md | mimo-v2.5-pro |
| 10 | `claim_source_builder` | 建立章节-来源映射 | — | chapter_source_map.md | — |

### Phase 2: 规划 (3 个节点)

| # | Agent | 功能 | 输入 | 输出 | 模型 |
|---|-------|------|------|------|------|
| 11 | `thesis_integration_gate` | 检查论文可整合性 | progression_map | thesis_integration_report.md | mimo-v2.5-pro |
| 12 | `outline_agent` | 生成详细大纲 | mainline + progression + source | outline.md | mimo-v2.5-pro |
| 13 | `blueprint_agent` | 创建写作理由矩阵 | outline + mainline + literature | writing_rationale_matrix.md | mimo-v2.5-pro |
| 14 | `human_confirm` | 确认论文动机 | mainline + matrix | motivation_confirmation.md | — |

### Phase 3: 写作 (5 个节点)

| # | Agent | 功能 | 输入 | 输出 | 模型 |
|---|-------|------|------|------|------|
| 15 | `chapter_writer` | 核心写作 + 动态文献搜索 | 源论文 + 大纲 + 文献 + 实验 | chapter_draft.md | mimo-v2.5-pro |
| 16 | `transition_writer` | 添加章节过渡 | chapter_draft + mainline | chapter_draft_with_transitions.md | mimo-v2.5-pro |
| 17 | `experiment_summarizer` | 读代码+看图+读论文 | .m + .png(视觉) + .tex | experiment_evidence_map.md | mimo-v2.5-pro + mimo-v2.5 |
| 18 | `evidence_bank_builder` | 构建结构化证据库 | sim code + experiment summary | evidence_bank.md | mimo-v2.5-pro |
| 19 | `thesis_assembler` | 组装完整草稿 | chapter_draft + experiment | thesis_draft.md | — |

### Phase 4: 审查-修订 (2 个节点, 循环最多3轮)

| # | Agent | 功能 | 输入 | 输出 | 模型 |
|---|-------|------|------|------|------|
| 20 | `thesis_reviewer` | 审查论文质量 | thesis_draft | review_report.md | mimo-v2.5 |
| 21 | `thesis_reviser` | 逐条修订 | draft + review_report | draft_revision_N.md | mimo-v2.5 |

### Phase 5: 质量门禁 (4 个节点)

| # | Agent | 功能 | 输入 | 输出 | 模型 |
|---|-------|------|------|------|------|
| 22 | `integrity_audit` | 完整性审计 | draft + bibtex + evidence | integrity_audit.md | mimo-v2.5-pro |
| 23 | `citation_checker` | 引用完整性检查 | draft + claims + refs | citation_report.md | mimo-v2.5-pro |
| 24 | `overlap_checker` | 文字重叠检查 | draft + source texts | overlap_report.md | — |
| 25 | `logic_transfer_checker` | 源论文→论文逻辑完整性 | draft + source papers | logic_transfer.md | mimo-v2.5-pro |

### Phase 6: 导出 (2 个节点)

| # | Agent | 功能 | 输入 | 输出 | 模型 |
|---|-------|------|------|------|------|
| 26 | `exporter` | 导出最终文件 | draft + bibtex | .tex + .docx + .bib | mimo-v2.5-pro |
| 27 | `complete` | 标记完成 | — | 状态 | — |

---

## PaperSpine 合规性清单

| PaperSpine 要求 | 当前状态 | 对应节点 |
|----------------|---------|---------|
| ✅ writing_rationale_matrix | 已实现 | blueprint_agent |
| ✅ confirmed_motivation | 已实现 | human_confirm |
| ✅ citation_support_bank | 已实现 | citation_bank_builder |
| ✅ evidence_bank | 已实现 | evidence_bank_builder |
| ✅ logic_transfer_audit | 已实现 | logic_transfer_checker |
| ✅ integrity_audit | 已实现 | integrity_audit |
| ✅ scene_analysis | 已实现 | scene_analyst |
| ✅ section_blueprints | 已实现 | outline_agent (增强) |
| ✅ figure_asset_map | 已实现 | experiment_summarizer (列出图片) |
| ✅ claim_register | 已实现 | [CLAIM] 标记 + claim_source_matrix |
| ✅ dynamic literature search | 已实现 | chapter_writer (LIT_SEARCH 标记) |
| ✅ vision model for figures | 已实现 | experiment_summarizer (mimo-v2.5) |
| ⚠️ multi-reviewer parallel | 未实现 | 当前只有1个reviewer |
| ⚠️ LaTeX compilation | 未实现 | 只导出.tex，未编译PDF |
| ⚠️ translation | 未实现 | 无翻译功能 |
| ⚠️ style_profile | 未实现 | 无独立风格分析 |

---

## 文件输出清单

```
_agent_workflow/
├── memory/
│   ├── paper1_summary.md
│   ├── paper2_summary.md
│   ├── reference_pdf_notes.md
│   ├── scene_analysis.md              ← NEW
│   ├── paper_progression_map.md
│   ├── thesis_mainline.md
│   ├── references.bib
│   ├── related_work_notes.md
│   ├── citation_support_bank.md       ← NEW
│   ├── chapter_source_map.md
│   ├── experiment_evidence_map.md
│   ├── evidence_bank.md               ← NEW
│   ├── claim_source_matrix.md
│   ├── dynamic_lit_search_log.md
│   ├── decision_log.md
│   └── user_resolution_template.md
├── drafts/
│   ├── outline.md
│   ├── writing_rationale_matrix.md    ← NEW
│   ├── chapter_draft.md
│   ├── chapter_draft_with_transitions.md
│   ├── thesis_draft.md
│   └── draft_revision_N.md
├── reports/
│   ├── thesis_integration_report.md
│   ├── review_report.md
│   ├── integrity_audit.md             ← NEW
│   ├── citation_report.md
│   ├── overlap_report.md
│   └── logic_transfer.md              ← NEW
└── outputs/
    ├── thesis_draft.tex
    ├── thesis_draft.docx
    └── references.bib
```
