"""
数据同步脚本
用法：
  python sync.py                      # 同步所有联赛当前赛季
  python sync.py --competition PL     # 只同步英超
  python sync.py --season 2024        # 同步指定赛季
  python sync.py --history 3          # 同步近3个赛季历史数据
"""

import argparse
import logging
import os
import sys
from datetime import datetime
from tqdm import tqdm

from data_collector.client import FootballDataClient
from data_collector.storage import init_db, upsert_teams, upsert_matches, upsert_standings
from config import COMPETITIONS, DATA_DIR

os.makedirs(DATA_DIR, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(os.path.join(DATA_DIR, "sync.log"), encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger(__name__)


def sync_competition(client: FootballDataClient, code: str, season: int | None, name: str):
    logger.info(f"=== 开始同步：{name}({code})  赛季:{season or '当前'} ===")

    # 1. 球队信息
    try:
        teams_data = client.get_teams(code, season)
        upsert_teams(code, teams_data.get("teams", []))
    except Exception as e:
        logger.warning(f"[{code}] 获取球队失败: {e}")

    # 2. 比赛数据
    try:
        matches_data = client.get_matches(code, season=season)
        upsert_matches(code, matches_data.get("matches", []))
    except Exception as e:
        logger.warning(f"[{code}] 获取比赛失败: {e}")

    # 3. 积分榜
    try:
        standings_data = client.get_standings(code, season)
        season_year = season
        if not season_year:
            # 从返回数据里取
            filters = standings_data.get("filters", {})
            season_year = filters.get("season")
            if season_year:
                try:
                    season_year = int(str(season_year)[:4])
                except Exception:
                    season_year = None
        upsert_standings(code, season_year, standings_data.get("standings", []))
    except Exception as e:
        logger.warning(f"[{code}] 获取积分榜失败: {e}")

    logger.info(f"=== 完成：{name}({code}) ===\n")


def main():
    parser = argparse.ArgumentParser(description="足球数据同步工具")
    parser.add_argument("--competition", "-c", help="指定联赛代码，如 PL / PD / BL1 / SA / FL1 / CL")
    parser.add_argument("--season", "-s", type=int, help="指定赛季起始年份，如 2024 表示 2024-25 赛季")
    parser.add_argument("--history", type=int, default=0, metavar="N", help="额外同步近N个历史赛季（如 --history 3）")
    args = parser.parse_args()

    # 初始化数据库
    init_db()

    # 初始化 API 客户端
    try:
        client = FootballDataClient()
    except ValueError as e:
        logger.error(str(e))
        sys.exit(1)

    current_year = datetime.now().year
    # 当前赛季起始年：如果现在是6月前还在上赛季
    current_season = current_year - 1 if datetime.now().month < 7 else current_year

    # 确定要同步的联赛
    if args.competition:
        code = args.competition.upper()
        if code not in COMPETITIONS:
            logger.error(f"不支持的联赛代码：{code}，可选：{list(COMPETITIONS.keys())}")
            sys.exit(1)
        competitions = {code: COMPETITIONS[code]}
    else:
        competitions = COMPETITIONS

    # 确定要同步的赛季列表
    seasons: list[int | None] = []
    if args.season:
        seasons.append(args.season)
    else:
        seasons.append(None)  # 当前赛季

    if args.history > 0:
        base = args.season if args.season else current_season
        for i in range(1, args.history + 1):
            seasons.append(base - i)

    # 执行同步
    tasks = [(code, name, s) for code, name in competitions.items() for s in seasons]
    logger.info(f"共 {len(tasks)} 个同步任务，联赛：{list(competitions.keys())}，赛季：{seasons}")

    for code, name, season in tqdm(tasks, desc="同步进度"):
        sync_competition(client, code, season, name)

    logger.info("全部同步完成！")


if __name__ == "__main__":
    main()
