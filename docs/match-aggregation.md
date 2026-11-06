# 俱乐部比赛聚合

liveTV 和 Apple TV 各爬一份赛程。同一场比赛在页面上只留一张卡片，播出来源叠在一起。配对在 `match_info_craw_script/unify.py` 里完成，页面只负责把已经合并好的记录翻译出来。

页面上的中文队名不是配对用的名字。`index.html` 的 `teamLabel()` 用 `i18n/teams/{语言}.json` 把英文原名换成当前语言。`translations.json` 仍是爬虫用的总表。两张卡片看起来队名一样，要先看 `match_info.json` 里是不是两条记录。

## 数据流

```
livetv/crawl.py  →  database/feeds/livextv.json
apple/crawl.py   →  database/feeds/apple.json
                          │
translations.json ────────┤
team_overrides.json ──────┤
                          ▼
                     unify.py
                          │
                          ├─ database/team_dict/teams.json
                          ├─ database/team_dict/match_review.json
                          └─ match_info.json
apple/sync_i18n.py → translations.json（只补展示译名，不参与当次配对）
```

定时任务是 `.github/workflows/update_match_info.yml`。顺序是 liveTV、Apple、`unify.py`、再补翻译。

本地复跑：

```bash
python3 match_info_craw_script/unify.py
python3 match_info_craw_script/test_unify.py
```

只重建队伍表、不改 `match_info.json`：

```bash
python3 match_info_craw_script/build_teams.py
```

## 为什么同名比赛会拆成两张卡

Apple 把同一家俱乐部的男足和女足分成两个球队 ID，英文全名却相同。旧规则要求一个规范化名字只能对应一个 ID，于是 `Manchester United`、`Aston Villa` 这种名字被整条丢掉，开球时间不再参与判断。

曼联这场就是这样：liveTV `31569` 和英超男足都是 `2026-11-08T16:30:00Z`，女超是同一天 `12:00` 的另一场。现在男足卡片同时带 liveTV 和 appleTv，女足卡片不带 liveTV。回归检查在 `match_info_craw_script/test_unify.py`。

## 比对顺序

每一级都要求主客两边都过，并且落在同一个开球窗口里。窗口是 15 分钟（`KICKOFF_TOLERANCE_SECONDS`）。窗口外的比赛不互相比较。

### 1. 候选球队加开球时间

一个规范化名字对应一组 Apple 球队 ID，不再要求唯一。liveTV 的主队候选和客队候选能组成某场 Apple 比赛的两个 ID，并且开球差不超过 15 分钟，就合并。主客对调也算同一场。

窗口里如果还有第二场，用 liveTV 的 `source_names`（例如 `HD | Premier League`）和 Apple 的 `competition` 看词重合多少。重合多的优先，其次开球更近。分数、联赛重合、时间差三项都一样时不自动合并。

这一步消掉男足和女足同名的碰撞：曼联对维拉会落到 16:30 的英超，而不是 12:00 的女超。

### 2. 规范化，并比所有已知语言

`team_registry.normalize_name()`：

- NFKD，去掉组合音标，小写，`&` 变成 `and`。
- `N.E.C.`、`F.C.` 先收成 `NEC`、`FC`，避免点号把缩写拆开。
- 保留中文和其他文字，不再只留 `a-z0-9`。
- 整段去掉 `足球俱乐部`、`俱乐部`、`协会`、`足球`，以及队名末尾的 `队`。
- 整词去掉 `fc`、`afc`、`cf`、`sc`、`ac`、`club`、`football`、`soccer`。
- `TSG`、`FK`、`RB` 会改变队伍身份，不删。

`translations.json` 里对得上的各语言译名，以及 Apple 的短名、缩写，都挂到对应球队上。`曼彻斯特联`、`曼联`、`Man Utd` 命中任一已知名字，就算同一支球队。男足和女足会共享中文全名，仍交给第 1 步的开球时间拆开。

纯数字、单个字、短于 3 个字母的纯英文键不进索引，避免 `FC`、`1` 这种词把很多队连在一起。

