# 足球伤病搜索信息源与示例

## 推荐信息源

### 综合与官方
- Club official site：优先查 team news、press conference、medical update。
- League official injury page：英超等联赛的 club-by-club injury update。
- Competition official site：欧冠/杯赛赛前发布会、disciplinary/suspension 信息。

### 伤病数据库与聚合
- Premier Injuries：适合英超球队，字段通常包含伤情、状态、预计复出。
- NewsNow Injuries & Suspensions：适合发现最新新闻线索，但需回到原文交叉验证。

### 可信媒体
- BBC Sport、Sky Sports、TNT Sports、ESPN、The Athletic。
- Sports Mole：常有 `injury, suspension list and return dates` 格式文章。
- football.london / Evening Standard / Daily Cannon：适合阿森纳、切尔西、热刺等伦敦球队跟队消息。

## 搜索模板

```text
{team} injury suspension list return dates {fixture} {date}
{team} team news {opponent} injury update {competition}
{team} injuries every player ruled out doubtful {competition final}
{team_cn} 伤病 停赛 缺阵 复出 预计阵容 {opponent_cn}
```

## 阿森纳 vs PSG 示例摘要（2026-05-28 搜索案例）

> 仅作为格式示例，后续使用时必须重新搜索最新信息。

| 球员 | 状态 | 伤情/原因 | 对 PSG 前景 |
|---|---|---|---|
| Ben White | 确定/基本无缘 | 膝伤，较长期问题 | 削弱右路防守轮换 |
| Jurrien Timber | 存疑，出战希望偏低 | 腹股沟伤，长期缺阵后恢复训练 | 影响边后卫/中卫机动性 |
| Noni Madueke | 大概率可出战 | 腿筋不适/疑似抽筋，后续称非严重伤病 | 保留前场冲击力 |
| David Raya | 预计可出战 | 背部/臀部/肩部轻微不适 | 门将位置影响较小 |
| Mikel Merino | 已复出/预计可用 | 此前伤缺，对水晶宫已替补复出 | 增强中场轮换和对抗 |

停赛：未看到明确停赛球员。

主要核验来源：Sports Mole、TNT Sports、football.london、NewsNow 聚合页。
