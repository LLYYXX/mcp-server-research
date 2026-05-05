# 全源 MCP 静态研究管线（内部说明）

面向「自己人回头看」：说清楚**这一轮任务从头到尾干了什么**、**产物落在哪**。不涉及论文结论；数字以 **`mcpzoo_top1k_expanded` 这条线、末次全量跑通的日志**为准，别次若参数不同会漂移。

---

## 1. 要达成什么

用**可复盘的静态证据**，支撑对「公开罗列、可查源码的 MCP 服务器实现」里**是否大量像薄封装 REST/OpenAPI/SDK** 等主张的**手工判断**。

- **不做**动态 MCP 呼叫、不替你下最终学术结论。  
- **做**多源 listing → 抽样 → 克隆 → 多层静态规则与门闸 → **judgment‑ready 目录**（终审 handoff + DQ）。

---

## 2. 数据来源（listing 从哪来）

以下几条**各自拉记录**，每条里尽量抠 **GitHub 仓库地址**，再进总表（**不是人肉挑、也不是主要靠 GitHub 泛搜**）。

1. **Official Registry + Smithery**  
   同一 loader里：官方目录 **API 分页** + Smithery **一小撮**，这一轮日志里 **`Registries=22062`**（即两行来源**合并后的条数**）。

2. **MCPCorpus**  
   对本地 MCPCorpus 目录做 **文件树扫描**，解析可变格式；这轮 **`14567`** 条量级（损坏 JSON 会 skip，记在 acquisition notes）。

3. **MCPZoo top‑1k**  
   读 **`mcp_servers_top1k.json`**，约 **1000** 条元数据（**不是**整库 MCPZoo 全量；全量线在 acquisition 里标 `not_loaded`）。

4. **MCP‑Universe**  
   未额外配置目录时走代码里的 **`UNIVERSE_SERVERS`**，这轮 **11** 条示例。

**内部细节（implement trick）**  
采集结束会把「服务端 + 有规范仓库 URL」的去重 cohort 另写 **`acquisition/extra_pipeline_records.jsonl`**（约两万行量级）。流水线再把它 **并进 `all_records`**，与上面各路 loader **一起**做一次 `merge_and_deduplicate`——**不是第五种数据源**，只是为了和采集侧 cohort **字段对齐、少丢行**。

本地 **`registry_exports/`** 这轮 **解析出 0 条**，等价于没贡献 listing。

---

## 3. 合并、去重与「池子有多大」

- 各路记录 + **`extra_pipeline_records.jsonl`** → 日志里曾有过 **`56690`** 级别的 **listing 粒度输入**。  
- **`merge_and_deduplicate`**：按规范化仓库 URL（及少数无 URL 时的 fallback key）**合并**，并上来源标签字符串。  
- 输出这轮日志：**`21256` 条去重后的「服务器条目」**（其中有 **不带仓库 URL** 的一千多条，抽样后多数会变成 `not_analyzed`）。

这就是**抽签用的总池**，不是「把各源.loaded 相加」那么简单——中间有大量重复、客户端、无 URL。

---

## 4. 抽样

- **`sample_size` / `max_repos` 均为 3000** 时：**在上一节池子里用固定随机种子不放回抽 3000 条**。  
- **未启用** `--stratified`，即**不是**预先锁死「Registry 条线 X 条、Corpus 条线 Y 条」，最终 **3000** 里是随机落下来的 cohort；来源分布用后验的 `has_*` 布尔看。

---

## 5. 主流水线（克隆 + 静态）

对抽样得到的 **每个 URL**（无 URL 的跳过分析）大致：

1. **克隆**到缓存目录（可设超时）；可开 **`rolling-repo-cache`**：分析完 **`evict` 删掉克隆**，顺带写 **`repo_cache_roll_manifest.jsonl`**。  
2. **`run_all_analyzers`**（OpenAPI/HTTP/Web 框架/Routes/MCP tools/Local/Double‑serialization）→ **`classify`** → API‑first / Native / Hybrid / Unknown。  
3. **`analyze_rest_api_backed_v2`**：同一仓库上再给一套 **REST/薄封装/wrap/GQL-RPC** 等 v2 列；**须在滚动驱逐之前写进出队行**，否则 CSV 上会缺这几列（早期 bug 修复点）。  
4. **`analysis-timeout`**：`ThreadPoolExecutor + join(timeout)`；超时整条标 **`timeout`**（实现上存在超时与删目录时序的竞争，ENOENT 告警属已知噪音层问题）。  
5. **`build_pipeline_results`**：对照**手工流水线工具清单** × 关键字命中，产出 `tool_pipeline_results.csv` 等。  
6. **`generate_all_outputs`**：`repo_level_results.csv/jsonl`、`registry_server_index.csv`、`summary_metrics.json`、`dataset_coverage_report`、`figures_data/` 等。

