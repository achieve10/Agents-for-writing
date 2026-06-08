# Thesis Synthesis Multi-Agent Workflow

一个基于 LangGraph 的中文学位论文合成工作流。项目以两篇具有递进关系的
LaTeX 论文及其参考材料为输入，通过多个职责隔离的 Agent 完成材料阅读、研究
主线构建、分节写作、章节审稿、中文表达润色、证据核验和 LaTeX/DOCX 导出。

本仓库只包含通用程序、Agent 合同和公开配置示例，不包含任何论文原文、生成稿、
API 密钥、运行日志、个人路径或项目专属关键词。

## 核心能力

- 严格区分只读输入目录和可写工作目录；
- 将两篇源论文整合为统一的学位论文研究主线；
- 按 `X.Y` 小节生成，降低长文本漏章和截断风险；
- 为每节维护写作记忆，减少背景、定义和结论重复；
- 在写作时注入段落级 `writing_rationale_matrix`；
- 章节生成后先审稿，再进行中文学术表达和去 AI 味润色；
- 确定性保护公式、数字、引用键、标题和专有名词；
- 润色保真复审失败两次后自动恢复原章节；
- 检查引用、论断来源、文本复用和跨章节逻辑；
- 仅收录正文实际引用的文献，并按首次出现顺序输出 `[编号]`；
- 导出 LaTeX、DOCX 和 BibTeX。

## 工作流概览

```text
输入扫描与材料解析
        ↓
两篇论文递进关系与论文主线
        ↓
大纲与段落级写作蓝图
        ↓
按节写作
        ↓
章节审稿 → 章节记忆 → 中文润色 → 语义保真复审
        ↓
证明、过渡与实验证据整理
        ↓
全文审稿与定向修订
        ↓
完整性、引用、重合和逻辑迁移检查
        ↓
确定性交付校验
        ↓
LaTeX / DOCX / BibTeX
```

主要实现位置：

```text
paper_workflow/graph.py      LangGraph 节点和路由
paper_workflow/runtime.py    Agent 调用、章节循环和质量门
paper_workflow/config.py     配置解析与输入输出隔离校验
paper_workflow/exporters.py  LaTeX 与 DOCX 导出
agents/                      Agent 系统提示词
tests/                       自动化测试
```

## 环境要求

- Python 3.10 或更高版本；
- 一个兼容 Anthropic Messages API 的模型服务；
- 可选：Pandoc。未安装时 DOCX 导出会使用 `python-docx`；
- 可选：支持图片输入的模型，用于实验图分析。

## 安装

### Windows PowerShell

```powershell
git clone https://github.com/YOUR_NAME/YOUR_REPOSITORY.git
cd YOUR_REPOSITORY

python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

### Linux/macOS

```bash
git clone https://github.com/YOUR_NAME/YOUR_REPOSITORY.git
cd YOUR_REPOSITORY

python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

## 配置

### 1. 创建私有配置

```powershell
Copy-Item config.yaml.example config.yaml
Copy-Item .env.local.example .env.local
```

Linux/macOS：

```bash
cp config.yaml.example config.yaml
cp .env.local.example .env.local
```

`config.yaml` 和 `.env.local` 已被 Git 忽略，不要使用 `git add -f` 强制提交。

### 2. 准备目录

`workspace_root` 必须位于 `input_root` 之下，但输入材料必须位于
`workspace_root` 之外：

```text
project-root/                       # input_root
├── private-input/
│   ├── paper-1.tex
│   ├── paper-2.tex
│   ├── simulations/
│   ├── references/
│   └── context/
└── thesis-workflow/                # workspace_root / Git 仓库
    ├── memory/
    ├── drafts/
    ├── reports/
    └── outputs/
```

配置中的关键规则：

- `input_root`：私有输入区和工作流目录的共同父目录；
- `workspace_root`：位于 `input_root` 下的本项目可写目录；
- 必须配置恰好两篇 `manuscripts`；
- 源论文不能放在 `workspace_root` 内；
- `memory`、`drafts`、`reports`、`outputs` 必须位于 `workspace_root` 内。

示例：

```yaml
input_root: "/absolute/path/to/project-root"
workspace_root: "/absolute/path/to/project-root/thesis-workflow"

input:
  manuscripts:
    - "/absolute/path/to/project-root/private-input/paper-1.tex"
    - "/absolute/path/to/project-root/private-input/paper-2.tex"
  simulation_directories:
    - "/absolute/path/to/project-root/private-input/simulations"
  simulation_files: []
  additional_context: []
  reference_roots:
    - "/absolute/path/to/project-root/private-input/references"
```

