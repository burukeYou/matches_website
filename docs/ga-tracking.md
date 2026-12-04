# GA 埋点

首页和比赛详情把命中交给 Google 跟踪代码管理器（GTM）。容器里装的是一条 GA4 Google 代码，外加整套增强型衡量。业务代码里手写的事件只有首页搜索。

| 项 | 值 |
| --- | --- |
| 容器 | `GTM-P4MWQ3KV` |
| GA4 衡量 ID | `G-S20J73CQP2` |
| 接入页面 | `index.html`、`match.html` |
| 容器核对日期 | 2026-12-04，读的是已发布的 `gtm.js` |

容器配置在 GTM 后台，不在这个仓库里。后台一发布，下面「增强型衡量」和「容器开关」就会变，代码不用改。改完容器后请把本文对应小节一起改掉。

线上 `https://fifa-2026-streaming-guide.vercel.app/` 目前还是旧页面：直接加载 `gtag/js?id=G-D91ZP8YGHW`，源码里没有 GTM，也没有搜索事件。看报表时先确认衡量 ID。本文描述的是仓库里这两份 HTML。

## 数据怎么出去

```
index.html / match.html
    gtag(...)  →  window.dataLayer
    加载 gtm.js?id=GTM-P4MWQ3KV
                        │
                        ├─ Google 代码（__gct、__dest_ga）
                        └─ 增强型衡量（页面浏览、滚动、出站点击等）
                                    │
                                    ▼
                         GA4 资源 G-S20J73CQP2
```

页面自己定义了 `gtag`，它只是把参数推进 `dataLayer`，不负责发送：

```javascript
window.dataLayer = window.dataLayer || [];
function gtag(){dataLayer.push(arguments);}
gtag('js', new Date());
```

`gtag('js', new Date())` 只是记下代码启动时间，GA 报表里没有名叫 `js` 的事件。

两页加载时机不同：

| 页面 | 何时加载 GTM |
| --- | --- |
| `index.html` | `<head>` 里立刻异步加载 |
| `match.html` | 先入队 `gtag('js', …)`，350 毫秒后再插入 `gtm.js` |

详情页如果在这 350 毫秒内关掉，这条浏览可能发不出去。

`gtag('config', ...)` 不在页面上。衡量 ID、要不要自动发 `page_view`，都由容器里的 Google 代码决定。容器打开了 `vtp_ignoreDupeGtagConfigCalls`，重复的 config 不会再多记一次浏览。

## 容器里装了什么

触发器只有两个：`gtm.js` 时跑 Google 代码（`__gct`），`gtm.init` 时跑下面整条 GA4 管道。

| 容器函数 | 作用 |
| --- | --- |
| `__gct` / `__dest_ga` | 把命中发到 `G-S20J73CQP2` |
| `__ccd_em_page_view` | 页面浏览，并监听浏览器历史变化 |
| `__ccd_em_scroll` | 滚动到 90% |
| `__ccd_em_outbound_click` | 点出站链接 |
| `__ccd_em_download` | 点文件下载链接 |
| `__ccd_em_form` | 表单开始填写、提交 |
| `__ccd_em_site_search` | URL 查询参数里的站内搜索 |
| `__ccd_em_video` | 视频播放进度 |
| `__ccd_conversion_marking` | 把事件名 `purchase` 标成转化 |
| `__ccd_auto_redact` | 上报前涂掉参数里的邮箱 |
| `__ccd_ga_regscope` | 设备与地理位置照常收集；Google 信号在所有地区关闭 |
| `__ogt_1p_data_v2` | 自动在页面上找邮箱、电话、地址（手动采集是关的） |
| `__set_product_settings` | 境外域名常量是 `google.cn`，`isChinaVipRegion` 为 0 |

会话超时没有单独设置（`vtp_sessionDuration` 为 0），沿用 GA4 默认：30 分钟没有新的互动就结束会话。

大陆用户的收集域名会走 `google.cn` 这一套设置。其他地区走 Google 代码的默认收集端。

Google 信号关闭之后，这个资源不会用登录 Google 账号做跨设备识别。设备信息、地理位置仍然收集。

