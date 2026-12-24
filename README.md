# Listening to Waves

English · [简体中文](README.zh-CN.md)

Track mentions of a brand, product, or topic on Douyin, Zhihu, Weibo, and Xiaohongshu. See which posts are gaining attention, read the comments behind a spike, and send new alerts to the people who can respond.

[Sign in](#sign-in) · [Create a monitor](#create-a-monitor) · [Explore the dashboard](#explore-the-dashboard) · [Comments](#comments-and-collection) · [Analysis](#sentiment-risk-and-ai) · [Notifications](#notifications-and-daily-reports) · [Teams](#team-workspace) · [Sources](#sources-and-permissions) · [Import](#import-authorized-data) · [Deployment](#production-deployment)

![The Overview dashboard shows mention volume, sentiment, unread alerts and a breakdown by platform.](docs/screenshots/en-overview.png)

Screenshots use fictional data. New accounts start with no monitors, credentials, or scheduled deliveries.

## Sign in

Enter your email and password and select **Sign in**. If you enabled two-factor authentication, enter the code from your authenticator. Existing accounts can accept a project invitation from **Team workspace**.

![Waves sign-in screen with the language selector, email and password fields, and an invitation link.](docs/screenshots/en-login.png)

The interface opens in English. Use the language selector in the upper right to switch to Simplified Chinese or Japanese. Your browser remembers the selection. The team workspace supports English and Simplified Chinese. Original posts, names, and comments keep their source language.

### Verify your email

1. Select **Create account** if public registration is open. For **Join by invitation**, enter the invited email address and the invitation code first.
2. Select **Send code** and check your inbox or spam folder. Enter the six-digit email code and a password, then select **Create account**. The invitation code and the email code are separate.
3. Each email code is valid for 10 minutes and one successful signup. You can request a replacement after 60 seconds. A new request replaces the previous code. Five incorrect attempts invalidate it.

<details>
<summary>View email verification</summary>

![Create account with an email field, a six-digit verification code, a Send code button and a password field.](docs/screenshots/en-register.png)

</details>

API clients request a code with `POST /api/v1/users/registration-code` using `email`, optional `locale` (`en`, `zh` or `ja`) and, for invitations, `invitation_code`. Send the six digits as a string in `email_code` to `POST /api/v1/users/register` or `POST /api/v2/invitations/signup`. The invitation signup also takes the original invitation in `code`. Respect the `Retry-After` header on rate limits.

## Create a monitor

1. Open **Settings** and configure one or more [authorized sources](#sources-and-permissions). You can also [import JSON](#import-authorized-data) without connecting a platform.
2. Select **New monitor**, enter a keyword, choose platforms, and set an alert threshold. Pick a summary language independently of the interface language.
3. Save the monitor and select **Collect now** on **Overview**. For recurring collection, enable scheduling both in **Settings** and on the monitor. Intervals range from 15 to 1,440 minutes.
4. Open **Alerts** to filter by risk, source, sentiment, language, or read status. Open a result to check the original post before marking it as read. Configure [notifications](#notifications-and-daily-reports) separately.

**Collect from selected sources.** In **Alerts**, choose **Collect now** beside **Scheduled notifications**. The dialog lists the platforms on this monitor. A platform filter preselects that source. Otherwise, all sources start selected. Choose one or more, then confirm. The list keeps its filters, and each source reports its own result. New alerts follow existing delivery rules. The monitor and its next scheduled run stay unchanged.

![Selecting Zhihu and Weibo for a single collection in Alerts.](docs/screenshots/en-alert-sources.png)

API clients can send `{"sources":["zhihu","weibo"]}` to `POST /api/v1/monitors/{mid}/run`. Use distinct sources from the monitor. Empty lists and unknown or unassigned sources return HTTP 422. Omitting the body or sending `{}` keeps the original full run behavior.

<details>
<summary>View the monitor form</summary>

![New monitor with exact keyword matching, source selection and summary language.](docs/screenshots/en-create.png)

</details>

**Exact keyword match** is on by default for new monitors. Online collection checks that the full phrase appears in the title or text before analysis. Matching ignores case, normalizes full-width characters, and tolerates spacing between Chinese and Latin text. With exact matching enabled, `AI` matches `AI headset` and excludes `paid` and `Air`. For broader context in manually imported records, turn exact matching off.

The current matching policy also filters earlier results. Changing it cannot recover content a platform never returned. Create another monitor to track a different keyword. Team monitors also support alternative, required, and excluded terms.

### Check a monitor

Open **Overview** or **Alerts** and select **Pipeline check** below the keyword. Refreshing the panel reads stored data without contacting a platform, calling a model, or sending a notification.

- The totals cover all retained posts matching the current keyword policy, regardless of date and dashboard filters. Comments count only unexpired comment records.
- The latest run separates new posts, filtered results and repeats. An import is labeled separately. Check the source status and collection mode if scheduled collection has stopped.
- **Analysis** shows how many posts used a model, local rules or a fallback. **Notifications** flags disabled channels and risk levels below the monitor threshold. Queue counts belong to this monitor. The latest channel result covers the whole account and cannot confirm delivery for a specific post.
- Use the section links to change collection or notification settings, or link a team project.

<details>
<summary>View the pipeline check</summary>

![Pipeline check showing ten imported matches, thirteen comments, two unread alerts and a disabled email channel.](docs/screenshots/en-check.png)

</details>

## Explore the dashboard

Choose a 7, 14, 30, or 90-day window. Charts and results use the same filters and UTC collection dates. The dashboard checks for updates every 30 seconds while visible and pauses refresh while a detail dialog is open. Collection follows its own schedule.

| View | How to use it |
| --- | --- |
| Regional distribution | Choose the publishing region supplied by the platform or regions mentioned in the text. Select a region on the map or in the ranking to filter the dashboard and CSV. |
| Hourly activity | Switch between all posts, negative posts, and alerts. Select a cell to inspect that hour. Replay active hours or drag the timeline. A large import can create a peak long after the posts were published. |
| Most popular | Rank posts by the sum of available likes, comments, shares, and saves. Open a post for a breakdown and the latest observation time. |
| Growth | Compare the last two snapshots using counters available in both. The interval can vary, and decreases produce negative values. |
| Negative comments and Risk | Sort by the number of negative comments collected or by combined risk. Post sentiment remains separate. |

![Posts ranked by total engagement, with per-platform counters and risk labels.](docs/screenshots/en-rank.png)

Each interaction adds one point. Missing counts appear as a dash. A post with no counters is unranked, while a reported zero still qualifies. Ties share a place, so the next position after two first-place posts is third. Rankings cover the entire filtered result before pagination. **Export CSV** includes all matching rows with UTF-8 BOM and translated headings. Printed reports include the charts and current page.

<details>
<summary>View regional and hourly activity</summary>

![Map and ranking of publishing regions with counts for posts, negative posts and alerts.](docs/screenshots/en-regions.png)

Publishing regions are province-level metadata. Missing values remain unknown. Text matching counts a post once per region and may match several regions, so regional totals can exceed the number of posts. The map uses outlines by Maitian MaiLin from [China administrative offical.svg](https://commons.wikimedia.org/wiki/File:China_administrative_offical.svg), released under [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/).

![Hourly activity by UTC date with controls for metric selection and playback.](docs/screenshots/en-hours.png)

</details>

Use **Theme settings** to change the palette, button and filter appearance, and corner radius. Personal and team views share these preferences across light and dark modes.

## Comments and collection

Open **Overview** or **Alerts**, select a monitor, and choose **Collection** below its keyword. Pick a source, select a provider, and enter the approved credentials, retention period, and monthly request limit. Save the form to apply the change on the next collection. The title and close button stay visible while you scroll.

![Collection dialog showing source selection, automatic alert briefs and the Douyin comment provider.](docs/screenshots/en-collection.png)

Open a post and scroll to **Discussion** for collected comments, replies, timestamps, likes, and sentiment. Switch between the most popular, newest, negative, and highest-risk comments. The history shows up to 30 snapshots. A platform may publish a comment count without granting access to comment text. If you received 10 of 168 comments and six were negative, the reported 60% applies only to those 10 comments.

### Zhihu comments

The default [Zhihu search API](https://developer.zhihu.com/docs?key=zhihu_search) can include selected comments in `CommentInfoList`. Waves reads the text during the same search. When an existing post appears again, new comments are merged without duplicating the post. Search provides no separate backfill for posts missing from its results.

Open a post and look under **Discussion**. The first count is the retained sample. The second comes from `CommentCount`. A dash means the platform total is unknown. Search highlights supply text only, so identical text on a post counts once. Comments without timestamps can raise risk but cannot trigger an hourly spike. Personal search samples are kept for 90 days. Team collection requires separate comment permission and available quota.

<details>
<summary>View a Zhihu comment sample</summary>

![Discussion showing three selected comments out of 168, sample sentiment and the risk increase.](docs/screenshots/en-zhihu-comments.png)

</details>

To attach an authorized export to an existing post, open **Discussion → Add comments** and download the template. Upload an array of 1–100 comments with stable `external_id` and `text`. Replies can include `parent_id`. Optional fields include `author`, `likes`, and `published_at` in Unix seconds. The same array works at `POST /api/v1/monitors/{mid}/posts/{pid}/discussion`. Reusing the same comment ID updates likes without duplicating the comment. Risk increases can trigger enabled notifications. Avoid importing a second copy of a highlight under a different ID.

### Other collection options

- **Douyin keyword comments** requires approved keywords, a user access token, and an application client token. Each run handles up to five videos, up to 20 top-level comments per video, and up to 20 replies for each of the first two eligible threads. See the [keyword program](https://open.douyin.com/platform/resource/docs/ability/search-management/video/), [video search](https://open.douyin.com/platform/resource/docs/openapi/search-management/keywords-video-list/keywords-video), [comments](https://open.douyin.com/platform/resource/docs/openapi/search-management/keywords-video-comment-management/comment-list), and [replies](https://open.douyin.com/platform/resource/docs/openapi/search-management/keywords-video-comment-management/comment-reply-list).
- **Authorized partner feed** uses an administrator-approved HTTPS endpoint in `WAVES_FEED_URL` and an individual bearer token. The service receives `source`, `keyword`, and `limit=10` as GET parameters. Return `{"items": [...], "has_more": true}` using the [import format](#import-authorized-data). Only one page is fetched. A response exceeding the limit is rejected.
- **Event briefs** can be generated from a post or enabled for new alerts and risk increases in **Collection**. The model receives a post summary and aggregate statistics. Comment text and nicknames stay out of the request. Disabling automatic briefs clears the monitor’s saved briefs.

Requests count against the monitor and source in the current UTC month. Access denial, platform limits, or repeated failures can pause a connection. Check authorization before saving again. Comments expire at the earlier of the retention deadline and authorization expiry. Personal JSON imports keep comments for 90 days by default. Revoking a connection removes its credentials and associated comments, keeping the original posts and latest interaction counts.

## Sentiment, risk, and AI

Hover over the information icon beside **Sentiment** or **Risk level**, focus it with Tab, or tap it on mobile. Sentiment describes the original post. The overall risk is the highest signal from the post, collected comments, and a sudden rise in negative comments.

| Level | Typical signal |
| --- | --- |
| 0 · Normal | No specific risk identified |
| 1 · Low | Dissatisfaction |
| 2 · Medium | Complaint, product fault, or a surge in negative comments |
| 3 · High | Potential serious safety incident |

New monitors default to level 2 and above. Threshold changes apply to future posts and comment escalations. A surge requires at least five negative comments published in the last hour and at least twice the previous hour’s count. Undated comments do not trigger this signal. Topics and keywords use the latest 500 collected comments.

New accounts start with rule-based analysis in Chinese, English, and Japanese. Sarcasm, negation, and mixed languages can produce errors. Check the original evidence before taking action.

### Configure models

Under **Settings**, each user can choose an analysis model and an embedding service separately. New accounts do not inherit platform or model credentials. Accounts upgraded from earlier releases can retain their existing server permissions.

![Settings for platform credentials, analysis, embedding and collection schedules.](docs/screenshots/en-settings.png)

| Option | Configuration and data sent |
| --- | --- |
| Rule-based analysis | Uses language patterns and topic dictionaries. Summaries are excerpts. |
| [Ollama](https://docs.ollama.com/api/chat) | Select a model that supports structured output on the configured server. |
| OpenAI-compatible LLM | Choose an approved HTTPS base URL and supply your model ID and API key. The provider must accept bearer authentication, `POST /chat/completions` and JSON responses. Administrators configure `WAVES_LLM_BASE_URLS`. |
| Embedding model | Choose a URL from `WAVES_EMBEDDING_BASE_URLS`, supply the model ID, dimensions and key, then test and save. The app appends `/embeddings`. A connection test sends a fixed sample and may incur charges. |
| Server-managed models | Authorized accounts can use [DeepSeek](https://api-docs.deepseek.com/) or [DashScope embeddings](https://help.aliyun.com/en/model-studio/embedding-interfaces-compatible-with-openai). See [.env.example](.env.example) for configuration names. |

Text models receive up to 5,000 characters per post. Analysis falls back to rules on timeout, invalid output, or budget exhaustion. When a model understates an explicit safety or complaint signal, the system raises the risk and flags the result for review.

**Event grouping** is off by default. When enabled, up to 2,000 characters of each new post go to the embedding service, even when sentiment analysis uses rules. The system compares up to 200 recent vectors from the last seven days in the same monitor with matching provider, model, and dimensions. Cosine similarity of 0.86 groups posts, and 0.97 marks near duplicates. Grouped views show the highest-risk post per event, breaking ties by collection time.

## Notifications and daily reports

Open **Settings → Scheduled notifications**. Configure a destination, save it, and use **Send test message** to verify receipt before enabling a schedule. Test messages contain no monitoring data. Each account supports one destination per channel.

![Scheduled notifications with all eight supported destinations.](docs/screenshots/en-notifications.png)

| Channel | What to provide |
| --- | --- |
| [Feishu](https://open.feishu.cn/document/client-docs/bot-v3/add-custom-bot) | Bot webhook and signing secret if enabled |
| [DingTalk](https://open.dingtalk.com/document/robots/custom-robot-access) | Robot webhook and optional signing secret |
| [WeCom](https://developer.work.weixin.qq.com/document/path/91770) | Group bot webhook |
| [Telegram](https://core.telegram.org/bots/api#sendmessage) | Bot token and chat ID or channel name |
| Email | Recipient address. Administrators configure `WAVES_SMTP_*` with SSL or STARTTLS. |
| [ntfy](https://docs.ntfy.sh/publish/) | Topic and optional access token. Use a protected topic for sensitive content. |
| [Bark](https://github.com/Finb/Bark-server/blob/master/docs/API_V2.md) | Device key |
| [Slack](https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks/) | Incoming webhook URL |

- **Send now** in **Alerts** sends eligible, unsent alerts for the current monitor and filters. It leaves the next scheduled delivery unchanged.
- **Scheduled notifications** cover the account’s monitors. Choose **On new content**, an interval of 15–1,440 minutes, or a fixed time. Filter alerts by risk or include all new posts. The scheduler checks deliveries every five seconds.
- **AI daily report** supports daily, Monday–Friday, and custom weekday schedules in UTC+8. A separate report time can run alongside instant or interval notifications. Reports summarize up to 20 representative posts. Model failure produces a standard digest. Empty runs are skipped.

Manual and scheduled alerts share delivery history. The system identifies duplicates by channel, notification type, source, and original post ID. A new comment that raises the risk to or above the configured threshold can reopen an alert. Each escalation level is sent once. Reports track their own progress.

Pausing a channel, replacing credentials, changing its scope, or removing it clears queued deliveries for that channel. Schedule and language changes preserve the queue. If a timeout leaves delivery uncertain, automatic retries are suppressed to avoid duplicates. Check the destination before retrying.

## Team workspace

Create a project, invite reviewers and responders, and record source permissions. A second authorized member must review permissions before use.

![Team workspace with the project selector, alert queue metrics, and seven-day trend.](docs/screenshots/en-team.png)

1. In a personal monitor, choose **Link project** and select the team responsible. Only new eligible posts sync. Personal credentials and schedules stay with the owner.
2. Submit earlier alerts individually for team review. Reading a personal alert and claiming a team case are separate actions.
3. Responders claim cases, record progress, and submit them for review. Leads can return or close them. Projects have separate instant, backup, and digest destinations. Internal daily reports start the day after creation at 09:00 in the project time zone.
4. Review source coverage, quota warnings, collection failures, and estimated costs under **Plan & usage**. Estimates reflect unit prices at the time of use. They do not initiate payments.

Team comments need separate import permission. Revoking it deletes the project’s comments for that source. Historical imports create no cases or outbound notifications. Unlinking stops future syncs. Existing project data follows its retention policy.

Further project documentation is available in Chinese, including [requirements and rollout](docs/commercial/商用需求与实施方案.md), the [Word edition](docs/commercial/商用需求与实施方案.docx), and [verification notes](docs/commercial/开发与验收.md).

## Sources and permissions

Use only content you are authorized to collect, analyze, retain, and share. A configured credential does not guarantee search access. Check each run for authorization errors, quota limits, or partial results.

| Source | Requirements |
| --- | --- |
| [Douyin](https://developer.open-douyin.com/docs/resource/zh-CN/dop/develop/openapi/douyin-search-capability/aweme-dy-video-search/) | Video search requires `aweme.dy.video_search`, a device ID, and a client token or application key and secret. Keyword comments use separate permissions. |
| [Zhihu](https://developer.zhihu.com/docs?key=zhihu_search) | Supply an access secret for signed searches of questions, answers, and articles. |
| [Weibo](https://open.weibo.com/cli/quickstart) | Enable post search, configure the [official client](https://www.npmjs.com/package/@weibo-ai/weibo-cli) on the server, and enter your personal token in Settings. |
| [Xiaohongshu](https://openaccount.xiaohongshu.com/docs/scope) | Provide an authorized HTTPS search endpoint through `XIAOHONGSHU_SEARCH_URL` and an access token, or import approved records. |

In **Settings → Douyin**, choose **Test saved credentials** after saving personal credentials. This makes one video search for “春天” (spring), which may use quota. It saves no posts and sends no alerts. [Error 28001018](https://developer.open-douyin.com/docs/resource/zh-CN/dop/develop/openapi/status-code) means the application needs video search access. The [search integration guide](https://developer.open-douyin.com/docs/resource/zh-CN/dop/ability/search-management/item-search) describes an experimental capability with restricted enrollment and limits on storing or caching results. Confirm that Douyin permits your monitoring, retention, analysis and notification workflows before enabling collection. A successful search test only confirms API access.

The Xiaohongshu adapter expects a GET request with `keyword`, `limit=10`, and a bearer token. Return an array under `items` or `data.items`. Each note needs a stable `id` or `note_id`, plus `title`, `desc`, or `text`. Optional fields include `author`, `url`, and `published_at` in Unix seconds or milliseconds.

Personal search adapters typically fetch one page of up to ten posts per source. Results represent a sample. Repeated source IDs within a monitor refresh interaction counts and add new comments without duplicating posts. Counter updates alone do not trigger another analysis or notification.

## Import authorized data

Choose **Import JSON** on a monitor or send a JSON array to `POST /api/v1/monitors/{mid}/import` using `Authorization: Bearer <token>`. Replace `{mid}` with the monitor ID. Each batch accepts 1–30 posts from the monitor’s selected sources. Keep external IDs stable across imports. Use Unix seconds for `published_at`.

```json
[
  {
    "source": "douyin",
    "external_id": "video-1042",
    "text": "My Harbor Audio earbuds fit well on long train rides.",
    "region": "Guangdong",
    "likes": 38,
    "comments": 8,
    "shares": 4,
    "favorites": 6,
    "comment_items": [
      {"external_id": "c1", "text": "The sound is clear.", "likes": 7},
      {"external_id": "c2", "parent_id": "c1", "text": "My left earbud stopped charging."}
    ]
  }
]
```

Use `comments` for the platform total and `comment_items` for the records you have permission to import. A post can include up to 100 comments and a batch up to 500. Each comment requires an ID and text. Add `parent_id` for replies. Omit unknown counters or set them to `null`. Review personal information before importing.

## Production deployment

The application uses FastAPI and serves the dashboard directly. See [requirements.txt](requirements.txt) for dependencies and [.env.example](.env.example) for configuration names.

- Set `ENVIRONMENT=production`, a random `SECRET_KEY` of at least 32 characters, and a PostgreSQL connection. `DATABASE_URL` takes precedence over the individual `POSTGRES_*` settings. Use the `postgresql+psycopg` driver. Back up the database and apply the Alembic migrations before upgrading.
- Apply migration `da67b49b198e` and configure `WAVES_SMTP_HOST`, `WAVES_SMTP_FROM`, port, TLS mode and any required credentials before accepting registrations. Both public and invited signups use the server mailer independently of personal notification settings. Share the same `SECRET_KEY` across workers. The service allows five code requests per address and 30 per client IP per hour.
- Keep a persistent `WAVES_CONFIG_KEY` for encrypted credentials. Share it across service instances and back it up separately from the database. Losing the key requires users to enter credentials again.
- Serve the application over HTTPS behind a trusted reverse proxy. Configure `PUBLIC_APP_URL` for team notification links. Limit request size and rate. Public registration is disabled by default in production. Use controlled invitations or temporarily enable `ALLOW_REGISTRATION` for initial enrollment.
- Use `GET /api/v1/users/me` to look up account IDs for `ADMIN_USER_IDS`. Team administrators and leads need an authenticator in production.
- Run the scheduler in one process. Set `SCHEDULER_ENABLED=false` on additional web instances sharing the same database and keys. Use `/health` for service checks, `/docs` for the interactive API, and `/api/v1/openapi.json` for the schema.

## License

MIT
