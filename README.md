# GitHub 每日热榜 · GitHub Hot Daily

每天自动生成全站最火 Top 5 和 AI / 效率工具精选，提供中文速读、历史日期、搜索、收藏和已读标记。电脑与手机均可使用。使用 Python 3.11+ 标准库及原生 HTML/CSS/JavaScript，无需安装 pip 包、Node 或数据库。

## 本地运行（Windows / macOS / Linux 通用）

在项目根目录直接执行（**无需手动设置 `PYTHONPATH`**）：

```powershell
python scripts/run_daily.py --dry-run
python scripts/serve.py
```

如需运行离线单元测试（Windows PowerShell）：

```powershell
$env:PYTHONPATH = 'src'
python -m unittest discover -s tests -v
```

浏览器打开 `http://127.0.0.1:8787/`。不要直接双击 `docs/index.html`：浏览器安全策略会禁止 `file://` 协议读取本地 JSON 数据。预览服务仅监听本机，按 Ctrl+C 退出。可用 `python scripts/serve.py --port 9000 --no-open` 自定义端口并关闭自动打开。

也支持模块方式运行（Linux/macOS：`PYTHONPATH=src python -m githubhot --dry-run`；Windows PowerShell 需先 `$env:PYTHONPATH = 'src'` 再运行 `python -m githubhot --dry-run`）。

首次采集需要联网，可不填任何 Key。默认尝试免费中文翻译；失败后自动采用中文定位、原简介和真实指标。离线测试不访问外部网络。关闭采集期间的翻译可用 `--no-translate` 或 `DISABLE_AUTO_TRANSLATE=1`。

## 约 5 分钟开启免费网页和定时更新

1. 在 GitHub 新建公开仓库，将此目录文件上传或通过 Git 推送到默认分支，确保包括 `.github/workflows/daily.yml`。
2. 仓库 **Settings → Actions → General → Workflow permissions** 选择 **Read and write permissions**。组织限制下需管理员开放写入权限。
3. 在 **Settings → Pages → Build and deployment → Source** 选择 **GitHub Actions**。
4. 打开 **Actions → GitHub Hot Daily → Run workflow**。首次建议勾选 `dry_run`，采集并部署网页但不发真实通知。
5. 等待工作流完成，访问 `https://你的用户名.github.io/仓库名/`。手机浏览器菜单可选择“添加到主屏幕”，获得独立窗口入口；需要联网，不提供离线缓存。

每天北京时间 **08:30** 首跑，**09:10** 和 **10:17** 各有一次补跑。日榜归档和推送处理记录一并提交。当日至少一个已配置通道的接口受理推送，或没有配置推送通道时，后续补跑会跳过。所有已配置通道均失败时，仍保留网页归档，补跑会再次尝试。手动勾选 `force_push` 可重新发送当日整份通知。`dry_run` 仍会更新网页，且不会写入推送处理记录。

所有时段均依赖 GitHub Actions，可能排队延迟或漏触发。定时任务仅运行默认分支；公开仓库长期无活动时 GitHub 可能暂停计划任务，届时手动重新启用。GitHub Pages 未启用时仍保留数据与构建产物，部署步骤会给出配置提示。免费托管依赖 GitHub 当前配额与仓库可见性政策，企业内网也可直接静态托管 `docs/`。

## 可选微信通知

所有参数仅通过环境变量或 **Settings → Secrets and variables → Actions → New repository secret** 设置。`.env.example` 是参数清单，程序不自动加载 `.env`，不要提交真实密钥。工作流内置 `GITHUB_TOKEN` 用于仓库补全和提交，不需要自己申请；本地可选填个人 Token 来提高 API 额度。

**企业微信群机器人：** 在支持机器人的企业微信群中，打开群设置 → 群机器人 → 添加机器人，复制 Webhook，保存为 `WECOM_WEBHOOK_URL`。个人微信普通群无法直接使用该通道。Webhook 包含凭证，应按密钥保管。

**个人微信 WxPusher：** 在 WxPusher 官方平台创建应用，取得 `appToken`，设置为 `WXPUSHER_APP_TOKEN`；关注该应用取得 UID，填入 `WXPUSHER_UIDS`（注：WxPusher 目前需配合官方 App 查看正文）。多位接收人用英文逗号分隔。