用户提供的数据（邮箱、电话、地址）的自动检测是开的。当前两个页面没有这些输入框，正常使用不会采到。以后如果页面上出现邮箱或电话，这条管道会尝试采集。事件参数里的邮箱另有一层涂抹（`__ccd_auto_redact`）。

`purchase` 被标成转化，但页面从不发送 `purchase`。这是创建 Google 代码时带上的默认规则。

## 每条事件都会带上的字段

下面每个事件的 JSON 都省略了这部分重复字段。在 GA4 DebugView 里它们和事件自己的参数在一起。

这些值由 Google 代码自动加上，业务代码没有赋值。

| 字段 | 含义 | 示例 |
| --- | --- | --- |
| `page_location` | 当前页完整 URL，含查询参数 | `https://fifa-2026-streaming-guide.vercel.app/` |
| `page_referrer` | 来源页 URL，直接打开时为空 | `https://www.google.com/` |
| `page_title` | 发送那一刻的 `document.title` | `足球比赛` |
| `language` | 浏览器语言 | `zh-cn` |
| `screen_resolution` | 屏幕分辨率 | `1920x1080` |
| `ga_session_id` | 本次会话 ID | `1733270400` |
| `ga_session_number` | 这个浏览器第几次会话 | `3` |
| `engagement_time_msec` | 距上一条互动事件的互动毫秒数。会话里的第一条事件通常没有 | `12000` |

用户身份在 Cookie 里，不在事件参数里：客户端 ID（`cid`）存在 `_ga`。

标题有竞态。首页的 `<title>` 一开始是 `Football Matches`，`applyStrings()` 跑完才改成当前语言，例如 `足球比赛`。详情页一开始是 `Match`，比分数据回来之后 `paint()` 才改成 `主队 vs 客队`。GTM 若在改标题之前就发出 `page_view`，报表里的 `page_title` 会是占位标题。

## 1. search — 首页搜索

唯一一条业务代码发出的事件。只在 `index.html`。详情页没有搜索框。

GA4 推荐事件名就是 `search`。报表里按事件名 `search`、参数 `search_term` 看。

### 时机

用户在 `#search` 里打字，停 2 秒，且这 2 秒内内容没变，才发。

`scheduleSearchTrack()`（`index.html`）的规则：

- 监听 `input`。输入法组合期间（`compositionstart` 到 `compositionend`）不发，组合结束后重新计 2 秒。
- 先 `trim()`，再截断到 100 个字符。空字符串不发，并清掉还在等的计时器。
- 2 秒到点时如果还在组词，或者输入框内容和当初记下的不一样，这一次不发。
- `gtag` 不是函数时不发。

不在按回车时发，也不看搜出了多少场、有没有点进某场。同一次停留里，内容每稳定一次就发一条。删掉再打出同一个词，会再发一条。

### 代码推进 dataLayer 的样子

```javascript
gtag("event", "search", { search_term: "brazil" });
```

`dataLayer` 里对应的一项是参数列表，不是普通对象：

```json
["event", "search", { "search_term": "brazil" }]
```

### 上报字段

| 字段 | 来源 | 类型 | 示例 | 说明 |
| --- | --- | --- | --- | --- |
| `event_name` | 固定 | string | `search` | |
| `search_term` | 输入框 | string | `brazil` | 去掉首尾空白，最长 100 字符 |

不带语言、国家、筛选（即将开始 / 全部）、结果条数、比赛 ID。

### DebugView 里的一条

```json
{
  "event_name": "search",
  "search_term": "brazil",
  "page_location": "https://fifa-2026-streaming-guide.vercel.app/",
  "page_referrer": "",
  "page_title": "足球比赛",
  "language": "zh-cn",
  "screen_resolution": "1920x1080",
  "ga_session_id": "1733270400",
  "ga_session_number": "3"
}
```

搜「曼联」时 `search_term` 就是 `曼联`。输入法选词过程中的中间拼音不会单独成一条，除非用户在中间拼音上停满 2 秒且当时不在组词状态。

## 2. page_view — 页面浏览

容器 `__ccd_em_page_view` 打开，并且 `vtp_historyEvents` 为 true。每次文档加载发一条。`pushState`、`replaceState`、`popstate` 再各发一条。

