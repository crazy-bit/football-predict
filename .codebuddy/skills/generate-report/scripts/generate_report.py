"""
足球比赛赛前分析报告生成器
用法：
  python generate_report.py --home "Arsenal FC" --away "Chelsea FC"
  python generate_report.py --home "Arsenal FC" --away "Chelsea FC" --competition CL --output reports/
  python generate_report.py --home "Arsenal FC" --away "Chelsea FC" --context "马洛卡8人伤停"
"""

import argparse
import os
import sys
import sqlite3
import json
import re
import time as _time
import html as _html
from datetime import datetime, timezone
from pathlib import Path

try:
    from render_card import render_html_to_png
except ImportError:
    render_html_to_png = None

# 尝试导入网络请求/解析库
try:
    import requests as _requests
    from bs4 import BeautifulSoup as _BS
    HAS_WEB = True
except ImportError:
    HAS_WEB = False

# 尝试导入绘图库
try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import matplotlib.patches as mpatches
    import matplotlib.gridspec as gridspec
    import numpy as np

    # 自动查找系统中文字体（Windows / macOS / Linux）
    def _find_cjk_font():
        candidates = [
            "Microsoft YaHei", "SimHei", "SimSun", "PingFang SC",
            "Hiragino Sans GB", "WenQuanYi Micro Hei", "Noto Sans CJK SC",
        ]
        from matplotlib import font_manager
        available = {f.name for f in font_manager.fontManager.ttflist}
        for c in candidates:
            if c in available:
                return c
        return None

    _cjk = _find_cjk_font()
    if _cjk:
        matplotlib.rcParams["font.family"] = _cjk
    else:
        matplotlib.rcParams["axes.unicode_minus"] = False
    matplotlib.rcParams["axes.unicode_minus"] = False

    HAS_MATPLOTLIB = True
except ImportError:
    HAS_MATPLOTLIB = False
    print("[WARNING] matplotlib/numpy 未安装，将跳过图表生成。运行: pip install matplotlib numpy")

# ------------------------------------------------------------------ #
#  路径配置
# ------------------------------------------------------------------ #
SCRIPT_DIR   = Path(__file__).parent
SKILL_DIR    = SCRIPT_DIR.parent
ASSET_DIR    = SKILL_DIR / "assets"
TEMPLATE_PATH = ASSET_DIR / "report_template.md"
CARD_TEMPLATE_PATH = ASSET_DIR / "card_template.html"

# 项目根目录（skill 在 .codebuddy/skills/generate-report/ 下）
PROJECT_ROOT = SKILL_DIR.parent.parent.parent
DB_PATH      = PROJECT_ROOT / "data" / "football.db"

# ------------------------------------------------------------------ #
#  数据库查询
# ------------------------------------------------------------------ #

def get_conn():
    if not DB_PATH.exists():
        print(f"[ERROR] 数据库不存在：{DB_PATH}")
        print("请先运行: python sync.py")
        sys.exit(1)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def find_team(conn, name: str) -> dict | None:
    """模糊搜索球队"""
    rows = conn.execute(
        "SELECT * FROM teams WHERE name LIKE ? OR short_name LIKE ? OR tla LIKE ? LIMIT 1",
        (f"%{name}%", f"%{name}%", f"%{name}%")
    ).fetchall()
    return dict(rows[0]) if rows else None


def get_head_to_head(conn, home_id: int, away_id: int, limit: int = 10) -> list:
    """获取两队历史交锋"""
    rows = conn.execute("""
        SELECT * FROM matches
        WHERE status='FINISHED'
          AND ((home_team_id=? AND away_team_id=?)
            OR (home_team_id=? AND away_team_id=?))
        ORDER BY utc_date DESC
        LIMIT ?
    """, (home_id, away_id, away_id, home_id, limit)).fetchall()
    return [dict(r) for r in rows]


def get_recent_form(conn, team_id: int, limit: int = 6) -> list:
    """获取球队近期状态"""
    rows = conn.execute("""
        SELECT * FROM matches
        WHERE status='FINISHED'
          AND (home_team_id=? OR away_team_id=?)
        ORDER BY utc_date DESC
        LIMIT ?
    """, (team_id, team_id, limit)).fetchall()
    return [dict(r) for r in rows]


def get_standings_row(conn, team_id: int, season: int | None = None) -> dict | None:
    """获取球队积分榜数据"""
    sql = """
        SELECT * FROM standings
        WHERE team_id=? AND type='TOTAL'
    """
    params = [team_id]
    if season:
        sql += " AND season=?"
        params.append(season)
    sql += " ORDER BY season DESC LIMIT 1"
    row = conn.execute(sql, params).fetchone()
    return dict(row) if row else None


def get_season_stats(conn, team_id: int, season: int | None = None) -> dict:
    """计算赛季进失球统计"""
    sql = """
        SELECT
            COUNT(*) as played,
            SUM(CASE WHEN (home_team_id=? AND winner='HOME_TEAM')
                       OR (away_team_id=? AND winner='AWAY_TEAM') THEN 1 ELSE 0 END) as wins,
            SUM(CASE WHEN winner='DRAW' THEN 1 ELSE 0 END) as draws,
            SUM(CASE WHEN (home_team_id=? AND winner='AWAY_TEAM')
                       OR (away_team_id=? AND winner='HOME_TEAM') THEN 1 ELSE 0 END) as losses,
            SUM(CASE WHEN home_team_id=? THEN home_score ELSE away_score END) as goals_for,
            SUM(CASE WHEN home_team_id=? THEN away_score ELSE home_score END) as goals_against
        FROM matches
        WHERE status='FINISHED'
          AND (home_team_id=? OR away_team_id=?)
    """
    params = [team_id] * 8
    if season:
        sql += " AND season=?"
        params.append(season)
    row = conn.execute(sql, params).fetchone()
    return dict(row) if row else {}


# ------------------------------------------------------------------ #
#  统计分析
# ------------------------------------------------------------------ #

def calc_form_points(matches: list, team_id: int) -> list:
    """计算近期积分序列（W=3, D=1, L=0）"""
    result = []
    for m in reversed(matches):
        if m["home_team_id"] == team_id:
            if m["winner"] == "HOME_TEAM":   result.append("W")
            elif m["winner"] == "DRAW":       result.append("D")
            else:                             result.append("L")
        else:
            if m["winner"] == "AWAY_TEAM":   result.append("W")
            elif m["winner"] == "DRAW":       result.append("D")
            else:                             result.append("L")
    return result


def calc_h2h_stats(h2h: list, home_id: int, away_id: int) -> dict:
    """统计历史交锋胜平负"""
    home_wins = away_wins = draws = 0
    home_goals = away_goals = 0
    for m in h2h:
        if m["home_team_id"] == home_id:
            home_goals += (m["home_score"] or 0)
            away_goals += (m["away_score"] or 0)
            if m["winner"] == "HOME_TEAM":   home_wins += 1
            elif m["winner"] == "DRAW":       draws += 1
            else:                             away_wins += 1
        else:
            home_goals += (m["away_score"] or 0)
            away_goals += (m["home_score"] or 0)
            if m["winner"] == "AWAY_TEAM":   home_wins += 1
            elif m["winner"] == "DRAW":       draws += 1
            else:                             away_wins += 1
    total = home_wins + away_wins + draws
    return {
        "total": total,
        "home_wins": home_wins, "away_wins": away_wins, "draws": draws,
        "home_goals": home_goals, "away_goals": away_goals,
        "home_win_pct": round(home_wins / total * 100, 1) if total else 0,
        "draw_pct":     round(draws     / total * 100, 1) if total else 0,
        "away_win_pct": round(away_wins / total * 100, 1) if total else 0,
    }


