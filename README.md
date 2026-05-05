# MCP 服务器静态研究管线（fdueLab）

## 工具在做什么

面向**可复盘的静态实证**，从多源公开 listing 构建队列、抽样、克隆，对仓库做规则化静态扫描与门闸，产出 **judgment‑ready** CSV/JSON/Markdown。**不执行 MCP 服务器运行时、不做动态协议调用、不替你下论文结论**。

## 端到端流程（与现状代码一致）

1. **采集** `all_sources_acquisition.py` / `orchestrate_all_sources_study.py`（未 `--skip-acquisition` 时）  
   - 合并 **Official Registry + Smithery**（API）、**MCPCorpus 本地树扫描**、**`mcp_servers_top1k.json`（MCPZoo top‑1k 元数据）**、**嵌入的 MCP‑Universe 11 条**、可选 **`registry_exports/`**（目录在，解析条数可为 0）。  
   - 写 **`server_source_index.csv`、`deduped_repo_cohort.csv`、`source_acquisition_report.csv`**；并写 **`acquisition/extra_pipeline_records.jsonl`**——与采集索引同构的「流水线回灌」，**不是另一类公开源**。

2. **主流水线** `run.py`  
   - `all_records =` 各路 loader 记录 + `--extra-records-jsonl`；**`merge_and_deduplicate`** → 去重池；**`sample_repos`/`max_repos`** 抽签；可开 **`--rolling-repo-cache`**（克隆→分析→驱逐，见 `repo_cache_roll_manifest.jsonl`）。  
   - **多分析器** → **`classify`**（API-first / Native / Hybrid / Unknown）；再 **`analyze_rest_api_backed_v2`** 写 REST/薄封装/response wrap 等 **v2 列**（滚动缓存下须在驱逐前写入行）。  
   - 输出 **`repo_level_results`、`summary_metrics.json`、`registry_server_index.csv`**、**`figures_data/`** 等。

3. **Strong handoff** `run_final_strong_claim_handoff.py`  
   - 建 roster、transport/thin 抽样审计、大屏与 **`rest_api_backed_gate_check_large.csv`**、自动化工具表等（输出 `final_strong_claim_handoff_<suffix>/`）。

4. **终审** `build_final_final_handoff.py`（由编排器设 `FINAL_FINAL_OUT` 等环境变量）  
   - 合并 claim 表、funnel、sensitivity、wrapping 审计、automation verified、**`claim_gate_check_final.csv`**、**`data_quality_checks_final.csv`**、**`FINAL_FINAL_HANDOFF_FOR_JUDGMENT.md`**（`final_final_claim_handoff_all_sources_<suffix>/`）。

5. **编排** `orchestrate_all_sources_study.py`  
   - `--artifacts-suffix` 切换 `results_*` / Strong / Final 根目录；收尾合并 acquisition 报告、claim validation、补 DQ 等。

**内部说明（更细口径）**：见 `docs/INTERNAL_ALL_SOURCES_STUDY.md`。  
**终审目录内各文件释义**：见对应 `final_final_.../README.md`（若有）。

## 安装

```bash
pip install -r requirements.txt
```

依赖：`pandas`, `pyarrow`, `pyyaml`, `tqdm`, `requests`, `scipy`。

## 你需要自备的数据

公开 Git 镜像**默认不包含**（`.gitignore`）：

- **`data_sources/MCPCorpus`**（或环境变量 `MCPCORPUS_DIR`）  
- **`data_sources/MCPZoo`**（若走本地树；全量 zoo 未内置）  
- **`mcp_servers_top1k.json`**（约 6MB，可放仓库根；GitHub 快照可忽略该文件并在 README 写明获取方式）  
- **`registry_exports/`** 下导出文件（可为空）

**随仓库提交的脱敏小额数据**：`seed_data/rest_api_backed/automation_tool_pipeline_dataset_expanded.csv`——供 `run_final_strong_claim_handoff.py` 在未跑过 REST handoff 时作为 automation 表种子；若本机已有 `final_handoff_rest_api_backed/automation_tool_pipeline_dataset_expanded.csv`，脚本**优先使用该文件**。

## 常用命令

```bash
# 采集 + 主流水线 + Strong + Final（示例：本研究 suffix）
python orchestrate_all_sources_study.py \
  --artifacts-suffix mcpzoo_top1k_expanded \
  --sample-size 3000 --max-repos 3000 \
  --registry-max-pages 0

# 仅重做 handoff（沿用已有 results，跳过采集与 run.py）
python orchestrate_all_sources_study.py \
  --artifacts-suffix mcpzoo_top1k_expanded \
  --skip-acquisition --skip-pipeline \
  --sample-size 3000 --max-repos 3000

# 仅跑主流水线
python run.py --help

# Strong 单层
python run_final_strong_claim_handoff.py --help

# Final 单层（需环境变量 FINAL_FINAL_OUT / CLAIM_RESULTS_DIR / CLAIM_STRONG_HANDOFF）
python build_final_final_handoff.py
```

可选：`--rolling-repo-cache`（编排默认开启，可用 **`--no-rolling-repo-cache`** 关闭）。

GitHub enrichment：通过 **`--github-token`** 或环境变量 **`GITHUB_TOKEN`** 传入 PAT；**不要将 token 写入仓库**。

### `run.py` 主要 CLI（节选）

| 选项 | 说明 |
|------|------|
| `--mcpcorpus-dir` / `--registry-input-dir` / `--mcpzoo-dir` | 数据源路径 |
| `--extra-records-jsonl` | 采集生成的 `extra_pipeline_records.jsonl` |
| `--sample-size` / `--max-repos` / `--seed` | 抽样规模与种子 |
| `--registry-max-pages` | `0` 表示_registry 分页不设上限 |
| `--rolling-repo-cache` | 克隆后分析完驱逐缓存 |
| `--clone-timeout` / `--analysis-timeout` | 超时（秒） |
| `--metadata-only` / `--skip-clone` | 元数据或无克隆模式 |
| `--stratified` + `--tier-a-target`/`--tier-b-target` | 分层抽样（与非 stratified 二选一语义） |

## 环境与路径

- **`MCP_RESEARCH_ROOT`**：`build_final_final_handoff.py` 等兜底项目根目录；未设置时使用**脚本所在目录**。  
- 编排会向子进程写入 **`FINAL_FINAL_OUT`、`CLAIM_RESULTS_DIR`、`CLAIM_STRONG_HANDOFF`、`CLAIM_DEDUP_COHORT_CSV`**。

## GitHub 公开快照（脱敏）

本仓库 `.gitignore` 排除了这些内容以免误传：**大块采集数据、`results*`、`final_*`（整目录）、`handoff_*`、缓存、checkpoint、密钥、过大的 `mcp_servers_top1k.json`**。例外：根下 **`seed_data/`** 内随代码提交的小表（见上），以便公开克隆能跑通 Strong handoff 的 automation 分支。

首次推到 GitHub 的步骤见 **`docs/GITHUB_PUBLISH.md`**。

---

## 研究议程（可由数据支撑，但不工具保证成立）

与原设计一致：**API-first vs Native-tool**、REST/API wrapper 静态信号 prevalence、路由与 tool 数量关系、流水线工具类目、tier 拆分等——具体数字以本地跑出的 **`summary_metrics.json`** 与各 handoff CSV 为准。

## 已知局限（摘要）

静态启发式 Regex/AST；大 monorepo 单仓一桶；阈值未经人工校准；滚动缓存与超时线程存在目录竞态类日志噪音。**不输出研究结论**，仅提供事实 artefacts。