当前导航大多是整页跳转，不是 `history.pushState`：

- 首页点比赛卡片：`openMatch()` 执行 `location.href = match.html?id=...&lang=...`，详情页加载时发一条 `page_view`。
- 详情页点返回，且来源是本站：`history.back()`。后退会触发历史变化，首页再记一条 `page_view`。
- 详情页不是从本站进来的：`location.href` 回到首页，首页重新加载，再记一条。

比赛 ID 和语言没有单独的事件参数。它们在 `page_location` 的查询串里：`id`、`lang`。首页深链用的是 `?match=` 和 `?lang=`。GA4 不会自动把这些查询参数拆成维度。

### 上报字段

事件自己没有额外业务参数。能用的就是公共字段，尤其是 `page_location` 和 `page_title`。

### 首页

```json
{
  "event_name": "page_view",
  "page_location": "https://fifa-2026-streaming-guide.vercel.app/?lang=zh-Hans",
  "page_referrer": "https://www.google.com/",
  "page_title": "足球比赛",
  "language": "zh-cn",
  "screen_resolution": "1920x1080",
  "ga_session_id": "1733270400",
  "ga_session_number": "3"
}
```

### 比赛详情

```json
{
  "event_name": "page_view",
  "page_location": "https://fifa-2026-streaming-guide.vercel.app/match.html?id=umc.cse.xxxxxxxxxxxxxxxx&lang=zh-Hans",
  "page_referrer": "https://fifa-2026-streaming-guide.vercel.app/",
  "page_title": "Mexico vs South Africa",
  "language": "zh-cn",
  "screen_resolution": "1920x1080",
  "ga_session_id": "1733270400",
  "ga_session_number": "3"
}
```

`page_title` 在数据回来之后才是「主队 vs 客队」。发得早的那条可能仍是 `Match`。

## 3. Google 代码自带的会话事件

这三条不在业务代码里，GA4 的 Google 代码一定会发。报表的事件列表里看得到。

### first_visit

这个浏览器第一次拿到客户端 ID 时发一次。清掉 Cookie 之后会再发。

| 字段 | 示例 |
| --- | --- |
| `event_name` | `first_visit` |

```json
{
  "event_name": "first_visit",
  "page_location": "https://fifa-2026-streaming-guide.vercel.app/",
  "page_referrer": "https://www.google.com/",
  "page_title": "足球比赛",
  "language": "zh-cn",
  "screen_resolution": "1920x1080",
  "ga_session_id": "1733270400",
  "ga_session_number": "1"
}
```

### session_start

每次新会话的第一条事件旁边会有一条。默认 30 分钟无互动后，下一次互动开新会话，再发一条。

| 字段 | 示例 |
| --- | --- |
| `event_name` | `session_start` |

```json
{
  "event_name": "session_start",
  "page_location": "https://fifa-2026-streaming-guide.vercel.app/",
  "page_referrer": "",
  "page_title": "足球比赛",
  "language": "zh-cn",
  "screen_resolution": "1920x1080",
  "ga_session_id": "1733270400",
  "ga_session_number": "3"
}
```

### user_engagement

用户离开页面，或互动累计到一定时间时发。用 `engagement_time_msec` 算互动时长。

| 字段 | 类型 | 示例 | 说明 |
| --- | --- | --- | --- |
| `event_name` | string | `user_engagement` | |
| `engagement_time_msec` | number | `15430` | 这段互动的毫秒数 |

```json
{
  "event_name": "user_engagement",
  "engagement_time_msec": 15430,
  "page_location": "https://fifa-2026-streaming-guide.vercel.app/match.html?id=umc.cse.xxxxxxxxxxxxxxxx&lang=zh-Hans",
  "page_referrer": "https://fifa-2026-streaming-guide.vercel.app/",
  "page_title": "Mexico vs South Africa",
  "language": "zh-cn",
  "screen_resolution": "1920x1080",
  "ga_session_id": "1733270400",
  "ga_session_number": "3"
}
```

## 4. scroll — 滚动深度

增强型衡量。每个页面只发一次，阈值固定是文档高度的 90%。没有 25%、50% 这些档。