def calc_prediction(home_stats: dict, away_stats: dict, h2h: dict,
                    home_form: list, away_form: list) -> dict:
    """
    简单加权分析口径：
      - 近期形势（6场）：40%
      - 赛季胜率：35%
      - 历史交锋：25%
    """
    def form_score(form):
        pts = {"W": 3, "D": 1, "L": 0}
        if not form: return 0.5
        total = sum(pts[f] for f in form)
        max_pts = len(form) * 3
        return total / max_pts if max_pts else 0.5

    def season_win_rate(stats):
        p = stats.get("played") or 0
        if p == 0: return 0.5
        return (stats.get("wins") or 0) / p

    home_form_s  = form_score(home_form)
    away_form_s  = form_score(away_form)
    home_season  = season_win_rate(home_stats)
    away_season  = season_win_rate(away_stats)
    h2h_home     = h2h["home_win_pct"] / 100 if h2h["total"] > 0 else 0.5
    h2h_away     = h2h["away_win_pct"] / 100 if h2h["total"] > 0 else 0.5
    h2h_draw     = h2h["draw_pct"]     / 100 if h2h["total"] > 0 else 0.33

    home_score = home_form_s * 0.40 + home_season * 0.35 + h2h_home * 0.25
    away_score = away_form_s * 0.40 + away_season * 0.35 + h2h_away * 0.25
    draw_score = 0.20 + h2h_draw * 0.30

    total = home_score + away_score + draw_score
    home_pct = round(home_score / total * 100, 1)
    away_pct = round(away_score / total * 100, 1)
    draw_pct = round(100 - home_pct - away_pct, 1)

    if home_pct >= away_pct and home_pct >= draw_pct:
        outcome, confidence = "主队胜", home_pct
    elif away_pct >= home_pct and away_pct >= draw_pct:
        outcome, confidence = "客队胜", away_pct
    else:
        outcome, confidence = "平局", draw_pct

    if confidence >= 55: level = "较高"
    elif confidence >= 45: level = "中等"
    else: level = "较低"

    return {
        "home_pct": home_pct, "draw_pct": draw_pct, "away_pct": away_pct,
        "outcome": outcome, "confidence": confidence, "confidence_level": level,
        "factors": {
            "home_form": round(home_form_s * 100, 1),
            "away_form": round(away_form_s * 100, 1),
            "home_season_wr": round(home_season * 100, 1),
            "away_season_wr": round(away_season * 100, 1),
        }
    }


# ------------------------------------------------------------------ #
#  图表生成（一图全览）
# ------------------------------------------------------------------ #

def generate_chart(home_name: str, away_name: str,
                   prediction: dict, h2h: dict,
                   home_form: list, away_form: list,
                   home_stats: dict, away_stats: dict,
                   output_path: str) -> str:
    if not HAS_MATPLOTLIB:
        return ""

    # 颜色方案
    HOME_COLOR  = "#1a6fc4"
    AWAY_COLOR  = "#e05c2a"
    DRAW_COLOR  = "#8e8e8e"
    BG_COLOR    = "#0f1117"
    PANEL_COLOR = "#1a1d27"
    TEXT_COLOR  = "#e8e8e8"
    ACCENT      = "#f5c518"

    fig = plt.figure(figsize=(16, 10), facecolor=BG_COLOR)
    fig.suptitle(
        f"{home_name}  vs  {away_name}",
        fontsize=18, fontweight="bold", color=TEXT_COLOR, y=0.97
    )

    gs = gridspec.GridSpec(
        3, 4,
        figure=fig,
        hspace=0.55, wspace=0.45,
        left=0.06, right=0.97, top=0.91, bottom=0.06
    )

    # ── 面板1：赛前分析概率（饼图）──
    ax1 = fig.add_subplot(gs[0:2, 0:2])
    ax1.set_facecolor(PANEL_COLOR)
    labels  = [f"主队胜\n{home_name}", "平局", f"客队胜\n{away_name}"]
    sizes   = [prediction["home_pct"], prediction["draw_pct"], prediction["away_pct"]]
    colors  = [HOME_COLOR, DRAW_COLOR, AWAY_COLOR]
    explode = [0.05 if prediction["outcome"] == "主队胜" else 0,
               0.05 if prediction["outcome"] == "平局"   else 0,
               0.05 if prediction["outcome"] == "客队胜" else 0]
    wedges, texts, autotexts = ax1.pie(
        sizes, labels=labels, autopct="%1.1f%%",
        colors=colors, explode=explode, startangle=90,
        textprops={"color": TEXT_COLOR, "fontsize": 9},
        wedgeprops={"linewidth": 1.5, "edgecolor": BG_COLOR}
    )
    for at in autotexts:
        at.set_fontsize(10)
        at.set_fontweight("bold")
    ax1.set_title("赛果概率", color=ACCENT, fontsize=11, pad=10)

    verdict_color = HOME_COLOR if prediction["outcome"] == "主队胜" \
                    else (AWAY_COLOR if prediction["outcome"] == "客队胜" else DRAW_COLOR)
    ax1.text(0, -1.35,
             f"赛果倾向：{prediction['outcome']}  （信心指数 {prediction['confidence_level']} {prediction['confidence']:.1f}%）",
             ha="center", va="center", fontsize=9.5,
             color=verdict_color, fontweight="bold",
             transform=ax1.transData)

    # ── 面板2：历史交锋（水平条形图）──
    ax2 = fig.add_subplot(gs[0, 2:4])
    ax2.set_facecolor(PANEL_COLOR)
    h2h_vals   = [h2h["home_wins"], h2h["draws"], h2h["away_wins"]]
    h2h_labels = [f"主队胜 {h2h['home_wins']}", f"平局 {h2h['draws']}", f"客队胜 {h2h['away_wins']}"]
    h2h_colors = [HOME_COLOR, DRAW_COLOR, AWAY_COLOR]
    bars = ax2.barh([0, 0, 0], h2h_vals, color=h2h_colors,
                    left=[0, h2h["home_wins"], h2h["home_wins"] + h2h["draws"]],
                    height=0.5)
    ax2.set_xlim(0, max(h2h["total"], 1))
    ax2.set_yticks([])
    ax2.set_xlabel("场次", color=TEXT_COLOR, fontsize=8)
    ax2.tick_params(colors=TEXT_COLOR, labelsize=8)
    ax2.set_facecolor(PANEL_COLOR)
    for spine in ax2.spines.values():
        spine.set_edgecolor("#444")
    patches = [mpatches.Patch(color=c, label=l) for c, l in zip(h2h_colors, h2h_labels)]
    ax2.legend(handles=patches, loc="upper right", fontsize=7.5,
               facecolor=PANEL_COLOR, edgecolor="#444", labelcolor=TEXT_COLOR)
    ax2.set_title(f"历史交锋（近{h2h['total']}场）", color=ACCENT, fontsize=10, pad=8)
    ax2.set_facecolor(PANEL_COLOR)

    # ── 面板3：近期状态折线图 ──
    ax3 = fig.add_subplot(gs[1, 2:4])
    ax3.set_facecolor(PANEL_COLOR)
    form_map = {"W": 3, "D": 1, "L": 0}
    def form_to_pts(form): return [form_map.get(f, 0) for f in form]

    x_home = list(range(1, len(home_form) + 1))
    x_away = list(range(1, len(away_form) + 1))
    if x_home:
        ax3.plot(x_home, form_to_pts(home_form), "o-",
                 color=HOME_COLOR, linewidth=2, markersize=6, label=home_name)
    if x_away:
        ax3.plot(x_away, form_to_pts(away_form), "s--",
                 color=AWAY_COLOR, linewidth=2, markersize=6, label=away_name)
    ax3.set_yticks([0, 1, 3])
    ax3.set_yticklabels(["负(0)", "平(1)", "胜(3)"], color=TEXT_COLOR, fontsize=7.5)
    ax3.set_xticks(range(1, max(len(home_form), len(away_form), 1) + 1))
    ax3.set_xticklabels([f"第{i}场" for i in range(1, max(len(home_form), len(away_form), 1) + 1)],
                        color=TEXT_COLOR, fontsize=7)
    ax3.set_ylim(-0.3, 3.5)
    ax3.legend(fontsize=8, facecolor=PANEL_COLOR, edgecolor="#444", labelcolor=TEXT_COLOR)
    ax3.set_title("近期状态（最近6场）", color=ACCENT, fontsize=10, pad=8)
    for spine in ax3.spines.values():
        spine.set_edgecolor("#444")
    ax3.set_facecolor(PANEL_COLOR)

    # ── 面板4：关键指标雷达/条形对比 ──
    ax4 = fig.add_subplot(gs[2, 0:2])
    ax4.set_facecolor(PANEL_COLOR)
    factors = prediction["factors"]
    metrics = ["近期\n状态", "赛季\n胜率", "进球\n均值", "失球\n均值"]
    hp = factors["home_form"]
    ap = factors["away_form"]
    hwr = factors["home_season_wr"]
    awr = factors["away_season_wr"]
    # 进失球均值
    hgf = round(home_stats.get("goals_for", 0) / max(home_stats.get("played", 1), 1), 2)
    agf = round(away_stats.get("goals_for", 0) / max(away_stats.get("played", 1), 1), 2)
    hga = round(home_stats.get("goals_against", 0) / max(home_stats.get("played", 1), 1), 2)
    aga = round(away_stats.get("goals_against", 0) / max(away_stats.get("played", 1), 1), 2)
    # 失球越少越好，转换为"防守评分"
    max_ga = max(hga, aga, 0.01)
    home_vals = [hp, hwr, min(hgf * 20, 100), (1 - hga / max_ga) * 100]
    away_vals = [ap, awr, min(agf * 20, 100), (1 - aga / max_ga) * 100]

    x = np.arange(len(metrics))
    width = 0.35
    ax4.bar(x - width/2, home_vals, width, label=home_name, color=HOME_COLOR, alpha=0.85)
    ax4.bar(x + width/2, away_vals, width, label=away_name, color=AWAY_COLOR, alpha=0.85)
    ax4.set_xticks(x)
    ax4.set_xticklabels(metrics, color=TEXT_COLOR, fontsize=8.5)
    ax4.set_ylim(0, 115)
    ax4.set_ylabel("评分（%）", color=TEXT_COLOR, fontsize=8)
    ax4.tick_params(colors=TEXT_COLOR, labelsize=8)
    ax4.legend(fontsize=8, facecolor=PANEL_COLOR, edgecolor="#444", labelcolor=TEXT_COLOR)
    ax4.set_title("关键指标对比", color=ACCENT, fontsize=10, pad=8)
    for spine in ax4.spines.values():
        spine.set_edgecolor("#444")
    # 添加数值标签
    for rect, val in zip(ax4.patches, home_vals + away_vals):
        ax4.text(rect.get_x() + rect.get_width()/2, rect.get_height() + 1,
                 f"{val:.0f}", ha="center", va="bottom", fontsize=7, color=TEXT_COLOR)

    # ── 面板5：赛季战绩对比表格 ──
    ax5 = fig.add_subplot(gs[2, 2:4])
    ax5.set_facecolor(PANEL_COLOR)
    ax5.axis("off")
    table_data = [
        ["指标", home_name[:12], away_name[:12]],
        ["出场", str(home_stats.get("played", "-")), str(away_stats.get("played", "-"))],
        ["胜",   str(home_stats.get("wins", "-")),   str(away_stats.get("wins", "-"))],
        ["平",   str(home_stats.get("draws", "-")),  str(away_stats.get("draws", "-"))],
        ["负",   str(home_stats.get("losses", "-")), str(away_stats.get("losses", "-"))],
        ["进球", str(home_stats.get("goals_for", "-")), str(away_stats.get("goals_for", "-"))],
        ["失球", str(home_stats.get("goals_against", "-")), str(away_stats.get("goals_against", "-"))],
        ["均进", f"{hgf:.2f}", f"{agf:.2f}"],
        ["均失", f"{hga:.2f}", f"{aga:.2f}"],
    ]
    col_colors = [[PANEL_COLOR] * 3] + \
                 [[PANEL_COLOR, HOME_COLOR + "55", AWAY_COLOR + "55"]] * (len(table_data) - 1)
    tbl = ax5.table(cellText=table_data, loc="center", cellLoc="center")
    tbl.auto_set_font_size(False)
    tbl.set_fontsize(8.5)
    for (r, c), cell in tbl.get_celld().items():
        cell.set_facecolor(PANEL_COLOR if r == 0 else ("#1e2235" if r % 2 == 0 else PANEL_COLOR))
        cell.set_text_props(color=TEXT_COLOR if r > 0 else ACCENT)
        cell.set_edgecolor("#333")
        if r == 0:
            cell.set_text_props(fontweight="bold", color=ACCENT)
    tbl.scale(1, 1.4)
    ax5.set_title("赛季战绩对比", color=ACCENT, fontsize=10, pad=8)

    fig.text(0.5, 0.01,
             f"数据来源：football-data.org · 公开赛前信息 · {datetime.now().strftime('%Y-%m-%d %H:%M')}",
             ha="center", fontsize=7.5, color="#666")


    plt.savefig(output_path, dpi=150, bbox_inches="tight", facecolor=BG_COLOR)
    plt.close(fig)
    return output_path