### 3. 配置文献检索

研究主题和项目专属关键词只应写入私有 `config.yaml`：

```yaml
literature:
  providers: ["crossref", "arxiv"]
  queries:
    - "your research topic review"
    - "your method family comparison"
  topics:
    - "theoretical foundations"
    - "representative methods"
    - "experimental evidence"
    - "open limitations"
```

如需阻止模型混入其他项目的术语，可配置：

```yaml
workflow:
  forbidden_terms:
    - "UnrelatedDataset"
    - "UnrelatedMethod"
```

这些词不应写死在公开代码或 Agent Prompt 中。

### 4. 配置模型服务

编辑 `.env.local`：

```dotenv
LLM_BASE_URL=https://your-provider.example
LLM_MESSAGES_PATH=/v1/messages
LLM_API_KEY=your-secret-key
LLM_MAX_TOKENS=16000

LLM_MODEL_SOURCE_READER=reader-model
LLM_MODEL_CHAPTER_WRITER=writer-model
LLM_MODEL_CHAPTER_REVIEWER=reviewer-model
LLM_MODEL_ACADEMIC_STYLE_REVISER=writer-model
LLM_MODEL_THESIS_REVIEWER=reviewer-model
LLM_MODEL_THESIS_REVISER=writer-model
```

启用 `require_distinct_writer_reviewer` 时，写作模型和全文审稿模型必须不同。

## 运行

### 第一步：本地验证

该模式不调用模型和网络，也不会生成论文：

```powershell
.\.venv\Scripts\python.exe run_workflow.py --config config.yaml --dry-run --verbose
```

Linux/macOS：

```bash
python run_workflow.py --config config.yaml --dry-run --verbose
```

### 第二步：正式生成

```powershell
.\.venv\Scripts\python.exe run_workflow.py --config config.yaml --use-llm --verbose
```

### 从 checkpoint 恢复

```powershell
.\.venv\Scripts\python.exe run_workflow.py --config config.yaml --use-llm --resume --verbose
```

如果章节契约发生变化，旧 checkpoint 会被拒绝，避免旧结构污染新稿。

## 输出文件

默认输出目录：

```text
memory/    checkpoint、章节记忆、证据库和引用库
drafts/    中间稿、写作蓝图和最终交付 Markdown
reports/   章节审稿、引用、完整性、文本重合和逻辑检查报告
outputs/   thesis_draft.tex、thesis_draft.docx、references.bib
```

以上目录可能包含未公开论文内容，默认全部被 `.gitignore` 排除。

## Agent 定制

Agent Prompt 位于 `agents/*.md`。公开 Prompt 应描述通用职责，不应包含：

- 真实论文题目；
- 作者、学校、导师或实验室名称；
- 私有方法名、数据集名和文件名；
- 本机绝对路径；
- 未发表结论或实验数值；
- API 地址、账号或密钥。

项目专属内容应放在私有 `config.yaml`、输入材料或运行时生成的 memory 中。

修改 Agent Prompt 后建议运行：

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_agent_prompts.py -q -p no:cacheprovider
```

## 测试

```powershell
$env:PYTHONDONTWRITEBYTECODE="1"
.\.venv\Scripts\python.exe -m pytest -q -s -p no:cacheprovider
```

Linux/macOS：

```bash
PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -s -p no:cacheprovider
```

## 第三方参考与致谢

本项目的多 Agent 职责划分、学术审稿维度和中文表达检查思路曾参考以下公开
项目：

- [Leey21/awesome-ai-research-writing](https://github.com/Leey21/awesome-ai-research-writing)
- [Imbad0202/academic-research-skills](https://github.com/Imbad0202/academic-research-skills)

本仓库没有打包上述项目的 Skill 文件，也没有逐字复制其完整 Prompt；公开的
`agents/*.md` 是结合本工作流重新组织的 Agent 合同。使用或重新引入上游内容
时，应以其仓库当前许可证为准。截至 2026 年 6 月 7 日，
`academic-research-skills` 采用 CC BY-NC 4.0，衍生使用需要署名并遵守非商业
限制；`awesome-ai-research-writing` 根目录未提供明确的 `LICENSE` 文件，
不应在没有得到许可的情况下直接复制其完整 Prompt。
