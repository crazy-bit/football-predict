# football-predict

足球比赛数据采集与预测项目，数据来源：[football-data.org](https://www.football-data.org/)（免费 API）

---

## 一、快速开始

### 1. 安装依赖

```bash
pip install -r requirements.txt
```

### 2. 获取免费 API Key

前往 https://www.football-data.org/ 注册，注册完成后邮件会发送 API Key。

### 3. 配置 Key

复制 `.env.example` 为 `.env`，填入你的 Key：

```bash
copy .env.example .env
```

编辑 `.env`：
```
FOOTBALL_DATA_API_KEY=你的key
```

---

## 二、数据同步

```bash
# 同步所有联赛当前赛季（英超+西甲+德甲+意甲+法甲+欧冠）
python sync.py

# 只同步英超
python sync.py --competition PL

# 同步英超 2023-24 赛季
python sync.py --competition PL --season 2023

# 同步所有联赛 + 近3个历史赛季
python sync.py --history 3
```

### 支持的联赛

| 代码 | 联赛       |
|------|------------|
| PL   | 英超       |
| PD   | 西甲       |
| BL1  | 德甲       |
| SA   | 意甲       |
| FL1  | 法甲       |
| CL   | UEFA 欧冠  |

---

## 三、查看数据

```bash
python inspect_data.py
```

---

## 四、项目结构

```
football-predict/
├── data/                  # 数据存储（SQLite + 日志）
│   ├── football.db        # SQLite 数据库（自动创建）
│   └── sync.log           # 同步日志
├── data_collector/
│   ├── client.py          # API 客户端（封装所有接口）
│   └── storage.py         # 数据库读写（teams/matches/standings）
├── config.py              # 联赛配置、常量
├── sync.py                # 数据同步脚本
├── inspect_data.py        # 数据概览工具
├── requirements.txt
└── .env                   # API Key（不提交到 Git）
```

---

## 五、数据库表结构

### `matches` 比赛表
| 字段 | 说明 |
|------|------|
| id | 比赛唯一ID |
| competition | 联赛代码（PL/PD...） |
| season | 赛季（起始年份） |
| matchday | 第几轮 |
| utc_date | 比赛时间（UTC） |
| status | SCHEDULED / FINISHED / LIVE |
| home/away_team_id/name | 主客队 |
| home/away_score | 全场比分 |
| home/away_ht | 半场比分 |
| winner | HOME_TEAM / AWAY_TEAM / DRAW |

### `standings` 积分榜表
包含位置、积分、进失球、胜平负、近期形势（form）等。

### `teams` 球队表
包含球队名称、缩写、队徽、主场、成立年份等。

---

## 六、免费版限制

- 每分钟最多 **10 次**请求（脚本已自动限速）
- 仅支持上述 **6 个联赛**（付费版可解锁更多）
- 不含实时比分（LIVE 数据），仅有赛后结果

---

## 七、下一步

- [ ] 特征工程：基于历史数据生成预测特征
- [ ] 预测模型：Poisson / XGBoost / 神经网络
- [ ] 赔率数据：补充 odds 数据源（如 oddsapi.io）