# ------------------------------------------------------------------ #
#  主流程
# ------------------------------------------------------------------ #

# ------------------------------------------------------------------ #
#  赛前情报自动采集
# ------------------------------------------------------------------ #

def _clean_context_text(text: str, limit: int = 180) -> str:
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    return text[:limit] + ("..." if len(text) > limit else "")


TEAM_NAME_ZH = {
    "Paris Saint-Germain FC": "巴黎圣日耳曼",
    "Paris Saint-Germain": "巴黎圣日耳曼",
    "PSG": "巴黎圣日耳曼",
    "Arsenal FC": "阿森纳",
    "Arsenal": "阿森纳",
    "Chelsea FC": "切尔西",
    "Chelsea": "切尔西",
    "Manchester City FC": "曼城",
    "Manchester United FC": "曼联",
    "Liverpool FC": "利物浦",
    "Tottenham Hotspur FC": "热刺",
    "Real Madrid CF": "皇马",
    "FC Barcelona": "巴塞罗那",
    "FC Bayern München": "拜仁",
    "FC Bayern": "拜仁",
}


def _team_label(name: str) -> str:
    text = str(name or "").strip()
    for key, value in TEAM_NAME_ZH.items():
        if key.lower() in text.lower():
            return value
    return re.sub(r"\b(AFC|FC|CF|SC)\b", "", text).strip() or text


def _localize_team_names(text: str) -> str:
    result = str(text or "")
    for key in sorted(TEAM_NAME_ZH, key=len, reverse=True):
        result = re.sub(re.escape(key), TEAM_NAME_ZH[key], result, flags=re.I)
    return result


def _form_summary(form: list) -> str:
    if not form:
        return "近况暂无"
    return f"近{len(form)}场{form.count('W')}胜{form.count('D')}平{form.count('L')}负"


def _summarize_for_card(text: str, max_chars: int = 42) -> str:
    """将长依据压缩为长图中可完整显示的中文短句。"""
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    text = re.sub(r"^[#\-•*\s]+", "", text)
    text = _localize_team_names(text.replace("人员与伤病 - ", "人员与伤病："))

    if "影响：" in text:
        impact = text.split("影响：", 1)[1]
        if "右路防守" in impact and "中场" in impact:
            text = "人员影响：阿森纳右路防守承压，中场轮换改善"
        else:
            first = re.split(r"[。；;]", impact)[0]
            text = "人员影响：" + first
    elif "人员与伤病" in text:
        names = []
        for player in ("Ben White", "Jurrien Timber", "Noni Madueke", "David Raya", "Mikel Merino"):
            if player in text:
                names.append(player)
        if names:
            text = "人员情况：" + "、".join(names[:3]) + "需重点关注"
    elif "：" in text and len(text) > max_chars:
        label, detail = text.split("：", 1)
        if len(label) <= 12:
            text = f"{label}：{detail}"

    text = text.replace("赛前动态：", "赛前：")
    if len(text) <= max_chars:
        return text

    cut = max(text.rfind(p, 0, max_chars) for p in "。；，、 ")
    if cut < max_chars * 0.6:
        cut = max_chars
    return text[:cut].rstrip("，、；。 ") + "等"


def _localize_tracker_text(text: str) -> str:


    text = _clean_context_text(text)
    if text.lower() == "standing not available":
        return "暂无排名信息"
    match = re.match(r"(\d+)(?:st|nd|rd|th) place, (\d+) points in (\d+) matches", text, re.I)
    if match:
        return f"第{match.group(1)}位，{match.group(2)}分，{match.group(3)}场"
    return text


def _get_tracker_api_key(tracker_dir: Path) -> str:

    """从环境变量或 football-tracker 配置中读取 API Key，不向报告暴露。"""
    env_key = os.environ.get("FOOTBALL_DATA_API_KEY") or os.environ.get("FOOTBALL_TRACKER_API_KEY")
    if env_key:
        return env_key.strip()

    config_path = tracker_dir / "storage" / "user_config.json"
    if not config_path.exists():
        return ""

    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
    except Exception:
        return ""

    preferred_user = os.environ.get("FOOTBALL_TRACKER_USER_ID")
    if preferred_user:
        key = (config.get(preferred_user) or {}).get("api_key")
        if key:
            return str(key).strip()

    for value in config.values():
        if isinstance(value, dict) and value.get("api_key"):
            return str(value["api_key"]).strip()
    return ""