首页赛程很长，用户滚到页面大约 90% 时发。详情页 `body` 是 `height: 100vh; overflow: hidden`，文档本身通常不能滚。GA4 对「一打开就已经超过 90%」的页面会在加载后马上发一条 `scroll`。详情页如果出现 `scroll`，多半是这个原因，不代表用户在面板里滚动了。

### 上报字段

| 字段 | 类型 | 示例 | 说明 |
| --- | --- | --- | --- |
| `event_name` | string | `scroll` | |
| `percent_scrolled` | number | `90` | 只有 90 这一个值 |

```json
{
  "event_name": "scroll",
  "percent_scrolled": 90,
  "page_location": "https://fifa-2026-streaming-guide.vercel.app/",
  "page_referrer": "",
  "page_title": "足球比赛",
  "language": "zh-cn",
  "screen_resolution": "1920x1080",
  "ga_session_id": "1733270400",
  "ga_session_number": "3"
}
```

## 5. click — 出站点击

增强型衡量。点击 `<a href>`，且链接主机名和当前页不同，发事件名 `click`，`outbound` 为 true。同站链接不发。

当前会触发的链接：

- 首页、详情页的观看按钮。`watchHTML()` / 详情页观看区生成 `<a href="外链" target="_blank">`，文案是 `LivexTV` 或 `AppleTV`。
- 首页页脚国际足联赛程链接，主机名 `www.fifa.com`。

不会触发的操作：

- 点比赛卡片进详情。那是 `div.match-main` 的点击，然后 `location.href` 跳转，不是出站 `<a>`。
- 详情页返回。链接是 `./` 或 `./?lang=`，同站。
- 国家、语言、即将开始 / 全部，都是 `<button>`。

观看按钮的比赛 ID、来源（LivexTV / AppleTV）没有单独字段。来源只出现在 `link_text` 里，比赛只出现在当时的 `page_location` 里（详情页 URL 带 `id`，首页 URL 不带这场比赛的 id）。

### 上报字段

| 字段 | 类型 | 示例 | 说明 |
| --- | --- | --- | --- |
| `event_name` | string | `click` | |
| `link_url` | string | `https://tv.apple.com/us/sporting-event/umc.cse.example` | `<a href>` 解析后的完整 URL |
| `link_domain` | string | `tv.apple.com` | 主机名 |
| `link_text` | string | `▶️ AppleTV` | 链接可见文字 |
| `link_classes` | string | `""` | 当前观看链接没有 class |
| `link_id` | string | `""` | 当前观看链接没有 id |
| `outbound` | boolean | `true` | 出站时为 true |

### 首页点 Apple TV

```json
{
  "event_name": "click",
  "link_url": "https://tv.apple.com/us/sporting-event/umc.cse.example",
  "link_domain": "tv.apple.com",
  "link_text": "▶️ AppleTV",
  "link_classes": "",
  "link_id": "",
  "outbound": true,
  "page_location": "https://fifa-2026-streaming-guide.vercel.app/",
  "page_referrer": "",
  "page_title": "足球比赛",
  "language": "zh-cn",
  "screen_resolution": "1920x1080",
  "ga_session_id": "1733270400",
  "ga_session_number": "3"
}
```

### 详情页点 LivexTV

```json
{
  "event_name": "click",
  "link_url": "https://example-stream.example/match/31569",
  "link_domain": "example-stream.example",
  "link_text": "LivexTV",
  "link_classes": "",
  "link_id": "",
  "outbound": true,
  "page_location": "https://fifa-2026-streaming-guide.vercel.app/match.html?id=umc.cse.xxxxxxxxxxxxxxxx&lang=zh-Hans",
  "page_referrer": "https://fifa-2026-streaming-guide.vercel.app/",
  "page_title": "Mexico vs South Africa",
  "language": "zh-cn",
  "screen_resolution": "1920x1080",
  "ga_session_id": "1733270400",
  "ga_session_number": "3"
}
```

详情页观看链接的可见文字没有前面的播放符号，首页有 `▶️ `。

### 页脚足联链接

