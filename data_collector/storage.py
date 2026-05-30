"""
SQLite 数据存储层
表结构：teams / matches / standings
"""

import sqlite3
import logging
import os
from typing import Optional

from config import DB_PATH, DATA_DIR

logger = logging.getLogger(__name__)


def get_conn() -> sqlite3.Connection:
    os.makedirs(DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db():
    """建表（幂等）"""
    conn = get_conn()
    with conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS teams (
            id          INTEGER PRIMARY KEY,
            name        TEXT,
            short_name  TEXT,
            tla         TEXT,
            crest       TEXT,
            competition TEXT,
            venue       TEXT,
            founded     INTEGER,
            updated_at  TEXT
        );

        CREATE TABLE IF NOT EXISTS matches (
            id              INTEGER PRIMARY KEY,
            competition     TEXT NOT NULL,
            season          INTEGER,
            matchday        INTEGER,
            utc_date        TEXT,
            status          TEXT,
            home_team_id    INTEGER,
            home_team_name  TEXT,
            away_team_id    INTEGER,
            away_team_name  TEXT,
            home_score      INTEGER,
            away_score      INTEGER,
            home_ht         INTEGER,
            away_ht         INTEGER,
            winner          TEXT,
            stage           TEXT,
            updated_at      TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_matches_competition ON matches(competition);
        CREATE INDEX IF NOT EXISTS idx_matches_status      ON matches(status);
        CREATE INDEX IF NOT EXISTS idx_matches_utc_date    ON matches(utc_date);

        CREATE TABLE IF NOT EXISTS standings (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            competition     TEXT NOT NULL,
            season          INTEGER,
            stage           TEXT,
            type            TEXT,
            team_id         INTEGER,
            team_name       TEXT,
            position        INTEGER,
            played          INTEGER,
            won             INTEGER,
            draw            INTEGER,
            lost            INTEGER,
            goals_for       INTEGER,
            goals_against   INTEGER,
            goal_diff       INTEGER,
            points          INTEGER,
            form            TEXT,
            updated_at      TEXT,
            UNIQUE(competition, season, type, team_id)
        );
        """)
    conn.close()
    logger.info(f"数据库初始化完成：{DB_PATH}")


# ------------------------------------------------------------------ #
#  写入/更新方法
# ------------------------------------------------------------------ #

def upsert_teams(competition: str, teams: list):
    conn = get_conn()
    with conn:
        for t in teams:
            conn.execute("""
                INSERT INTO teams(id, name, short_name, tla, crest, competition, venue, founded, updated_at)
                VALUES(:id, :name, :short_name, :tla, :crest, :competition, :venue, :founded, :updated_at)
                ON CONFLICT(id) DO UPDATE SET
                    name=excluded.name, short_name=excluded.short_name,
                    tla=excluded.tla, crest=excluded.crest,
                    competition=excluded.competition, venue=excluded.venue,
                    founded=excluded.founded, updated_at=excluded.updated_at
            """, {
                "id":         t.get("id"),
                "name":       t.get("name"),
                "short_name": t.get("shortName"),
                "tla":        t.get("tla"),
                "crest":      t.get("crest"),
                "competition": competition,
                "venue":      t.get("venue"),
                "founded":    t.get("founded"),
                "updated_at": t.get("lastUpdated"),
            })
    conn.close()
    logger.info(f"[{competition}] 写入 {len(teams)} 支球队")


def upsert_matches(competition: str, matches: list):
    conn = get_conn()
    rows_written = 0
    with conn:
        for m in matches:
            score = m.get("score", {})
            full  = score.get("fullTime", {})
            half  = score.get("halfTime", {})
            home  = m.get("homeTeam", {})
            away  = m.get("awayTeam", {})
            season_year = None
            if m.get("season"):
                season_year = m["season"].get("startDate", "")[:4]
                try:
                    season_year = int(season_year)
                except (ValueError, TypeError):
                    season_year = None

            conn.execute("""
                INSERT INTO matches(
                    id, competition, season, matchday, utc_date, status,
                    home_team_id, home_team_name, away_team_id, away_team_name,
                    home_score, away_score, home_ht, away_ht,
                    winner, stage, updated_at
                ) VALUES(
                    :id, :competition, :season, :matchday, :utc_date, :status,
                    :home_team_id, :home_team_name, :away_team_id, :away_team_name,
                    :home_score, :away_score, :home_ht, :away_ht,
                    :winner, :stage, :updated_at
                )
                ON CONFLICT(id) DO UPDATE SET
                    status=excluded.status,
                    home_score=excluded.home_score, away_score=excluded.away_score,
                    home_ht=excluded.home_ht, away_ht=excluded.away_ht,
                    winner=excluded.winner, updated_at=excluded.updated_at
            """, {
                "id":             m.get("id"),
                "competition":    competition,
                "season":         season_year,
                "matchday":       m.get("matchday"),
                "utc_date":       m.get("utcDate"),
                "status":         m.get("status"),
                "home_team_id":   home.get("id"),
                "home_team_name": home.get("name"),
                "away_team_id":   away.get("id"),
                "away_team_name": away.get("name"),
                "home_score":     full.get("home"),
                "away_score":     full.get("away"),
                "home_ht":        half.get("home"),
                "away_ht":        half.get("away"),
                "winner":         score.get("winner"),
                "stage":          m.get("stage"),
                "updated_at":     m.get("lastUpdated"),
            })
            rows_written += 1
    conn.close()
    logger.info(f"[{competition}] 写入 {rows_written} 场比赛")


def upsert_standings(competition: str, season: Optional[int], standings_data: list):
    conn = get_conn()
    with conn:
        for group in standings_data:
            s_type = group.get("type", "TOTAL")
            stage  = group.get("stage", "REGULAR_SEASON")
            for row in group.get("table", []):
                team = row.get("team", {})
                conn.execute("""
                    INSERT INTO standings(
                        competition, season, stage, type,
                        team_id, team_name, position,
                        played, won, draw, lost,
                        goals_for, goals_against, goal_diff, points, form, updated_at
                    ) VALUES(
                        :competition, :season, :stage, :type,
                        :team_id, :team_name, :position,
                        :played, :won, :draw, :lost,
                        :goals_for, :goals_against, :goal_diff, :points, :form, datetime('now')
                    )
                    ON CONFLICT(competition, season, type, team_id) DO UPDATE SET
                        position=excluded.position, played=excluded.played,
                        won=excluded.won, draw=excluded.draw, lost=excluded.lost,
                        goals_for=excluded.goals_for, goals_against=excluded.goals_against,
                        goal_diff=excluded.goal_diff, points=excluded.points,
                        form=excluded.form, updated_at=excluded.updated_at
                """, {
                    "competition":    competition,
                    "season":         season,
                    "stage":          stage,
                    "type":           s_type,
                    "team_id":        team.get("id"),
                    "team_name":      team.get("name"),
                    "position":       row.get("position"),
                    "played":         row.get("playedGames"),
                    "won":            row.get("won"),
                    "draw":           row.get("draw"),
                    "lost":           row.get("lost"),
                    "goals_for":      row.get("goalsScored"),
                    "goals_against":  row.get("goalsConceded"),
                    "goal_diff":      row.get("goalDifference"),
                    "points":         row.get("points"),
                    "form":           row.get("form"),
                })
    conn.close()
    logger.info(f"[{competition}] 写入积分榜数据")


# ------------------------------------------------------------------ #
#  查询方法
# ------------------------------------------------------------------ #

def get_finished_matches(competition: Optional[str] = None, season: Optional[int] = None) -> list:
    """查询已完成比赛（供预测模型使用）"""
    conn = get_conn()
    sql = "SELECT * FROM matches WHERE status='FINISHED'"
    params = []
    if competition:
        sql += " AND competition=?"
        params.append(competition)
    if season:
        sql += " AND season=?"
        params.append(season)
    sql += " ORDER BY utc_date"
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_upcoming_matches(competition: Optional[str] = None, days: int = 7) -> list:
    """查询未来 N 天的赛程"""
    conn = get_conn()
    sql = """
        SELECT * FROM matches
        WHERE status='SCHEDULED'
          AND utc_date BETWEEN datetime('now') AND datetime('now', :days_offset)
    """
    params: dict = {"days_offset": f"+{days} days"}
    if competition:
        sql += " AND competition=:competition"
        params["competition"] = competition
    sql += " ORDER BY utc_date"
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]