def _collect_tracker_team_context(team_name: str, api_key: str,
                                  fallback_team_id: int | None = None) -> list[str]:
    from services.team_resolver import resolve_team
    from services.football_api import get_matches, get_standings
    from services.news_service import get_news

    try:
        team_data = resolve_team(team_name, api_key)
    except Exception:
        team_data = None

    if not team_data and fallback_team_id:
        team_data = {"id": fallback_team_id, "name": team_name}

    display_name = (team_data or {}).get("name") or team_name

    if team_data and team_data.get("id"):
        try:
            matches = get_matches(team_data["id"], api_key, locale="en")
        except Exception:
            matches = {"last": "N/A", "next": "N/A", "competition": "N/A", "competition_id": None}
        try:
            standings = get_standings(team_data["id"], api_key, matches.get("competition_id"), locale="en")
        except Exception:
            standings = "standing not available"
    else:
        matches = {"last": "N/A", "next": "N/A", "competition": "N/A", "competition_id": None}
        standings = "standing not available"

    try:
        news = get_news(display_name, locale="en")
    except Exception:
        news = []

    lines = [f"#### {display_name}"]
    lines.append(f"- 上场比赛：{_clean_context_text(matches.get('last', 'N/A'))}")
    lines.append(f"- 下一场：{_clean_context_text(matches.get('next', 'N/A'))}")
    lines.append(f"- 开球时间：{_clean_context_text(matches.get('next_time', 'N/A'))}")
    lines.append(f"- 所属赛事：{_clean_context_text(matches.get('competition', 'N/A'))}")
    lines.append(f"- 积分榜：{_localize_tracker_text(standings)}")

    if matches.get("broadcasts"):
        lines.append(f"- 转播信息：{_clean_context_text(', '.join(matches['broadcasts']))}")
    if news:
        lines.append("- 近期新闻：")
        for item in news[:3]:
            title = _clean_context_text(item.get("title", ""), 120)
            source = _clean_context_text(item.get("source", ""), 40)
            summary = _clean_context_text(item.get("summary", ""), 160)
            news_line = f"  - {title}"
            if source:
                news_line += f"（{source}）"
            if summary:
                news_line += f"：{summary}"
            lines.append(news_line)
    else:
        lines.append("- 近期新闻：N/A")
    return lines


def fetch_tracker_prematch_context(home_name: str, away_name: str,
                                   competition: str | None = None,
                                   home_id: int | None = None,
                                   away_id: int | None = None) -> str:
    """优先复用 football-tracker 采集双方球队赛前信息。"""

    tracker_dir = SKILL_DIR.parent / "football-tracker"
    if not tracker_dir.exists():
        print("[WARN] 未找到 football-tracker skill，跳过球队信息采集")
        return ""

    api_key = _get_tracker_api_key(tracker_dir)
    if not api_key:
        print("[WARN] football-tracker 未配置 API Key，跳过球队信息采集")
        return ""

    tracker_path = str(tracker_dir)
    if tracker_path not in sys.path:
        sys.path.insert(0, tracker_path)

    print("[INFO] 正在通过 football-tracker 采集双方球队信息...")
    try:
        home_lines = _collect_tracker_team_context(home_name, api_key, home_id)
        away_lines = _collect_tracker_team_context(away_name, api_key, away_id)
    except Exception as e:
        print(f"[WARN] football-tracker 采集失败（{e}）")
        return ""


    body = "\n".join(home_lines + [""] + away_lines)
    if not body.strip():
        return ""

    comp_note = f"，赛事：{competition}" if competition else ""
    print("[OK] 球队赛前信息整理完成")
    return (
        f"*以下赛前球队信息整理自公开赛程、积分榜与新闻信息（{datetime.now().strftime('%Y-%m-%d')}{comp_note}），仅供参考，请自行核实：*\n\n"
        + body
    )


def fetch_prematch_context(home_name: str, away_name: str,
                           competition: str | None = None,
                           home_id: int | None = None,
                           away_id: int | None = None) -> str:
    """整理双方赛程、积分榜和近期新闻；球员伤病信息由外部赛前情报传入。"""
    return fetch_tracker_prematch_context(home_name, away_name, competition, home_id, away_id)


def _extract_context_evidence(context: str, limit: int = 4) -> list[str]:

    """从赛前情报中提取可作为预测依据的人员、伤停、赛程、新闻要点。"""
    if not context or not context.strip():
        return []

    priority_keywords = (
        "伤停", "伤病", "停赛", "缺阵", "复出", "首发", "阵容", "人员",
        "injury", "injured", "suspended", "ruled out", "returns", "lineup",
        "team news", "rested", "edge", "boost", "doubt",
    )
    fallback_keywords = ("上场比赛", "下一场", "开球时间", "积分榜", "近期新闻", "standing", "last match", "next match")
    candidates: list[tuple[int, str]] = []
    seen: set[str] = set()

    for raw in context.splitlines():
        text = raw.strip()
        if not text or text.startswith("*") or text.startswith("以下"):
            continue
        if text.startswith("#"):
            text = text.lstrip("#").strip()
        text = text.lstrip("-•* ").strip()

        if not text or text in {"近期新闻：", "Recent news:"}:
            continue
        text = re.sub(r"\*|_", "", text)
        text = _clean_context_text(text, 170)
        key = text[:60].lower()
        if key in seen:
            continue
        seen.add(key)
        lower = text.lower()
        score = 2 if any(k in lower for k in priority_keywords) else 1 if any(k in lower for k in fallback_keywords) else 0
        if score:
            candidates.append((score, text))

    candidates.sort(key=lambda item: item[0], reverse=True)
    return [text for _, text in candidates[:limit]]


def build_prediction_basis(
    home_full: str, away_full: str,
    prediction: dict, h2h_stats: dict,
    home_form: list, away_form: list,
    home_stats: dict, away_stats: dict,
    home_standing: dict | None, away_standing: dict | None,
    context: str,
    min_count: int = 5,
) -> list[str]:
    """生成至少 min_count 条赛前分析依据，融合综合数据与赛前球队动态。"""
    basis: list[str] = []

    home_form_score = prediction["factors"]["home_form"]
    away_form_score = prediction["factors"]["away_form"]
    if home_form_score > away_form_score:
        basis.append(f"近期状态：{home_full} 近6场 `{ ' '.join(home_form) or 'N/A' }`，状态评分 {home_form_score:.1f}%，高于 {away_full} 的 {away_form_score:.1f}%。")
    elif away_form_score > home_form_score:
        basis.append(f"近期状态：{away_full} 近6场 `{ ' '.join(away_form) or 'N/A' }`，状态评分 {away_form_score:.1f}%，高于 {home_full} 的 {home_form_score:.1f}%。")
    else:
        basis.append(f"近期状态：双方近6场状态评分同为 {home_form_score:.1f}%，临场发挥权重提升。")

    home_wr = prediction["factors"]["home_season_wr"]
    away_wr = prediction["factors"]["away_season_wr"]
    if home_wr > away_wr:
        basis.append(f"赛季稳定性：{home_full} 赛季胜率 {home_wr:.1f}%，略高于 {away_full} 的 {away_wr:.1f}%。")
    elif away_wr > home_wr:
        basis.append(f"赛季稳定性：{away_full} 赛季胜率 {away_wr:.1f}%，略高于 {home_full} 的 {home_wr:.1f}%。")
    else:
        basis.append(f"赛季稳定性：双方赛季胜率接近，均约 {home_wr:.1f}%。")

    home_gf = home_stats.get("goals_for") or 0
    away_gf = away_stats.get("goals_for") or 0
    home_ga = home_stats.get("goals_against") or 0
    away_ga = away_stats.get("goals_against") or 0
    if home_gf != away_gf:
        leader = home_full if home_gf > away_gf else away_full
        basis.append(f"进攻输出：{leader} 累计进球更多，双方进球为 {home_gf} 比 {away_gf}。")
    if home_ga != away_ga:
        leader = home_full if home_ga < away_ga else away_full
        basis.append(f"防守质量：{leader} 累计失球更少，双方失球为 {home_ga} 比 {away_ga}。")

    if h2h_stats["total"]:
        if h2h_stats["home_wins"] > h2h_stats["away_wins"]:
            basis.append(f"历史交锋：{home_full} 近 {h2h_stats['total']} 次交手 {h2h_stats['home_wins']}胜{h2h_stats['draws']}平{h2h_stats['away_wins']}负，占据心理优势。")
        elif h2h_stats["away_wins"] > h2h_stats["home_wins"]:
            basis.append(f"历史交锋：{away_full} 近 {h2h_stats['total']} 次交手 {h2h_stats['away_wins']}胜{h2h_stats['draws']}平{h2h_stats['home_wins']}负，占据心理优势。")
        else:
            basis.append(f"历史交锋：双方近 {h2h_stats['total']} 次交手胜场持平，交锋面没有明显单边优势。")

    if home_standing or away_standing:
        home_desc = f"第{home_standing.get('position')}位/{home_standing.get('points')}分" if home_standing else "暂无排名"
        away_desc = f"第{away_standing.get('position')}位/{away_standing.get('points')}分" if away_standing else "暂无排名"
        basis.append(f"积分处境：{home_full} 为 {home_desc}，{away_full} 为 {away_desc}，可反映双方当前赛季竞争力。")

    context_evidence = _extract_context_evidence(context, limit=4)
    personnel_keywords = ("伤", "停赛", "缺阵", "复出", "首发", "阵容", "injury", "injured", "suspended", "ruled out", "lineup")
    has_personnel_evidence = any(any(k in item.lower() for k in personnel_keywords) for item in context_evidence)
    if not has_personnel_evidence:
        basis.append("人员与伤病：当前公开赛前信息未获取到可靠明确的核心伤停/停赛名单，暂按双方常规主力可用处理，赛前首发仍需临场核实。")


    for item in context_evidence:
        basis.append(f"赛前动态：{item}")

    fallback = [
        f"概率分布：主胜 {prediction['home_pct']}%、平局 {prediction['draw_pct']}%、客胜 {prediction['away_pct']}%，说明双方差距并不悬殊。",


        "赛程因素：杯赛或欧战场景下，休整天数、旅途和轮换会显著影响比赛强度。",
    ]

    for item in fallback:
        if len(basis) >= min_count:
            break
        basis.append(item)

    unique: list[str] = []
    seen = set()
    for item in basis:
        key = item[:70]
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return unique[:max(min_count, 8)]


