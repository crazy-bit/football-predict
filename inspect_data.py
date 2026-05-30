"""
数据快速查看工具
用法：python inspect_data.py
"""

import sys
from data_collector.storage import init_db, get_finished_matches, get_upcoming_matches, get_conn


def show_summary():
    init_db()
    conn = get_conn()

    print("\n===== 数据库概况 =====")

    # 各联赛比赛数量
    rows = conn.execute("""
        SELECT competition, season, status, COUNT(*) as cnt
        FROM matches
        GROUP BY competition, season, status
        ORDER BY competition, season, status
    """).fetchall()

    if not rows:
        print("暂无数据，请先运行：python sync.py")
        sys.exit(0)

    print(f"\n{'联赛':<6} {'赛季':<6} {'状态':<12} {'场数':>5}")
    print("-" * 35)
    for r in rows:
        print(f"{r['competition']:<6} {str(r['season']):<6} {r['status']:<12} {r['cnt']:>5}")

    # 最近5场已完成比赛
    print("\n===== 最近5场已完成比赛 =====")
    finished = conn.execute("""
        SELECT competition, utc_date, home_team_name, home_score, away_score, away_team_name
        FROM matches WHERE status='FINISHED'
        ORDER BY utc_date DESC LIMIT 5
    """).fetchall()
    for m in finished:
        print(f"[{m['competition']}] {m['utc_date'][:10]}  "
              f"{m['home_team_name']} {m['home_score']} - {m['away_score']} {m['away_team_name']}")

    # 未来7天赛程
    print("\n===== 未来7天赛程 =====")
    upcoming = get_upcoming_matches(days=7)
    if upcoming:
        for m in upcoming:
            print(f"[{m['competition']}] {m['utc_date'][:16]}  "
                  f"{m['home_team_name']} vs {m['away_team_name']}")
    else:
        print("（无近期赛程）")

    conn.close()


if __name__ == "__main__":
    show_summary()