### 3. 只在开球窗口里做字符串相似度

精确候选对不上时，才和窗口内的 Apple 比赛比。算法与 RapidFuzz 的 `token_set_ratio` 相同：词集合的交集拼上各自剩下的词，用 indel 距离算比例（替换算两次编辑）。实现在 `match_info_craw_script/team_registry.py`，不额外安装依赖。

自动合并要同时满足：

- 两边分数都至少 92（`AUTO_SCORE`）。
- 要么一个名字的词被另一个包含（`Ajax Amsterdam` 包含 `Ajax`，`RB Salzburg` 包含 `Salzburg`），要么整句比例也至少 92（`Bayern Munich` 对短名 `Bayern`）。

只共享城市名、俱乐部不同的组合不会自动合并，例如曼联对曼城、纽卡斯尔对曼联、国际米兰对 AC 米兰。

80 分到 92 分，或者原始分很高但过不了上面的包含/整句条件，写入 `database/team_dict/match_review.json` 的 `review`，不合并。完全对不上的 liveTV 记在同一文件的 `unmatched`，并在 `unify.py` 运行时打印。这些比赛仍单独成卡。

### 4. 向量和大模型不进每次抓取

同城球队在语义上很近，单独用句向量或大模型容易把曼联和曼城并错。它们只适合离线看 `match_review.json` 里剩下的残差，并且必须和开球窗口、两边队名一起用。当前抓取路径没有这一步。

## 队伍表

不要手写全量俱乐部。`build_teams.py` 和每次 `unify.py` 都会从当前 Apple 赛程加上 `translations.json` 生成 `database/team_dict/teams.json`。男足和女足各一条，即使英文全名相同也不并成一条。

每条包括：

| 字段 | 含义 |
|---|---|
| `id` / `apple_team_ids` | Apple 球队 ID（`umc.cst.*`）。现在一条记录一个 ID。 |
| `gender` | `men`、`women` 或 `mixed`。由联赛名判断，女超、Liga F、女子、Frauen 等算女足。 |
| `competitions` | 这支球队在当前赛程里出现过的联赛。 |
| `names` | 各语言正式名。英文用 Apple 的全名，其余来自翻译表里和英文规范化结果不同的译名。 |
| `aliases` | 短名和缩写，例如 `Man United`、`MUN`。 |
| `wikidata` | 可选。只给以后补别名，不当比赛主键。 |

人工别名写在 `database/team_dict/team_overrides.json`，生成队伍表时会并进去，不会被下次生成盖掉：

```json
{
  "aliases": [
    {"team_name": "Ajax", "alias": "Ajax Amsterdam"},
    {"apple_team_id": "umc.cst.xxx", "alias": "Inter Milan", "wikidata": "Q18656"}
  ]
}
```

`team_name` 会挂到所有同名球队上，男足和女足都挂，配对时再用开球时间拆开。`apple_team_id` 只挂到这一支。

## 比赛以哪套 ID 为准

合并后的比赛主键是 Apple 赛事 ID（`umc.cse.*`）。能配上的 liveTV 只追加 `watch_sources`。配不上的 liveTV 仍用自己的 `source` + `source_match_id` 单独成卡。

Apple 适合做这个站已经爬到的比赛主键：有赛事、球队、联赛、球场、比分和队徽。它不是公开的体育 TMDB，覆盖范围是 Apple 收录的赛程。

Wikidata 适合以后补球队的多语言别名（曼联男足是 `Q18656`，女足是另一条）。它没有完整、及时的赛程，不用来替换比赛 ID。

Opta、Sportradar、API-Football、football-data.org 更接近赛程事实库。现在不把已有卡片改挂到那些 ID 上，否则翻译、播放链接和已合并的卡片都要重接。

## 发布范围

`match_info.json` 保留未开赛、进行中，以及开球时间在抓取时刻往前 3 天内的完场。队名、联赛、球场、比分和状态以 Apple 为准。只有 liveTV 的比赛没有 Apple 的球队 ID 和球场。