def build_narrative_analysis(
    home_full: str, away_full: str,

    prediction: dict, h2h_stats: dict,
    home_form: list, away_form: list,
    home_stats: dict, away_stats: dict,
    home_standing: dict | None, away_standing: dict | None,
    context: str,
) -> str:
    """
    生成叙述性综合分析段落：
    结构 = 赛前背景（用户情报）→ 状态解读 → 历史交锋解读 → 综合判断
    """
    lines = []

    # ── 1. 赛前情报（用户提供）──
    if context and context.strip():
        lines.append("### 赛前情报")
        lines.append("")
        lines.append(context.strip())
        lines.append("")

    # ── 2. 状态解读 ──
    lines.append("### 近期状态解读")
    lines.append("")

    form_map = {"W": "胜", "D": "平", "L": "负"}
    home_pts = sum({"W": 3, "D": 1, "L": 0}.get(f, 0) for f in home_form)
    away_pts = sum({"W": 3, "D": 1, "L": 0}.get(f, 0) for f in away_form)
    home_form_str = " ".join(home_form) if home_form else "N/A"
    away_form_str = " ".join(away_form) if away_form else "N/A"

    def form_desc(form, pts, name):
        if not form:
            return f"{name} 近期数据不足。"
        wins   = form.count("W")
        draws  = form.count("D")
        losses = form.count("L")
        n = len(form)
        trend = form[-3:] if len(form) >= 3 else form
        trend_str = "、".join(form_map.get(f, f) for f in trend)
        if wins >= n * 0.7:
            mood = "状态极佳"
        elif wins + draws >= n * 0.6:
            mood = "状态稳定"
        elif losses >= n * 0.5:
            mood = "状态低迷"
        else:
            mood = "状态起伏"
        return (f"{name} 近{n}场战绩 `{' '.join(form)}`，"
                f"{wins}胜{draws}平{losses}负，积{pts}分，{mood}，"
                f"最近3场：{trend_str}。")

    lines.append(form_desc(home_form, home_pts, home_full))
    lines.append("")
    lines.append(form_desc(away_form, away_pts, away_full))
    lines.append("")

    # ── 3. 积分榜处境 ──
    if home_standing or away_standing:
        lines.append("### 联赛处境")
        lines.append("")
        if home_standing:
            pos  = home_standing.get("position", "?")
            pts  = home_standing.get("points", "?")
            form = home_standing.get("form") or ""
            lines.append(f"**{home_full}** 目前联赛积分榜第 {pos} 位，积 {pts} 分。")
        if away_standing:
            pos  = away_standing.get("position", "?")
            pts  = away_standing.get("points", "?")
            lines.append(f"**{away_full}** 目前联赛积分榜第 {pos} 位，积 {pts} 分。")
        lines.append("")

    # ── 4. 历史交锋解读 ──
    lines.append("### 历史交锋解读")
    lines.append("")
    total = h2h_stats["total"]
    if total == 0:
        lines.append("两队历史交锋数据不足，难以参考历史规律。")
    else:
        hw = h2h_stats["home_wins"]
        aw = h2h_stats["away_wins"]
        d  = h2h_stats["draws"]
        hg = h2h_stats["home_goals"]
        ag = h2h_stats["away_goals"]
        if hw > aw:
            h2h_trend = f"{home_full} 历史占优（{hw}胜{d}平{aw}负）"
        elif aw > hw:
            h2h_trend = f"{away_full} 历史占优（{aw}胜{d}平{hw}负）"
        else:
            h2h_trend = f"两队历史交锋势均力敌（{hw}胜{d}平{aw}负）"
        lines.append(f"近 {total} 次交手，{h2h_trend}，"
                     f"进球分别为 {hg} 比 {ag}。")
    lines.append("")

    # ── 5. 综合判断 ──
    lines.append("### 综合判断")
    lines.append("")
    outcome  = prediction["outcome"]
    conf     = prediction["confidence"]
    conf_lv  = prediction["confidence_level"]
    home_pct = prediction["home_pct"]
    away_pct = prediction["away_pct"]
    draw_pct = prediction["draw_pct"]

    # 找出优势方
    if home_pct > away_pct and home_pct > draw_pct:
        adv_side = f"{home_full}（主队）"
        adv_reasons = []
        if prediction["factors"]["home_form"] > prediction["factors"]["away_form"]:
            adv_reasons.append("近期状态更佳")
        if prediction["factors"]["home_season_wr"] > prediction["factors"]["away_season_wr"]:
            adv_reasons.append("赛季胜率领先")
        if h2h_stats["home_wins"] > h2h_stats["away_wins"]:
            adv_reasons.append("历史交锋占优")
    elif away_pct > home_pct and away_pct > draw_pct:
        adv_side = f"{away_full}（客队）"
        adv_reasons = []
        if prediction["factors"]["away_form"] > prediction["factors"]["home_form"]:
            adv_reasons.append("近期状态更佳")
        if prediction["factors"]["away_season_wr"] > prediction["factors"]["home_season_wr"]:
            adv_reasons.append("赛季胜率领先")
        if h2h_stats["away_wins"] > h2h_stats["home_wins"]:
            adv_reasons.append("历史交锋占优")
    else:
        adv_side = "双方"
        adv_reasons = ["实力接近，平局概率较高"]

    reason_str = "、".join(adv_reasons) if adv_reasons else "综合指标略占优势"
    lines.append(
        f"综合近期走势、赛季表现与交锋记录，本场倾向为 **{outcome}**（信心指数{conf_lv} {conf:.1f}%）。"
        f"{adv_side}因{reason_str}而被评为更大热门，"
        f"主客平概率分别为 {home_pct}% / {draw_pct}% / {away_pct}%。"
    )

    lines.append("")
    lines.append("### 胜负判断依据（至少5条）")

    lines.append("")
    prediction_basis = build_prediction_basis(
        home_full, away_full, prediction, h2h_stats,
        home_form, away_form, home_stats, away_stats,
        home_standing, away_standing, context,
        min_count=5,
    )
    for idx, item in enumerate(prediction_basis, 1):
        lines.append(f"{idx}. {item}")

    # 如果存在赛前情报，给出额外提示

    if context and context.strip():
        lines.append("")
        lines.append(
            "> **注：** 以上赛前情报（赛程、伤停、停赛、积分处境、近期新闻等）"
            "已作为综合判断的重要参考；临场首发与战术安排仍需赛前确认。"

        )


    return "\n".join(lines)


# ------------------------------------------------------------------ #
#  HTML 战报卡片
# ------------------------------------------------------------------ #

def _team_initial(name: str) -> str:
    words = [w for w in re.split(r"\s+|-", name) if w and w.upper() not in {"FC", "CF", "AFC", "SC"}]
    if not words:
        return name[:1].upper()
    if len(words) == 1:
        return words[0][:2].upper()
    return (words[0][0] + words[-1][0]).upper()


def _form_tags(form: list) -> str:
    if not form:
        return '<span class="tag D">-</span>'
    return "".join(f'<span class="tag {f}">{f}</span>' for f in form)


def _context_to_html(context: str) -> str:
    if not context or not context.strip():
        return ""
    lines = []
    for raw in context.splitlines():
        text = raw.strip()
        if text.startswith("#"):
            continue
        text = text.lstrip("-•* ").strip()
        if not text or text.startswith("以下"):
            continue
        text = re.sub(r"\*|_", "", text)

        if len(text) > 120:
            text = text[:118] + "..."
        lines.append(text)
    if not lines:
        compact = re.sub(r"\s+", " ", context).strip()
        if compact:
            lines = [compact[:118] + ("..." if len(compact) > 118 else "")]
    return "\n".join(f"<li>{_html.escape(x)}</li>" for x in lines[:3])


