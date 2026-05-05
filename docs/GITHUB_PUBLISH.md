# 推到 GitHub（公开、脱敏）

本仓库已通过 **`.gitignore`** 排除：本地数据集、`results*`、`final_*`、缓存、checkpoint、`-o`/`nohup` 日志、过榜 JSON 等大文件。**代码中的默认路径已去掉硬编码 HOME**（参见 `build_final_final_handoff.py` 中的 `MCP_RESEARCH_ROOT` / 脚本同级目录）。

## 1. 本机已完成

- `git` 可用的工作树（见仓库根 `.gitignore`）。

## 2. 登录 GitHub CLI

```bash
gh auth login
```

按提示浏览器或 token 均可（**不要将 token 写入仓库**）。

## 3. 初始化并首提（在项目根）

```bash
cd /home/lyx/workspace/fdueblab/mcp-server-research   # 按你的实际路径
git init -b main
git add -A
git status   # 确认没有 checkpoint、results、*.log、data_sources、mcp_servers_top1k.json
git commit -m "Initial snapshot: MCP static research pipeline (sanitized)"
```

若 `git status` 仍出现本应忽略的文件，检查 `.gitignore` 是否在第一次 `git add` 之前已提交。

## 4. 在 GitHub 建库并推送

将 `YOUR_ORG` / `YOUR_REPO` 换成你的命名。

```bash
gh repo create YOUR_ORG/YOUR_REPO --public --source=. --remote=origin --push
```

若远端已建好空仓库，也可手动：

```bash
git remote add origin https://github.com/YOUR_ORG/YOUR_REPO.git
git push -u origin main
```

## 5. 脱敏自检清单

- [ ] 全文搜索 `ghp_`、`sk-`、Bearer 明文、内网域名（若不合适公开）。README 仅用 `$GITHUB_TOKEN` / `--github-token` 占位。  
- [ ] 不要提交 **`data_sources/`**（含克隆的 Corpus，文件内可能有示例占位符 API key 文本）。  
- [ ] **`mcp_servers_top1k.json`** 若需开源可单独发 Release 附件或大文件存储，不作为默认镜像内容亦可。  
- [ ] **`results_*`、`final_*`、`handoff_*`** 仅存内部归档磁盘，不进公共 git；**`seed_data/`** 中的小额 CSV 可随代码提交（Strong handoff 种子），勿把完整 handoff 目录误加进 `git add`。