```json
{
  "event_name": "click",
  "link_url": "https://www.fifa.com/en/tournaments/mens/worldcup/canadamexicousa2026/scores-fixtures",
  "link_domain": "www.fifa.com",
  "link_text": "FIFA.com",
  "link_classes": "",
  "link_id": "",
  "outbound": true,
  "page_location": "https://fifa-2026-streaming-guide.vercel.app/",
  "page_title": "足球比赛"
}
```

`link_text` 随当前语言的 `fifaSite` 文案变化。

## 6. 容器开着、当前页面基本不会发的事件

这些开关在已发布容器里是开的。按现在的 DOM，正常操作不会走到。以后加上对应的标签，不用改 GTM 就会开始上报。参数表按 GA4 增强型衡量的字段列出。

### file_download

点击指向常见文件后缀的链接时发（pdf、xlsx、docx、csv、zip、mp4、mp3 等）。现在的观看链接和页脚都是网页，不是文件。

| 字段 | 类型 | 示例 |
| --- | --- | --- |
| `event_name` | string | `file_download` |
| `file_extension` | string | `pdf` |
| `file_name` | string | `fixtures.pdf` |
| `link_url` | string | `https://example.com/fixtures.pdf` |
| `link_text` | string | `Download` |
| `link_domain` | string | `example.com` |
| `link_id` | string | `""` |
| `link_classes` | string | `""` |

```json
{
  "event_name": "file_download",
  "file_extension": "pdf",
  "file_name": "fixtures.pdf",
  "link_url": "https://example.com/fixtures.pdf",
  "link_text": "Download",
  "link_domain": "example.com",
  "link_id": "",
  "link_classes": "",
  "page_location": "https://fifa-2026-streaming-guide.vercel.app/",
  "page_title": "足球比赛"
}
```

### form_start / form_submit

页面上出现 `<form>`，用户第一次和表单交互时发 `form_start`，提交时发 `form_submit`。

现在没有 `<form>`。首页搜索是单独的 `<input id="search">`，不走这两条，走上面的 `search`。

`form_start`：

| 字段 | 类型 | 示例 |
| --- | --- | --- |
| `event_name` | string | `form_start` |
| `form_id` | string | `feedback` |
| `form_name` | string | `feedback` |
| `form_destination` | string | `https://fifa-2026-streaming-guide.vercel.app/thanks` |

```json
{
  "event_name": "form_start",
  "form_id": "feedback",
  "form_name": "feedback",
  "form_destination": "https://fifa-2026-streaming-guide.vercel.app/thanks",
  "page_location": "https://fifa-2026-streaming-guide.vercel.app/",
  "page_title": "足球比赛"
}
```

`form_submit` 多一个提交按钮文字：

| 字段 | 类型 | 示例 |
| --- | --- | --- |
| `event_name` | string | `form_submit` |
| `form_id` | string | `feedback` |
| `form_name` | string | `feedback` |
| `form_destination` | string | `https://fifa-2026-streaming-guide.vercel.app/thanks` |
| `form_submit_text` | string | `Send` |

```json
{
  "event_name": "form_submit",
  "form_id": "feedback",
  "form_name": "feedback",
  "form_destination": "https://fifa-2026-streaming-guide.vercel.app/thanks",
  "form_submit_text": "Send",
  "page_location": "https://fifa-2026-streaming-guide.vercel.app/",
  "page_title": "足球比赛"
}
```

### view_search_results

增强型衡量的「站内搜索」。URL 的查询参数名是 `q`、`s`、`search`、`query`、`keyword` 之一时，随那次 `page_view` 再发一条，事件名是 `view_search_results`。

首页搜索框只改内存里的 `query`，不改地址栏，所以不会发这条。它和业务事件 `search` 是两条。参数名都叫 `search_term`，事件名不同。

本站正常查询参数是 `lang`、`match`（首页）和 `id`、`lang`（详情），都不在上面的名单里。

| 字段 | 类型 | 示例 |
| --- | --- | --- |
| `event_name` | string | `view_search_results` |
| `search_term` | string | `mexico` |

有人打开 `/?q=mexico` 时：

```json
{
  "event_name": "view_search_results",
  "search_term": "mexico",
  "page_location": "https://fifa-2026-streaming-guide.vercel.app/?q=mexico",
  "page_title": "Football Matches"
}
```