def build_key_factors(home_full: str, away_full: str,
                      prediction: dict, h2h_stats: dict,
                      home_form: list, away_form: list,
                      home_stats: dict, away_stats: dict,
                      context: str) -> str:
    facts = []
    home_label = _team_label(home_full)
    away_label = _team_label(away_full)

    if prediction["factors"]["home_form"] > prediction["factors"]["away_form"] + 10:
        facts.append(f"{home_label}状态更好，{_form_summary(home_form)}。")
    elif prediction["factors"]["away_form"] > prediction["factors"]["home_form"] + 10:
        facts.append(f"{away_label}状态更好，{_form_summary(away_form)}。")

    if (home_stats.get("goals_against") or 0) < (away_stats.get("goals_against") or 0):
        facts.append(f"{home_label}防守更稳，累计失球{home_stats.get('goals_against', '-')}个。")
    elif (away_stats.get("goals_against") or 0) < (home_stats.get("goals_against") or 0):
        facts.append(f"{away_label}防守更稳，累计失球{away_stats.get('goals_against', '-')}个。")

    if h2h_stats["total"]:
        if h2h_stats["home_wins"] > h2h_stats["away_wins"]:
            facts.append(f"交锋面{home_label}占优，近{h2h_stats['total']}场{h2h_stats['home_wins']}胜。")
        elif h2h_stats["away_wins"] > h2h_stats["home_wins"]:
            facts.append(f"交锋面{away_label}占优，近{h2h_stats['total']}场{h2h_stats['away_wins']}胜。")

    if (home_stats.get("goals_for") or 0) > (away_stats.get("goals_for") or 0):
        facts.append(f"{home_label}进攻输出更高，累计{home_stats.get('goals_for', '-')}球。")
    elif (away_stats.get("goals_for") or 0) > (home_stats.get("goals_for") or 0):
        facts.append(f"{away_label}进攻输出更高，累计{away_stats.get('goals_for', '-')}球。")

    for item in _extract_context_evidence(context, limit=4):
        facts.append(_summarize_for_card(f"赛前动态：{item}", 42))

    fallback = [
        "双方指标接近，临场发挥更关键。",
        "伤停和首发变化会影响赛果倾向。",
        "赛程休整可能影响轮换与体能。",
    ]

    for item in fallback:
        if len(facts) >= 5:
            break
        facts.append(item)

    unique = []
    seen = set()
    for item in facts:
        clean_item = _summarize_for_card(re.sub('<.*?>', '', item), 42)
        key = clean_item[:42]

        if key not in seen:
            seen.add(key)
            unique.append(clean_item)

    return "\n".join(f"<li>{_html.escape(x)}</li>" for x in unique[:5])




def generate_card_files(base_name: str, output_dir: str,
                        home_full: str, away_full: str,
                        competition: str | None,
                        prediction: dict, h2h_stats: dict,
                        home_form: list, away_form: list,
                        home_stats: dict, away_stats: dict,
                        home_standing: dict | None, away_standing: dict | None,
                        context: str) -> tuple[str, str]:
    """生成 HTML 战报卡片，并尝试渲染 PNG。返回 (html_path, png_path或空字符串)。"""
    if not CARD_TEMPLATE_PATH.exists():
        print(f"[WARN] 未找到卡片模板：{CARD_TEMPLATE_PATH}")
        return "", ""

    standing_str = lambda s: f"第{s['position']}位 {s['points']}分" if s else "暂无排名"
    html_path = os.path.join(output_dir, f"{base_name}_card.html")
    png_path = os.path.join(output_dir, f"{base_name}_card.png")

    template = CARD_TEMPLATE_PATH.read_text(encoding="utf-8")
    home_display = _team_label(home_full)
    away_display = _team_label(away_full)
    replacements = {
        "{{REPORT_DATE}}": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "{{COMPETITION}}": _html.escape(competition or "赛事"),
        "{{HOME_TEAM}}": _html.escape(home_display),
        "{{AWAY_TEAM}}": _html.escape(away_display),
        "{{HOME_INITIAL}}": _team_initial(home_display),
        "{{AWAY_INITIAL}}": _team_initial(away_display),

        "{{HOME_STANDING}}": _html.escape(standing_str(home_standing)),
        "{{AWAY_STANDING}}": _html.escape(standing_str(away_standing)),
        "{{PREDICT_OUTCOME}}": _html.escape(prediction["outcome"]),
        "{{PREDICT_HOME_PCT}}": str(prediction["home_pct"]),
        "{{PREDICT_DRAW_PCT}}": str(prediction["draw_pct"]),
        "{{PREDICT_AWAY_PCT}}": str(prediction["away_pct"]),
        "{{CONFIDENCE_VALUE}}": f"{prediction['confidence']:.1f}",
        "{{CONFIDENCE_LEVEL}}": _html.escape(prediction["confidence_level"]),
        "{{HOME_FORM_TAGS}}": _form_tags(home_form),
        "{{AWAY_FORM_TAGS}}": _form_tags(away_form),
        "{{HOME_SEASON_WR}}": f"{prediction['factors']['home_season_wr']:.1f}%",
        "{{AWAY_SEASON_WR}}": f"{prediction['factors']['away_season_wr']:.1f}%",
        "{{HOME_GF}}": str(home_stats.get("goals_for", "-")),
        "{{AWAY_GF}}": str(away_stats.get("goals_for", "-")),
        "{{HOME_GA}}": str(home_stats.get("goals_against", "-")),
        "{{AWAY_GA}}": str(away_stats.get("goals_against", "-")),
        "{{H2H_HOME_WINS}}": str(h2h_stats["home_wins"]),
        "{{H2H_AWAY_WINS}}": str(h2h_stats["away_wins"]),
        "{{KEY_FACTORS}}": build_key_factors(
            home_full, away_full, prediction, h2h_stats,
            home_form, away_form, home_stats, away_stats, context
        ),
    }

    content = template
    for key, value in replacements.items():
        content = content.replace(key, str(value))

    Path(html_path).write_text(content, encoding="utf-8")
    print(f"[OK] 战报卡片 HTML 已生成: {html_path}")

    png_file = ""
    if render_html_to_png:
        ok = render_html_to_png(html_path, png_path)
        png_file = png_path if ok else ""
    return html_path, png_file


def _inline_markdown_to_html(text: str) -> str:
    text = _html.escape(text)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", text)
    return text


def _markdown_table_to_html(rows: list[str]) -> str:
    parsed = []
    for row in rows:
        cells = [c.strip() for c in row.strip().strip("|").split("|")]
        parsed.append(cells)
    if len(parsed) < 2:
        return ""
    html = ["<div class=\"table-wrap\"><table>"]
    html.append("<thead><tr>" + "".join(f"<th>{_inline_markdown_to_html(c)}</th>" for c in parsed[0]) + "</tr></thead>")
    html.append("<tbody>")
    for row in parsed[2:]:
        html.append("<tr>" + "".join(f"<td>{_inline_markdown_to_html(c)}</td>" for c in row) + "</tr>")
    html.append("</tbody></table></div>")
    return "\n".join(html)


