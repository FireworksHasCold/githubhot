# GitHub 每周精选 · GitHub Hot Weekly

每周五下午自动汇总 GitHub 周趋势榜与过去 7 天每日热榜，严选 Top 5 主推项目 + 5 个互不重复的 AI / 效率工具加餐，深度通读 README 生成中文解读、核心亮点与适用场景。电脑与手机均可浏览，纯 Python 3.11+ 标准库与原生 HTML/CSS/JS，零外部依赖。

## 本地运行（Windows / macOS / Linux 通用）

在项目根目录直接执行（无需手动设置 `PYTHONPATH`）：

```powershell
# 生成一期最新周报并预览推送内容（不发真实通知）
python scripts/run_daily.py --mode weekly --dry-run

# 启动本地网页预览
python scripts/serve.py
```

如需运行离线单元测试（Windows PowerShell）：

```powershell
$env:PYTHONPATH = 'src'
python -m unittest discover -s tests -v
```

浏览器打开 `http://127.0.0.1:8787/`。不要直接双击 `docs/index.html`（浏览器会阻止 `file://` 读取 JSON）。

## 推送节奏与选品规则

- **每周五推送**：每周五北京时间 **16:00** 主推周报（**16:40** 和 **17:30** 自动补跑防漏触发），已发送本周周报时后续补跑自动跳过。
- **每日静默沉淀**：每天北京时间 **08:30** 后台静默采集日榜快照（不推送打扰手机），为每周五周报提供 7 天真实上榜天数与持续热度依据。
- **周报去水与智能返场**：
  - 结合 GitHub 官方周趋势榜（`since=weekly`）与近 7 天日榜快照综合评分，自动过滤明显低信息量/非技术收藏类水货仓库；
  - 每期 Top 5 中保留 **3~5 个全新重磅项目**，并允许最多 **2 个上周推过、本周依然持续大爆的现象级项目返场**（标注 `持续火爆 · 第 2 次推荐`），避免偶尔漏看就彻底错过；同一项目最多连续推荐 2 周，防止霸屏。
  - 网页端额外提供 5 个与主推零重合的 **AI 与效率加餐** 项目。

## 深度中文解读（零 Key 默认可读 + 可选免费/低价大模型升级）

1. **零 Key 增强模式（默认开启）**：自动读取入选项目前 14,000 字 README 精华，穿透多语言徽章区，提取项目核心定位、真实功能特性要点，并套用技术专有名词保护词表（保留 `Cursor`、`Agent`、`MCP`、`Apache 2.0` 等原文），无需任何付费 API Key。
2. **接入大模型升级为“专业主编级”点评（强烈推荐，可选免费模型）**：在仓库 Secrets 配置任意 OpenAI 兼容接口（`LLM_API_BASE`、`LLM_API_KEY`、`LLM_MODEL`，例如智谱免费 GLM-4-Flash、硅基流动免费模型或 DeepSeek），每周仅调用 10 次即可让大模型通读完整 README 写出更具洞察力的中文深度周报。

## 推送通道配置（GitHub Actions Secrets）

在仓库 **Settings → Secrets and variables → Actions** 中按需填写：

- **企业微信群机器人**：`WECOM_WEBHOOK_URL`（支持完整 Markdown 周报排版，含一句话定位、亮点、适用人群与网页直达链接，自动控制在 4000 字节内）。
- **iPhone 原生锁屏推送（Bark）**：`BARK_URL`（粘贴 Bark App 复制的链接或设备 Key，自动控制在 1500 字节内，点击通知直达网页阅读完整周报）。
- **可选变量（Repository Variables）**：`WEEKLY_MAX_RETURNS`（每期返场上限，默认 `2`）、`WEEKLY_COOLDOWN_WEEKS`（默认 `4`）、`USE_GITHUB_MODELS`（默认 `true`）、`GITHUB_MODELS_MODEL`（默认 `openai/gpt-4o-mini`）。

## 命令参考

```text
python scripts/run_daily.py [--mode weekly|daily] [--date YYYY-MM-DD] [--week YYYY-Www]
                            [--output-dir docs/data] [--dry-run] [--no-push]
                            [--no-translate] [--site-url URL] [--strict-push]
                            [--cooldown-days 7] [--max-returns 2]
```