本轮典型结果量级（仅作占位，以你磁盘上 **`summary_metrics` 为准**）：**3000** 行 cohort，**analysis_ok ~2048**，余下 **缺源码/克隆失败/超时** 等。

---

## 6. Strong handoff（强主张侧）

脚本：**`run_final_strong_claim_handoff.py`**（可由 orchestrator 调起）。

- 若未 `--skip-pipeline`：会先子进程跑一次 **`run.py`**。  
- **`build_roster`**：只对 **`analysis_ok`** 行；磁盘上若无缓存则主要从 CSV **回填**，并 **`merge_openapi` / `assign_review`**（审稿等级、eight signals）。产出 **`repo_level_rest_api_backed_results_large.csv`**。  
- **非 REST transport 抽样审计**、**薄封装抽样审计**（按需再克隆小段）、**Large cohort 的信号表与漏斗**；写 **`rest_api_backed_gate_check_large.csv`、`non_rest_transport_*`、`thin_wrapper_*`、`automation_tool_*`。**  
- transport 抽样为空时需 **空表仍带齐列名**（防 `KeyError`；已实现）。

Strong 产物根目录：**`final_strong_claim_handoff_<suffix>/`**。

---

## 7. Final–final handoff（终审）

脚本：**`build_final_final_handoff.py`**（orchestrator 设环境变量指到对应 `RESULTS` / Strong 目录）。

1. **`repo_level_results` left join Strong 大表**（按规范化 URL）。  
2. 推 **`repo_role`、`valid_*`、`include_in_main_analysis`、`exclusion_reason`、`claim_support_*`**。  
3. 再 merge **`deduped_repo_cohort.csv`** → **`has_mcpcorpus` / `has_official_registry` / `has_mcpzoo_top1k`** 等。  
4. 写 **`figures_data/`**：`coverage_filtering_funnel`、`claim_support_distribution`、`sensitivity_analysis`、`claim_support_by_source`、`source_coverage_summary`……  
5. **Response wrapping**：在 ok 片上分层抽样 Audits，`audit_adjusted_support` 进了 gate。  
6. **Automation verified**：Strong 自动化表上做 **证据强度 verdict**，写 verified 数据集与 gate。  
7. **`claim_gate_check_final.csv`、`data_quality_checks_final.csv`、`FINAL_FINAL_HANDOFF_FOR_JUDGMENT.md`。  

Orchestrator 末尾：**合并 acquisition 摘要、claim validation 抽样、把 precision 行并进 gate、copies cohort/overlap patch DQ**。

终审根目录：**`final_final_claim_handoff_all_sources_<suffix>/`**；分项文件说明见同级 **`README.md`**。

---

## 8. 一键编排入口

```text
python3 orchestrate_all_sources_study.py \
  --artifacts-suffix mcpzoo_top1k_expanded \
  [--skip-acquisition] [--skip-pipeline] \
  --sample-size 3000 --max-repos 3000 \
  ...
```

默认 **rolling-repo-cache** 可由 **`--no-rolling-repo-cache`** 关闭。

---

## 9. 写材料时怎么对外说清楚「来源 → 抽样」四句话版

1. **Registry API + Smithery** 分页/拉列表，本轮合并约 **22062** 条 listing。  
2. **MCPCorpus** 本地树扫 **14567** 条量级 listing。  
3. **top‑1k JSON** ~**1000** 条（非全 MCPZoo）。  
4. **Universe** 嵌入 **11** 条。

**合在一起 → 抠 GitHub → 清洗去重 → 约 `21256` 个服务端条目构成的池 → 随机 `3000` → 克隆 + 静态**。  
内部再并 **`extra_pipeline_records.jsonl`** 这件事**不必对外展开**，记在本文 §2 即可。

---

## 10. 相关路径速查（`suffix=mcpzoo_top1k_expanded`）

以**项目根**为 `{ROOT}`：

| 用途 | 路径 |
|------|------|
| 主流水线产出 | `{ROOT}/results_all_sources_mcpzoo_top1k_expanded/` |
| 采集与子产物 | `{ROOT}/results_all_sources_mcpzoo_top1k_expanded/acquisition/`（含 `extra_pipeline_records.jsonl`、`deduped_repo_cohort.csv`） |
| Strong | `{ROOT}/final_strong_claim_handoff_mcpzoo_top1k_expanded/` |
| Final | `{ROOT}/final_final_claim_handoff_all_sources_mcpzoo_top1k_expanded/` |

---

*文档 Maintainer： whoever 改 orchestrator/acquisition/API 阈值时同步改 §2–§7 与时间相关的数字占位。*