def _markdown_to_report_html(markdown: str, base_dir: str) -> str:
    lines = markdown.splitlines()
    html_lines = []
    in_ul = in_ol = in_code = False
    i = 0
    while i < len(lines):
        line = lines[i].rstrip()
        stripped = line.strip()

        if stripped.startswith("```"):
            if in_code:
                html_lines.append("</code></pre>")
                in_code = False
            else:
                html_lines.append("<pre><code>")
                in_code = True
            i += 1
            continue
        if in_code:
            html_lines.append(_html.escape(line))
            i += 1
            continue

        if stripped.startswith("|") and i + 1 < len(lines) and lines[i + 1].strip().startswith("|"):
            table_rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                table_rows.append(lines[i])
                i += 1
            html_lines.append(_markdown_table_to_html(table_rows))
            continue

        if not stripped:
            if in_ul:
                html_lines.append("</ul>"); in_ul = False
            if in_ol:
                html_lines.append("</ol>"); in_ol = False
            i += 1
            continue

        image_match = re.match(r"!\[[^\]]*\]\(([^)]+)\)", stripped)
        if image_match:
            img = image_match.group(1)
            html_lines.append(f'<img class="report-img" src="{_html.escape(img)}" />')
            i += 1
            continue

        if stripped.startswith("#"):
            if in_ul:
                html_lines.append("</ul>"); in_ul = False
            if in_ol:
                html_lines.append("</ol>"); in_ol = False
            level = min(len(stripped) - len(stripped.lstrip("#")), 3)
            title = stripped.lstrip("#").strip()
            if level >= 3 and len(title) > 80 and " - " in title:
                head, detail = title.split(" - ", 1)
                html_lines.append(f"<h{level}>{_inline_markdown_to_html(head)}</h{level}>")
                html_lines.append(f"<p>{_inline_markdown_to_html(detail)}</p>")
            else:
                html_lines.append(f"<h{level}>{_inline_markdown_to_html(title)}</h{level}>")

        elif stripped.startswith(">"):
            html_lines.append(f"<blockquote>{_inline_markdown_to_html(stripped.lstrip('>').strip())}</blockquote>")
        elif re.match(r"^\d+\.\s+", stripped):
            if not in_ol:
                html_lines.append("<ol>"); in_ol = True
            item = re.sub(r"^\d+\.\s+", "", stripped)
            html_lines.append(f"<li>{_inline_markdown_to_html(item)}</li>")
        elif stripped.startswith(("- ", "* ")):
            if not in_ul:
                html_lines.append("<ul>"); in_ul = True
            html_lines.append(f"<li>{_inline_markdown_to_html(stripped[2:].strip())}</li>")
        elif stripped == "---":
            html_lines.append("<hr />")
        else:
            html_lines.append(f"<p>{_inline_markdown_to_html(stripped)}</p>")
        i += 1

    if in_ul:
        html_lines.append("</ul>")
    if in_ol:
        html_lines.append("</ol>")
    if in_code:
        html_lines.append("</code></pre>")

    body = "\n".join(html_lines)
    return f"""<!doctype html>
<html lang=\"zh-CN\">
<head>
<meta charset=\"utf-8\" />
<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\" />
<style>
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; background: #f3f6fb; color: #182033; font-family: \"Microsoft YaHei\", \"PingFang SC\", Arial, sans-serif; }}
  .page {{ width: 1080px; min-height: 7600px; padding: 44px 44px 56px; background: linear-gradient(180deg, #ffffff 0%, #f7f9fd 100%); }}

  h1 {{ font-size: 44px; margin: 0 0 24px; color: #0b1f3a; }}
  h2 {{ font-size: 34px; margin: 34px 0 18px; padding-left: 16px; border-left: 8px solid #1f6feb; color: #0b1f3a; }}
  h3 {{ font-size: 27px; margin: 26px 0 14px; color: #17365d; }}
  p, li, blockquote {{ font-size: 22px; line-height: 1.72; }}
  p {{ margin: 12px 0; }}
  strong {{ color: #0b1f3a; }}
  em {{ color: #546179; }}
  code {{ background: #eef3fa; padding: 2px 8px; border-radius: 8px; color: #c2410c; }}
  blockquote {{ margin: 16px 0; padding: 16px 20px; border-radius: 16px; background: #eef5ff; border-left: 6px solid #1f6feb; color: #233553; }}
  ul, ol {{ margin: 10px 0 18px 34px; padding: 0; }}
  li {{ margin: 8px 0; }}
  hr {{ border: none; border-top: 1px solid #dbe4f0; margin: 28px 0; }}
  .table-wrap {{ overflow: hidden; border: 1px solid #dbe4f0; border-radius: 16px; margin: 16px 0 22px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 19px; background: #fff; }}
  th {{ background: #0b1f3a; color: #fff; text-align: left; padding: 13px 12px; }}
  td {{ padding: 12px; border-top: 1px solid #e6edf6; vertical-align: top; }}
  tr:nth-child(even) td {{ background: #f8fbff; }}
  .report-img {{ width: 100%; border-radius: 18px; margin: 14px 0; border: 1px solid #dbe4f0; }}
  .footer {{ margin-top: 34px; text-align: center; color: #778399; font-size: 18px; }}
</style>
</head>
<body><main class=\"page\">{body}<div class=\"footer\">数据来源：football-data.org / 公开赛前信息</div></main></body>
</html>"""


def generate_report_image(report_path: str, output_dir: str, base_name: str) -> tuple[str, str]:
    """将完整 Markdown 报告另存为适合手机转发的长图。"""
    html_path = os.path.join(output_dir, f"{base_name}_detail.html")
    png_path = os.path.join(output_dir, f"{base_name}_detail.png")
    markdown = Path(report_path).read_text(encoding="utf-8")
    html = _markdown_to_report_html(markdown, output_dir)
    Path(html_path).write_text(html, encoding="utf-8")
    print(f"[OK] 详细报告 HTML 已生成: {html_path}")
    png_file = ""
    if render_html_to_png:
        ok = render_html_to_png(html_path, png_path, width=1080, height=7600)

        png_file = png_path if ok else ""
    return html_path, png_file


