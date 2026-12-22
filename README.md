# 倾听波澜 · Listening to Waves

按关键词跟踪抖音、知乎和微博的讨论，查看声量趋势、情感分布和风险预警。可以把新增预警发到工作群，也可以每天通过邮件接收摘要。

[本地启动](#本地启动) · [创建监控](#创建监控) · [定时推送](#定时推送) · [数据源和授权](#数据源和授权) · [部署与维护](#部署与维护)

![舆情概览展示近 7 天的提及总量、情感占比、未读预警、声量趋势和平台分布](docs/screenshots/overview.png)

*截图使用内置的「海岬耳机」虚构样本和演示账号。登录后点「查看示例」即可体验看板，无需平台凭证或模型。*

每个账号的任务、原文、分析结果和预警相互隔离。看板、报告表头和推送通知支持简体中文、英语和日语，平台内容和作者名保留原文。

## 本地启动

使用 Python 3.11+、SQLite 3.35+。前端由 FastAPI 提供，无需另装 Node。已下载仓库的用户可直接从创建虚拟环境开始。

```bash
git clone https://github.com/lucky-y8/listening-to-waves.git
cd listening-to-waves
python -m venv .venv
# Linux / WSL
source .venv/bin/activate
# Windows PowerShell 改用 .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m listening_ripples.main
```

打开 [本地看板](http://127.0.0.1:30011/) 并创建账号。首次使用可点「查看示例」，已有任务时在「数据源与设置」中打开。示例为单独的只读任务，使用虚构文本，不调用平台或模型，可在监控设置中删除。右上角的语言选择会保存在当前浏览器。

未配置数据库时，本地启动自动运行 SQLite 迁移。默认文件为项目根目录的 `waves.db`。如果从 Windows Python 访问 WSL 或其他 UNC 共享目录，默认改用 `%LOCALAPPDATA%\listening-to-waves.db`，避免共享盘上的文件锁故障。多个工作副本需要隔离时请显式设置 `DATABASE_URL`。WSL 中的 Linux Python 与 Windows Python 使用不同的环境和本地数据库。

本地未设置 `SECRET_KEY` 时，每次重启会生成新的会话密钥，已有账号保留，需要重新登录。若要保持登录，请复制 [.env.example](.env.example) 为根目录的 `.env`，填写固定的随机密钥并重启。勿把密钥写进代码、截图或导入文件。

## 创建监控

1. 在「数据源与设置」里[配置平台凭证](#数据源和授权)。也可以跳过平台授权，创建任务后[导入已有数据](#导入授权数据)。
2. 点「新建监控」，输入关键词，选择平台和预警阈值。保存后可点「立即采集」，或打开定时采集。
3. 在「预警中心」按平台、情感或语言筛选，点开一条预警核对原文，再标记为已读。要把新增预警发到群里，请单独[设置推送渠道](#定时推送)。

**采集和推送可以使用不同的时间表。** 下图左侧的任务每 15 分钟采集一次，右侧的飞书机器人每 30 分钟汇总一次新增预警。实际采集前需要配置所选平台，推送前需要保存接收目标。

| 新建监控 · 设置采集间隔与风险阈值 | 飞书 · 设置推送频率与内容 |
| --- | --- |
| ![新建海岬耳机监控，选择中风险阈值和 15 分钟采集间隔](docs/screenshots/new-monitor.png) | ![飞书每 30 分钟推送新增预警，通知语言为简体中文](docs/screenshots/push-schedule.png) |

<details>
<summary>查看深色模式下的预警中心</summary>

![预警中心按时间列出多平台风险记录，支持筛选未读、平台、情感和语言](docs/screenshots/alerts.png)

</details>

## 数据源与设置

登录后从左侧菜单打开「数据源与设置」。账号之间独立保存，配置从下一次采集或导入生效，无需重启。当前已在执行的任务使用启动时的配置。

- 在对应平台点「配置」。抖音需要设备 ID 和一组认证信息，知乎填写 Access Secret，微博填写官方 CLI 令牌。保存后点「管理」可替换或清除。已有值不会回传给浏览器。清除个人配置后恢复使用服务端默认配置。
- 在「内容分析」中选择跟随服务端、本地规则或 Ollama。选择 Ollama 后可以输入模型名或点击「读取已安装模型」。需要先启动服务端指定的 Ollama 实例。修改分析方式或定时采集开关后点击该区域的「保存」。
- 账号级的定时采集开关可统一暂停采集，保留每个任务原有的定时间隔和启用状态。定时推送按渠道独立启停。服务端关闭调度时，两者均停止运行。
- 服务器安装时请在根目录 `.env` 单独设置持久的 `WAVES_CONFIG_KEY`。用 `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` 在本机生成一次。凭证以 Fernet 密文存入 `account_settings`，密钥须独立备份并在所有进程间保持一致。丢失密钥需重新填写凭证。缺少此密钥时仍能使用服务端默认配置、模型和定时开关。
- 数据库、登录签名密钥、凭证加密密钥、微博程序路径和 Ollama 服务地址由服务端控制。修改服务端环境变量后重启生效。

## 定时推送

支持 **飞书、钉钉、企业微信、Telegram、邮件、ntfy、Bark 和 Slack**。每个账号可以为每种渠道配置一个接收目标，并独立设置频率、推送内容和语言。

![定时推送管理页，飞书每 30 分钟发送一次，邮件每天 09:00 发送，Telegram 已暂停](docs/screenshots/push-channels.png)

先按[数据源与设置](#数据源与设置)中的说明配置持久的 `WAVES_CONFIG_KEY`，再进入「数据源与设置 → 定时推送」。凭证加密保存在 `push_channel`，保存后只展示状态和计划。

1. 填写下表的接收信息并保存。默认关闭。再次点「管理 → 发送测试消息」可向已保存的目标发送固定测试文本，每个渠道每分钟可测试一次。测试不含监控数据，不清空待发内容。
2. 确认接收方有权查看后，打开「启用定时推送」。选择每 15–1440 分钟一次（默认 60 分钟），或每天固定时间（北京时间 UTC+8）。间隔模式从启用时开始计时。调度器每 30 秒检查一次，需保持服务运行且 `SCHEDULER_ENABLED=true`。
3. 默认推送「仅新增预警」，按各任务写入时的风险阈值判断，也可改为「全部新增内容」。通知语言控制标题和提示文字，摘要沿用任务原文或模型结果。启用后的定时采集、手动采集和 JSON 导入均计入，排除历史数据和示例。站内已读状态与推送互不影响。

| 渠道 | 接收信息 |
| --- | --- |
| [飞书](https://open.feishu.cn/document/client-docs/bot-v3/add-custom-bot) | 群自定义机器人完整 Webhook（`open.feishu.cn/open-apis/bot/v2/hook/…`）。启用签名校验时填写加签密钥。 |
| [钉钉](https://open.dingtalk.com/document/robots/custom-robot-access) | 完整 Webhook（`oapi.dingtalk.com/robot/send?access_token=…`），使用加签时另填密钥。 |
| [企业微信](https://developer.work.weixin.qq.com/document/path/91770) | 群机器人完整 Webhook（`qyapi.weixin.qq.com/cgi-bin/webhook/send?key=…`）。 |
| [Telegram](https://core.telegram.org/bots/api#sendmessage) | Bot Token 与 Chat ID，支持负数群 ID 和 `@channel`。确保机器人有发送权限。 |
| 邮件 | 收件人邮箱。服务端在 [.env.example](.env.example) 所列的 `WAVES_SMTP_*` 中设置主机、端口、发件人和认证信息。支持 `ssl`（默认 465）和 `starttls`（常用 587），用户名和密码需同时填写或同时留空。 |
| [ntfy](https://docs.ntfy.sh/publish/) | 主题名和可选 Access Token。默认使用 `https://ntfy.sh`，公开主题可被他人订阅，敏感内容请使用受保护的主题。 |
| [Bark](https://github.com/Finb/Bark-server/blob/master/docs/API_V2.md) | 填写 Device Key。默认使用 `https://api.day.app`。 |
| [Slack](https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks/) | Incoming Webhook 完整地址（`hooks.slack.com/services/…`）。 |

机器人配置关键词校验时，可按所选通知语言放行「倾听波澜」「Waves」或「波の声」。自建 ntfy、Bark 实例由管理员通过 `WAVES_NTFY_URL`、`WAVES_BARK_URL` 指定 HTTPS 服务根地址。修改环境变量后重启。

每个渠道每次最多发送一条摘要，包含新增总数和风险最高的 5 条样本（等级、关键词、平台、摘要节选），详细记录请在看板查看。没有新增时不发。刷新设置页可查看上次执行时间与结果。失败时保留该渠道的记录，在下次计划时间合并重试。若对方已接收但响应超时，重试可能重复送达。

暂停渠道、替换凭证、切换推送范围或移除渠道会清空该渠道的待发记录，删除监控会清除对应记录。仅修改时间或通知语言会保留待发记录。服务端关闭调度时，已启用的渠道仍记录新增内容，恢复后到期合并发送。已开始发送的消息无法撤回。

## 数据源和授权

在平台批准的用途、查询频率和留存范围内使用。在页面保存个人凭证后，进入「新建监控」，选择一个或多个平台，保存后点「立即采集」。数据源页仅检查配置状态，实际访问权限以执行结果为准。凭证未配置、额度耗尽和授权失败会分别显示，其他可用平台仍会执行。不会自动切换到网页抓取。

| 来源 | 官方入口 | 服务端配置和范围 |
| --- | --- | --- |
| 抖音 | [视频搜索](https://developer.open-douyin.com/docs/resource/zh-CN/dop/develop/openapi/douyin-search-capability/aweme-dy-video-search/) | 申请 `aweme.dy.video_search`，提供有效的 `DOUYIN_DEVICE_ID` 和 `DOUYIN_CLIENT_TOKEN`，或提供设备 ID 与 `DOUYIN_CLIENT_KEY`、`DOUYIN_CLIENT_SECRET`。使用视频标题、接口提供的文本和原始链接。 |
| 知乎 | [站内搜索](https://developer.zhihu.com/docs?key=zhihu_search) | 设置 `ZHIHU_ACCESS_SECRET`，后端以 Bearer 和秒级时间戳鉴权。按创建时间降序查询问题、回答、文章，保留平台返回的作者和溯源链接。 |
| 微博 | [开放平台快速入门](https://open.weibo.com/cli/quickstart) · [官方 CLI 命令](https://www.npmjs.com/package/@weibo-ai/weibo-cli) | 开通博文搜索服务。`WEIBO_CLI` 指向官方原生可执行文件绝对路径，Windows 使用 `weibo.exe`。使用运行服务的账号完成 CLI 登录，或配置 `WEIBO_CLI_TOKEN`。后端执行 `weibo search statuses/limited --q=关键词 --output json`。 |

抖音自管令牌优先。使用应用密钥时会请求并在当前进程缓存令牌，重复签发可能影响同一应用的其他进程。已有统一令牌管理时请使用自管令牌。微博的 CLI 登录、平台服务开通和搜索可见范围需要在目标账号上确认。

每次每个平台只取一页，最多处理 10 条。结果是搜索样本，无法代表全平台发文量。任务独立去重，键为任务 ID、平台与来源内容 ID。同一内容重复返回时保留首次记录，不重复计数、分析或告警。相同内容命中不同任务时分开记录。

## 监控与分析

- 每个任务对应一个关键词。不同语种的搜索词可分别建任务。变更查询词时创建新任务，避免混合历史数据。
- 新任务默认手动采集。开启定时后首次运行在下次调度扫描时触发，间隔可设为 15–1440 分钟。服务每 30 秒扫描一次，到期任务顺序执行。任务执行期间使用数据库租约阻止重复运行。进程离线期间不补采。
- 规则模式使用中英日词表和文字特征估计语言、情感、话题和风险，摘要为原文摘录。混合语言、否定、反讽及其他语种的结果可能不准确。
- 可选 [Ollama](https://docs.ollama.com/api/chat) 分析。启动本地服务，将 `WAVES_OLLAMA_MODEL` 设为本机已有的支持结构化输出的模型名，如 `qwen3.5:9b`。默认使用 `http://127.0.0.1:11434/api/chat`。设置其他地址前确认有权将内容发送到该服务。每条最多发送前 5000 个字符，任务的摘要语言与界面语言相互独立。
- 模型超时、结构不合要求或单批推理超出时间预算时，剩余内容回退到本地规则并标识。模型低估明确投诉或事故关键词时，保留模型摘要并上调风险，标记为待复核。分析结果只用于筛选，需查看原文后判断。
- 风险分为 0 常规、1 不满、2 投诉或故障、3 严重安全事件线索。默认 2 级及以上触发站内预警。阈值调整只影响后续新记录。打开的看板每 30 秒刷新，可在预警中心筛选未读并查看详情。需要外部通知时可开启[定时推送](#定时推送)。
- 图表按 UTC 采集日汇总，统计范围为最近 7、14、30 或 90 天。筛选会同时作用于统计和明细。CSV 导出所选范围内全部匹配记录，使用 UTF-8 BOM 和本地化表头，枚举值使用稳定代码。打印报告包含当前图表和当前页明细。任务删除会删除关联记录与预警。

### 导入授权数据

新建任务后，选择「导入 JSON」，可下载模板。每批 1–30 条，`source` 必须属于已选平台，`external_id` 是稳定的字符串。可选 `published_at` 使用秒级 Unix 时间戳。知乎的来源 ID 格式为 `ContentType:ContentID`。导入会使用当前分析设置，详情页与导出文件均标记数据来源。

```json
[
  {"source":"douyin","external_id":"demo-video-1","text":"这款耳机的音质很棒。"},
  {"source":"zhihu","external_id":"Answer:demo-2","text":"I requested a refund for a broken product."},
  {"source":"weibo","external_id":"demo-post-3","text":"イヤホンのデザインが好きです。"}
]
```

## 部署与维护

生产环境设置 `ENVIRONMENT=production`、至少 32 字符的 `SECRET_KEY` 以及数据库连接。`DATABASE_URL` 优先，其次为 `POSTGRES_SERVER`、`POSTGRES_PORT`、`POSTGRES_USER`、`POSTGRES_PASSWORD`、`POSTGRES_DB`。PostgreSQL 使用 `postgresql+psycopg`，在部署前备份并应用已有 Alembic 迁移。

```bash
python -m alembic -c listening_ripples/alembic.ini upgrade head
python -m alembic -c listening_ripples/alembic.ini check
python -m listening_ripples.main
```

服务默认监听本机。生产环境应在可信反向代理后使用 HTTPS，限制请求体大小、请求频率与账号来源。使用服务端默认凭证的账号共享对应平台额度。非本地环境默认禁用公开注册，可在受控环境下临时设置 `ALLOW_REGISTRATION=true` 创建初始账号。登录后通过 `GET /api/v1/users/me` 获取用户 ID，在 `ADMIN_USER_IDS` 中用 JSON 数组配置管理员。管理员可查看和启停用户，监控任务依然只对创建者可见。

建议使用一个进程执行调度。额外的 Web 实例设置 `SCHEDULER_ENABLED=false` 并共享数据库、密钥。配置 `SENTRY_DSN` 时另行安装 `sentry-sdk`。迁移目录已经初始化，无需重新生成 Alembic 配置。

[交互式 API 文档](http://127.0.0.1:30011/docs) · [OpenAPI](http://127.0.0.1:30011/api/v1/openapi.json) · [健康检查](http://127.0.0.1:30011/health)

从根目录运行离线测试。测试使用临时数据库，模拟平台、模型、推送接口和 SMTP 服务，不向真实接收方发送消息。

```bash
python -B -m unittest discover -s tests -v
```

## 许可证

MIT
