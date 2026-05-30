---
name: football-injury-research
description: >
  This skill should be used when the user asks to search, verify, or summarize football player injuries,
  suspensions, absences, return dates, team news, or pre-match squad availability for a club or fixture.
  Trigger on requests like "搜索阿森纳伤病", "查询球队伤停", "injury news for Arsenal", "team news PSG vs Arsenal",
  or when a prediction report needs personnel/injury context.
---

# football-injury-research

查询并总结足球球队的球员伤病、停赛、缺阵、复出和赛前阵容可用性，输出可直接用于预测报告的结构化结论。

## 适用场景

- 搜索某支球队当前伤病、停赛、缺阵和预计复出时间。
- 查询某场比赛前双方的 team news / injury list / suspension list。
- 为胜负预测补充人员面依据，尤其是核心球员缺阵、伤疑、复出、停赛。
- 校验报告中自动采集的赛前情报是否可靠，过滤无关新闻和过期信息。

## 标准工作流

### 1. 明确查询目标

提取以下信息：
- 球队名称；
- 对手和赛事，若用户提供；
- 比赛日期或当前日期；
- 输出语言，默认使用中文；
- 是否需要合并到预测报告上下文。

若用户只给球队，例如 `阿森纳伤病情况`，按当前日期搜索该球队最近的伤病与停赛。
若用户给对阵，例如 `PSG vs 阿森纳伤停`，同时搜索双方并区分主客队。

### 2. 规划搜索词

优先使用英文和中文组合搜索。建议至少执行 2 组搜索：

```text
{team} injury suspension list return dates {opponent} {competition} {month year}
{team} team news injury update {opponent} {competition} {date}
{team} injuries every player ruled out doubtful {fixture}
{team_cn} 伤病 停赛 缺阵 复出 预计阵容 {opponent_cn} {competition_cn}
```

示例：

```text
Arsenal injury suspension list return dates Champions League final PSG May 2026
Arsenal PSG team news Madueke Timber Ben White Merino injury May 2026
阿森纳 伤病 停赛 缺阵 巴黎圣日耳曼 欧冠决赛 2026
```

### 3. 信息源优先级

按可信度优先使用：
1. 俱乐部官网、主教练发布会、官方 team news；
2. 联赛/赛事官网伤病页；
3. 专业伤病数据库，如 `Premier Injuries`；
4. 可信体育媒体，如 `BBC`、`Sky Sports`、`TNT Sports`、`ESPN`、`The Athletic`、`Sports Mole`；
5. 俱乐部本地跟队媒体，如 `football.london`、`Evening Standard`、`Daily Cannon`；
6. 聚合站如 `NewsNow` 仅用于发现线索，必须尽量回到原始媒体核验。

遇到 403 或页面不可访问时，使用搜索结果摘要和其他来源交叉验证，不要只依赖单一不可访问页面。

### 4. 抽取字段

对每名球员提取：

| 字段 | 说明 |
|---|---|
| 球员 | 中文名或英文名，保留原名更稳妥 |
| 状态 | `确定缺阵` / `存疑` / `大概率可出战` / `已复出` / `停赛` / `未知` |
| 伤情/原因 | 如膝伤、腹股沟伤、腿筋不适、背部问题、停赛原因 |
| 预计复出/对本场影响 | 如预计本场可出战、无缘本场、等待赛前评估 |
| 来源 | 简写来源名和发布时间，便于追溯 |

### 5. 状态归类规则

- `确定缺阵`：报道明确 `ruled out`、`out`、`season-ending`、`will miss`、`赛季报销`、`无缘`。
- `存疑`：报道使用 `doubtful`、`major doubt`、`race to be fit`、`uncertain`、`出战成疑`。
- `大概率可出战`：报道使用 `expected to be fit`、`likely to be available`、`minor issue`、`预计可出战`。
- `已复出`：已恢复训练或已替补/首发出场，但仍可注明比赛状态不足。
- `停赛`：明确 suspension / suspended / banned；若没有停赛，写明 `暂无明确停赛球员`。
- `未知`：只有传闻或单源模糊描述，不能当作确定事实。

### 6. 交叉验证与过滤

执行以下过滤：
- 排除旧赛季、旧月份、非本场比赛相关文章；
- 排除转会、球衣、商业、青训、女足等与一线队赛前伤停无关内容；
- 只在至少一个可信来源明确提到时写入具体球员状态；
- 多来源冲突时，保留最新发布时间的说法，并标注“仍需赛前发布会/首发确认”；
- 不编造伤停名单。没有可靠信息时，明确写：`未获取到可靠明确的核心伤停/停赛名单`。

### 7. 输出格式

默认输出：

```markdown
## {球队} 伤病/停赛情况（截至 {日期}）

| 球员 | 状态 | 伤情/原因 | 对本场影响 |
|---|---|---|---|
| ... | ... | ... | ... |

### 停赛
- 暂无明确停赛球员。/ 或列出球员。

### 对预测的影响
1. ...
2. ...
3. ...

### 主要来源
- Source A，发布时间...
- Source B，发布时间...
```

预测报告用简版上下文：

```markdown
### 人员与伤病
- {team}: {player} 确定缺阵，原因：...；{player} 存疑；{player} 大概率可出战。
- 停赛：暂无明确停赛球员。
- 影响：防线/中场/锋线轮换受到...影响，需赛前首发确认。
```

## 与 generate-report 配合

若用户要重新生成预测报告，将伤病结论作为 `--context` 传入 `generate-report`：

```bash
python .codebuddy/skills/generate-report/scripts/generate_report.py \
  --home "主队" \
  --away "客队" \
  --competition CL \
  --context "### 人员与伤病\n- ..." \
  --output reports/
```

合并到预测依据时，至少包含：
1. 确定缺阵或停赛的核心球员；
2. 关键存疑球员；
3. 已复出但比赛状态可能不足的球员；
4. 对具体位置链条的影响，如右路防守、门将、后腰保护、锋线冲击；
5. “仍需赛前首发确认”的风险提示。