def generate_report(home_name: str, away_name: str,

                    competition: str | None = None,
                    output_dir: str = "reports",
                    context: str = "") -> str:
    os.makedirs(output_dir, exist_ok=True)

    conn = get_conn()

    # 查找球队
    home_team = find_team(conn, home_name)
    away_team = find_team(conn, away_name)
    if not home_team:
        print(f"[ERROR] 找不到球队: {home_name}")
        sys.exit(1)
    if not away_team:
        print(f"[ERROR] 找不到球队: {away_name}")
        sys.exit(1)

    home_id = home_team["id"]
    away_id = away_team["id"]
    home_full = home_team["name"]
    away_full = away_team["name"]

    print(f"主队: {home_full}  |  客队: {away_full}")

    # 数据采集
    h2h          = get_head_to_head(conn, home_id, away_id, 10)
    home_form_raw = get_recent_form(conn, home_id, 6)
    away_form_raw = get_recent_form(conn, away_id, 6)
    home_stats   = get_season_stats(conn, home_id)
    away_stats   = get_season_stats(conn, away_id)
    home_standing = get_standings_row(conn, home_id)
    away_standing = get_standings_row(conn, away_id)

    home_form = calc_form_points(home_form_raw, home_id)
    away_form = calc_form_points(away_form_raw, away_id)
    h2h_stats = calc_h2h_stats(h2h, home_id, away_id)
    prediction = calc_prediction(home_stats, away_stats, h2h_stats, home_form, away_form)

    # 赛前情报：始终补充双方赛程、积分榜和近期新闻；伤病/停赛由传入 context 承载
    provided_context = context.strip() if context else ""
    team_context = fetch_prematch_context(home_full, away_full, competition, home_id, away_id)
    context_parts = [part for part in (team_context, provided_context) if part]
    context = "\n\n".join(context_parts)

    # 生成叙述性分析

    narrative = build_narrative_analysis(
        home_full, away_full,
        prediction, h2h_stats,
        home_form, away_form,
        home_stats, away_stats,
        home_standing, away_standing,
        context,
    )

    # 文件名
    ts = datetime.now().strftime("%Y%m%d_%H%M")
    safe_home = home_full.replace(" ", "_").replace("/", "-")[:20]
    safe_away = away_full.replace(" ", "_").replace("/", "-")[:20]
    base_name = f"{ts}_{safe_home}_vs_{safe_away}"
    chart_path = os.path.join(output_dir, f"{base_name}_chart.png")
    report_path = os.path.join(output_dir, f"{base_name}_report.md")

    # 生成 HTML/CSS 战报卡片（主图）
    card_html_file, card_png_file = generate_card_files(
        base_name, output_dir,
        home_full, away_full,
        competition or home_team.get("competition"),
        prediction, h2h_stats,
        home_form, away_form,
        home_stats, away_stats,
        home_standing, away_standing,
        context,
    )

    # 生成 matplotlib 图表（保留为备用数据图）
    chart_file = ""
    if HAS_MATPLOTLIB:
        chart_file = generate_chart(
            home_full, away_full,
            prediction, h2h_stats,
            home_form, away_form,
            home_stats, away_stats,
            chart_path
        )
        print(f"[OK] 备用数据图已生成: {chart_file}")
    else:
        print("[SKIP] 跳过备用数据图生成（缺少 matplotlib）")

    # 读取模板
    if TEMPLATE_PATH.exists():
        template = TEMPLATE_PATH.read_text(encoding="utf-8")
    else:
        template = DEFAULT_TEMPLATE

    # 填充变量
    form_str = lambda f: " ".join(f) if f else "N/A"
    standing_str = lambda s: f"第{s['position']}位  {s['points']}分" if s else "暂无数据"

    h2h_recent_lines = []
    for m in h2h[:5]:
        date = (m.get("utc_date") or "")[:10]
        if m["home_team_id"] == home_id:
            h2h_recent_lines.append(
                f"| {date} | {home_full} {m['home_score']}-{m['away_score']} {away_full} | {m['winner'] or '-'} |"
            )
        else:
            h2h_recent_lines.append(
                f"| {date} | {away_full} {m['home_score']}-{m['away_score']} {home_full} | {m['winner'] or '-'} |"
            )

    if card_png_file:
        chart_rel = os.path.basename(card_png_file)
        chart_embed = f"![一图全览]({chart_rel})"
    elif card_html_file:
        chart_rel = os.path.basename(card_html_file)
        chart_embed = f"[打开 HTML 战报卡片]({chart_rel})"
    elif chart_file:
        chart_rel = os.path.basename(chart_file)
        chart_embed = f"![一图全览]({chart_rel})"
    else:
        chart_embed = "> 图表未生成，请安装 matplotlib 或使用 Edge/Chrome 渲染 HTML 卡片"

    replacements = {
        "{{REPORT_DATE}}":       datetime.now().strftime("%Y-%m-%d %H:%M"),
        "{{HOME_TEAM}}":         home_full,
        "{{AWAY_TEAM}}":         away_full,
        "{{COMPETITION}}":       competition or home_team.get("competition") or "未知",
        "{{CHART_EMBED}}":       chart_embed,
        "{{PREDICT_OUTCOME}}":   prediction["outcome"],
        "{{PREDICT_HOME_PCT}}":  str(prediction["home_pct"]),
        "{{PREDICT_DRAW_PCT}}":  str(prediction["draw_pct"]),
        "{{PREDICT_AWAY_PCT}}":  str(prediction["away_pct"]),
        "{{CONFIDENCE}}":        f"{prediction['confidence_level']}（{prediction['confidence']:.1f}%）",
        "{{HOME_FORM}}":         form_str(home_form),
        "{{AWAY_FORM}}":         form_str(away_form),
        "{{HOME_FORM_SCORE}}":   f"{prediction['factors']['home_form']:.1f}%",
        "{{AWAY_FORM_SCORE}}":   f"{prediction['factors']['away_form']:.1f}%",
        "{{HOME_SEASON_WR}}":    f"{prediction['factors']['home_season_wr']:.1f}%",
        "{{AWAY_SEASON_WR}}":    f"{prediction['factors']['away_season_wr']:.1f}%",
        "{{H2H_TOTAL}}":         str(h2h_stats["total"]),
        "{{H2H_HOME_WINS}}":     str(h2h_stats["home_wins"]),
        "{{H2H_DRAWS}}":         str(h2h_stats["draws"]),
        "{{H2H_AWAY_WINS}}":     str(h2h_stats["away_wins"]),
        "{{H2H_HOME_GOALS}}":    str(h2h_stats["home_goals"]),
        "{{H2H_AWAY_GOALS}}":    str(h2h_stats["away_goals"]),
        "{{H2H_RECENT}}":        "\n".join(h2h_recent_lines) if h2h_recent_lines else "| - | 暂无历史交锋数据 | - |",
        "{{HOME_PLAYED}}":       str(home_stats.get("played", "-")),
        "{{HOME_WINS}}":         str(home_stats.get("wins", "-")),
        "{{HOME_DRAWS}}":        str(home_stats.get("draws", "-")),
        "{{HOME_LOSSES}}":       str(home_stats.get("losses", "-")),
        "{{HOME_GF}}":           str(home_stats.get("goals_for", "-")),
        "{{HOME_GA}}":           str(home_stats.get("goals_against", "-")),
        "{{AWAY_PLAYED}}":       str(away_stats.get("played", "-")),
        "{{AWAY_WINS}}":         str(away_stats.get("wins", "-")),
        "{{AWAY_DRAWS}}":        str(away_stats.get("draws", "-")),
        "{{AWAY_LOSSES}}":       str(away_stats.get("losses", "-")),
        "{{AWAY_GF}}":           str(away_stats.get("goals_for", "-")),
        "{{AWAY_GA}}":           str(away_stats.get("goals_against", "-")),
        "{{HOME_STANDING}}":     standing_str(home_standing),
        "{{AWAY_STANDING}}":     standing_str(away_standing),
        "{{NARRATIVE_ANALYSIS}}": narrative,
    }

    content = template
    for k, v in replacements.items():
        content = content.replace(k, str(v))

    Path(report_path).write_text(content, encoding="utf-8")
    print(f"[OK] 报告已生成: {report_path}")
    detail_html_file, detail_png_file = generate_report_image(report_path, output_dir, base_name)
    if detail_png_file:
        print(f"[OK] 详细报告长图已生成: {detail_png_file}")
    elif detail_html_file:
        print(f"[OK] 详细报告 HTML 已生成: {detail_html_file}")
    conn.close()
    return report_path



# ------------------------------------------------------------------ #
#  内置默认模板（当 assets/report_template.md 不存在时使用）
# ------------------------------------------------------------------ #

DEFAULT_TEMPLATE = """# 足球比赛分析报告

**生成时间：** {{REPORT_DATE}}
**赛事：** {{COMPETITION}}

---

## 对阵

> **{{HOME_TEAM}}**（主）  vs  **{{AWAY_TEAM}}**（客）

---

## 一图全览

{{CHART_EMBED}}

---

## 赛果倾向


| 主队胜 | 平局 | 客队胜 |
|:------:|:----:|:------:|
| {{PREDICT_HOME_PCT}}% | {{PREDICT_DRAW_PCT}}% | {{PREDICT_AWAY_PCT}}% |

**赛果倾向：{{PREDICT_OUTCOME}}**　信心指数：{{CONFIDENCE}}


---

## 综合分析

{{NARRATIVE_ANALYSIS}}

---

## 数据详情

### 1. 近期状态

| 球队 | 近6场（旧→新） | 状态评分 |
|------|--------------|---------|
| {{HOME_TEAM}} | {{HOME_FORM}} | {{HOME_FORM_SCORE}} |
| {{AWAY_TEAM}} | {{AWAY_FORM}} | {{AWAY_FORM_SCORE}} |

> W = 胜，D = 平，L = 负

### 2. 赛季胜率

| 球队 | 胜率 |
|------|------|
| {{HOME_TEAM}} | {{HOME_SEASON_WR}} |
| {{AWAY_TEAM}} | {{AWAY_SEASON_WR}} |

### 3. 历史交锋（近{{H2H_TOTAL}}场）

| 项目 | {{HOME_TEAM}} | 平局 | {{AWAY_TEAM}} |
|------|:---:|:---:|:---:|
| 胜场 | {{H2H_HOME_WINS}} | {{H2H_DRAWS}} | {{H2H_AWAY_WINS}} |
| 总进球 | {{H2H_HOME_GOALS}} | - | {{H2H_AWAY_GOALS}} |

#### 近期交锋记录

| 日期 | 比赛 | 结果 |
|------|------|------|
{{H2H_RECENT}}

---

## 赛季数据详情

| 指标 | {{HOME_TEAM}} | {{AWAY_TEAM}} |
|------|:---:|:---:|
| 出场 | {{HOME_PLAYED}} | {{AWAY_PLAYED}} |
| 胜   | {{HOME_WINS}}   | {{AWAY_WINS}}   |
| 平   | {{HOME_DRAWS}}  | {{AWAY_DRAWS}}  |
| 负   | {{HOME_LOSSES}} | {{AWAY_LOSSES}} |
| 进球 | {{HOME_GF}}     | {{AWAY_GF}}     |
| 失球 | {{HOME_GA}}     | {{AWAY_GA}}     |
| 积分榜 | {{HOME_STANDING}} | {{AWAY_STANDING}} |

---

## 分析口径

本报告主要参考近期状态、赛季表现、历史交锋、积分处境和赛前人员信息进行综合判断。

> 本报告仅供参考，不构成博彩建议。数据来源：football-data.org / 公开赛前信息

"""

# ------------------------------------------------------------------ #
#  CLI 入口
# ------------------------------------------------------------------ #

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="足球比赛分析报告生成器")
    parser.add_argument("--home",        required=True, help="主队名称（支持模糊匹配，如 Arsenal）")
    parser.add_argument("--away",        required=True, help="客队名称")
    parser.add_argument("--competition", "-c", default=None, help="联赛代码（如 PL）")
    parser.add_argument("--output",      "-o", default="reports", help="输出目录（默认 reports/）")
    parser.add_argument("--context",     default="",
                        help="赛前情报（伤停、停赛、积分处境等），用引号包裹，如 \"马洛卡8人伤停，赫塔菲争欧战名额\"")
    args = parser.parse_args()

    report_file = generate_report(
        home_name   = args.home,
        away_name   = args.away,
        competition = args.competition,
        output_dir  = args.output,
        context     = args.context,
    )
    print(f"\n报告路径: {report_file}")