**iPhone 锁屏推送（Bark）：** 在 iPhone App Store 安装免费的 **Bark**，打开复制首页专属链接（或设备 Key），保存为 `BARK_URL`。每天早上会在 iPhone 锁屏弹出原生通知，点击通知直接打开你的网页热榜。

**网页链接：** `SITE_URL` 可选。Actions 默认推导项目 Pages 地址；自定义域名或用户主页仓库应显式填写实际地址。

通知展示主榜 Top 5，每项给出仓库名、热度和一句项目简介。新增 Star 与累计 Star 分开标注。企业微信可点击项目名查看仓库，Bark 正文使用纯文本，点击通知打开榜单。各通道独立发送，失败不影响已保存的数据。未配置的通道自动跳过。

## 可选大模型升级

设置 `LLM_API_KEY` 后，程序调用兼容 OpenAI 的 `/chat/completions` 接口。`LLM_API_BASE` 默认为 `https://api.openai.com/v1`，本地模型可填兼容服务的基础地址（包含 `/v1`，不要填写完整 completions 路径）；`LLM_MODEL` 默认为 `gpt-4o-mini`，可指定实际可用模型。接口失败或 JSON 格式不符合要求时自动降级免费翻译及离线总结。

仓库未填写简介时，尝试从公开 README 提取首段说明。免费翻译会将取得的公开简介发送到 Google Translate / MyMemory，可用 `DISABLE_AUTO_TRANSLATE=true` 关闭。翻译失败时展示原文。配置大模型后会向指定服务发送公开仓库元信息及 README 前 1500 字符。代码不读取私有仓库或本地业务资料，密钥不写入网页数据。对企业内网环境，可关闭在线翻译并使用内部兼容模型。

## 命令与数据说明

```text
python scripts/run_daily.py [--date YYYY-MM-DD] [--output-dir docs/data]
                            [--dry-run] [--no-push] [--no-translate]
                            [--site-url URL] [--strict-push] [--cooldown-days 7]
```

`--dry-run` 仍联网采集并保存数据，只模拟通知；`--no-push` 跳过通知。采集保存成功默认退出 0；采集或保存失败退出 1；显式启用 `--strict-push` 且所有已配置通知均失败退出 2。

数据按北京时间归档：`docs/data/daily/YYYY-MM-DD.json`、`latest.json`、`index.json`。补跑历史日期不会覆盖最新日期的 `latest.json`；`--date` 仅更改归档日期，不会获取历史 Trending 快照。收藏和已读状态保存在当前浏览器 localStorage，不跨设备同步。

Trending 主榜按今日增星排序，同分保持原榜顺序。Trending 故障时使用近 14 天新建高星仓库兜底，此类数据仅代表累计热度，`stars_today=0` 表示未知，网页和推送会提示；精选不足时也可从该来源补充。无 Token 时最多对最终双榜去重的 10 个仓库补全元信息，有 Token 时可补全候选池；403/429 后停止后续 GitHub API 请求。领域标签为关键词判断，中文自动翻译与模型总结均需以仓库原文核实，不能替代业务选型评估。

主要目录：`src/githubhot/` 为采集流水线，`docs/` 为可直接部署的静态应用，`scripts/serve.py` 为本地预览，`tests/` 为完全离线的标准库测试，`.github/workflows/daily.yml` 为每日采集与 Pages 部署。

## 冷却去重与双榜错开

默认读取目标日期之前近 7 天的归档，已在任一推荐榜出现的仓库进入冷却期；当天及未来归档不参与，支持同日重跑。通过 `COOLDOWN_DAYS`（Actions Repository Variables）或 `--cooldown-days` 调整，`0` 关闭去重；环境变量为空、负数或非法值时使用 7 天。

主榜优先展示今日新面孔，按今日增星排序；不足 5 项时通过 GitHub Search 补鲜（此来源今日增星未知）。Search 不可用且新项目不足时，允许 Trending 熟面孔兜底，实际榜单可能少于 5 项。AI 与效率精选严格排除主榜和冷却期项目，双榜互不重复，宁缺毋滥。

持续霸榜项目以最多 5 条摘要单独展示，网页可折叠，通知仅列短名。连霸天数按冷却窗口内实际存在的有效归档日期回溯，在任一天缺席即中断；旧归档没有新增字段时仍可读取。企业微信正文不超过 4000 UTF-8 字节，Bark 纯文本不超过 1500 字节。
