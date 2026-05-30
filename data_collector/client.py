"""
football-data.org API 客户端
免费版限制：每分钟 10 次请求，仅支持 6 大联赛 + 欧冠
"""

import os
import time
import logging
from typing import Optional

import requests
from dotenv import load_dotenv

from config import API_BASE_URL, API_RATE_LIMIT_SECONDS

load_dotenv()
logger = logging.getLogger(__name__)


class FootballDataClient:
    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or os.getenv("FOOTBALL_DATA_API_KEY")
        if not self.api_key or self.api_key == "your_api_key_here":
            raise ValueError(
                "未设置 API Key！\n"
                "请前往 https://www.football-data.org/ 免费注册，\n"
                "然后将 Key 填入 .env 文件：FOOTBALL_DATA_API_KEY=xxx"
            )
        self.session = requests.Session()
        self.session.headers.update({
            "X-Auth-Token": self.api_key,
            "Accept": "application/json",
        })
        self._last_request_time = 0.0

    def _get(self, path: str, params: Optional[dict] = None) -> dict:
        """带限速的 GET 请求"""
        elapsed = time.time() - self._last_request_time
        if elapsed < API_RATE_LIMIT_SECONDS:
            wait = API_RATE_LIMIT_SECONDS - elapsed
            logger.debug(f"限速等待 {wait:.1f}s ...")
            time.sleep(wait)

        url = f"{API_BASE_URL}{path}"
        logger.info(f"GET {url} params={params}")
        resp = self.session.get(url, params=params, timeout=15)
        self._last_request_time = time.time()

        if resp.status_code == 429:
            logger.warning("触发限速，等待 60s 后重试...")
            time.sleep(60)
            return self._get(path, params)

        resp.raise_for_status()
        return resp.json()

    # ------------------------------------------------------------------ #
    #  赛事 / 联赛
    # ------------------------------------------------------------------ #
    def get_competition(self, code: str) -> dict:
        """获取联赛基本信息"""
        return self._get(f"/competitions/{code}")

    def get_standings(self, code: str, season: Optional[int] = None) -> dict:
        """获取积分榜"""
        params = {"season": season} if season else {}
        return self._get(f"/competitions/{code}/standings", params)

    def get_scorers(self, code: str, season: Optional[int] = None, limit: int = 20) -> dict:
        """获取射手榜"""
        params = {"limit": limit}
        if season:
            params["season"] = season
        return self._get(f"/competitions/{code}/scorers", params)

    # ------------------------------------------------------------------ #
    #  比赛
    # ------------------------------------------------------------------ #
    def get_matches(
        self,
        code: str,
        season: Optional[int] = None,
        matchday: Optional[int] = None,
        date_from: Optional[str] = None,   # "YYYY-MM-DD"
        date_to: Optional[str] = None,
        status: Optional[str] = None,      # SCHEDULED / FINISHED / LIVE
    ) -> dict:
        """获取联赛比赛列表"""
        params: dict = {}
        if season:
            params["season"] = season
        if matchday:
            params["matchday"] = matchday
        if date_from:
            params["dateFrom"] = date_from
        if date_to:
            params["dateTo"] = date_to
        if status:
            params["status"] = status
        return self._get(f"/competitions/{code}/matches", params)

    def get_match(self, match_id: int) -> dict:
        """获取单场比赛详情"""
        return self._get(f"/matches/{match_id}")

    # ------------------------------------------------------------------ #
    #  球队
    # ------------------------------------------------------------------ #
    def get_teams(self, code: str, season: Optional[int] = None) -> dict:
        """获取联赛全部球队"""
        params = {"season": season} if season else {}
        return self._get(f"/competitions/{code}/teams", params)

    def get_team(self, team_id: int) -> dict:
        """获取球队详情"""
        return self._get(f"/teams/{team_id}")

    def get_team_matches(
        self,
        team_id: int,
        season: Optional[int] = None,
        status: Optional[str] = None,
        limit: int = 10,
    ) -> dict:
        """获取球队近期/历史比赛"""
        params: dict = {"limit": limit}
        if season:
            params["season"] = season
        if status:
            params["status"] = status
        return self._get(f"/teams/{team_id}/matches", params)