### video_start / video_progress / video_complete

页面里有 HTML5 `<video>` 或内嵌 YouTube 时发。当前两个页面都没有。`video_progress` 在播放到 10%、25%、50%、75% 时各发一次。

| 字段 | 类型 | 示例 | 哪些事件有 |
| --- | --- | --- | --- |
| `event_name` | string | `video_start` | `video_start`、`video_progress`、`video_complete` |
| `video_provider` | string | `youtube` | 三个都有 |
| `video_title` | string | `Highlights` | 三个都有 |
| `video_url` | string | `https://www.youtube.com/watch?v=abc` | 三个都有 |
| `video_duration` | number | `180` | 三个都有，单位秒 |
| `video_current_time` | number | `45` | 三个都有，单位秒 |
| `video_percent` | number | `25` | 主要在 `video_progress` |
| `visible` | boolean | `true` | 视频在视口里时为 true |

```json
{
  "event_name": "video_progress",
  "video_provider": "youtube",
  "video_title": "Highlights",
  "video_url": "https://www.youtube.com/watch?v=abc",
  "video_duration": 180,
  "video_current_time": 45,
  "video_percent": 25,
  "visible": true,
  "page_location": "https://fifa-2026-streaming-guide.vercel.app/match.html?id=umc.cse.xxxxxxxxxxxxxxxx&lang=zh-Hans",
  "page_title": "Mexico vs South Africa"
}
```

## 现在没有单独埋的交互

这些操作今天只能从 `page_view` 的 URL，或出站 `click` 间接看出来，没有自己的事件名和字段：

| 操作 | 现在的数据 |
| --- | --- |
| 切换国家、语言 | 没有事件。语言之后如果跟着整页跳转，会出现在下一条 `page_location` 的 `lang` 上 |
| 切换「即将开始 / 全部」 | 没有事件 |
| 打开某场比赛 | 只有详情页 `page_view`。`page_location` 含 `id` 和 `lang`，没有主队、客队、联赛字段 |
| 详情页切换总览 / 技术统计 / 球员 | 没有事件 |
| 搜索之后点了哪一场 | 没有事件。`search` 只有词 |
| 点观看 | 只有出站 `click`。没有 `match_id`、`provider` 字段 |

## 新增一条事件

沿用现在的 `gtag`。容器里的 Google 代码会把这种调用收成 GA4 事件，一般不用再在 GTM 里加标签。

```javascript
if (typeof gtag === "function") {
  gtag("event", "watch_click", {
    match_id: "umc.cse.xxxxxxxxxxxxxxxx",
    provider: "appletv",
    link_url: "https://tv.apple.com/..."
  });
}
```

`dataLayer` 里就是：

```json
["event", "watch_click", {
  "match_id": "umc.cse.xxxxxxxxxxxxxxxx",
  "provider": "appletv",
  "link_url": "https://tv.apple.com/..."
}]
```

约定：

- 事件名、参数名用小写加下划线，字母开头，最长 40 个字符。
- 参数值最长按 100 个字符准备。搜索词已经在发送前截断，新参数也要自己截。
- 不要传邮箱、电话、姓名。容器会涂邮箱，但不要依赖涂抹。
- 事件名避开 GA4 已经占用的：`page_view`、`click`、`scroll`、`search`、`session_start`、`first_visit`、`user_engagement`、`file_download`、`form_start`、`form_submit`、`view_search_results`、`video_start`、`video_progress`、`video_complete`。
- 观看链接已经会发一条出站 `click`。再在同一个 `<a>` 上发自定义事件，一次点击会有两条。要么用自定义事件上的 `match_id` 做分析、把出站点击当噪声，要么在 GTM 里关掉增强型衡量的出站点击。

改完用 GA4 的 DebugView 看 `G-S20J73CQP2`。浏览器控制台可以看队列：

```javascript
window.dataLayer
```

自定义事件要等 Google 代码处理之后，才会变成报表里的一条。只在 `dataLayer` 里看到 `["event", "watch_click", …]`，说明页面已经交给 GTM，不表示资源里已经出现。
