LABELS = {
    "pt": {
        "last_match": "🏟️ Último jogo:",
        "next_match": "📅 Próxima partida:",
        "round": "🔁 Rodada:",
        "kickoff": "⏰ Horário do jogo:",
        "broadcasts": "📺 Transmissão:",
        "competition": "🏆 Campeonato:",
        "standings": "📊 Posição:",
        "news": "📰 Últimas notícias:",
        "no_news": "• Sem notícias recentes",
        "no_broadcasts": "• Indisponível",
    },
    "en": {
        "last_match": "🏟️ Last match:",
        "next_match": "📅 Next match:",
        "round": "🔁 Round:",
        "kickoff": "⏰ Kickoff:",
        "broadcasts": "📺 Broadcast:",
        "competition": "🏆 Competition:",
        "standings": "📊 Standing:",
        "news": "📰 Recent news:",
        "no_news": "• No recent news",
        "no_broadcasts": "• Unavailable",
    },
}

FOOTERS = {
    "pt": "**Esta skill ainda está em fase beta de desenvolvimento e pode apresentar erros. Verifique as atualizações.**\nVersão atual: `{version}`",
    "en": "**This skill is still in beta development and may have errors. Check for updates.**\nCurrent version: `{version}`",
}


def format_team(team, matches, standings, news, locale="pt", version="unknown"):
    labels = LABELS.get(locale, LABELS["pt"])
    footer = FOOTERS.get(locale, FOOTERS["pt"]).format(version=version)
    return f"""⚽ {team['name']}

{labels['last_match']}
{matches['last']}

{labels['next_match']}
{matches['next']}

{labels['kickoff']}
{matches.get('next_time', 'N/A')}

{labels['round']}
{format_round(matches.get('next_round'), matches.get('competition_type'), locale=locale)}

{labels['broadcasts']}
{format_broadcasts(matches.get('broadcasts', []), locale=locale)}

{labels['competition']}
{matches['competition']}

{labels['standings']}
{standings}

{labels['news']}
{format_news(news, locale=locale)}

{footer}
"""


def format_news(news, locale="pt"):
    labels = LABELS.get(locale, LABELS["pt"])

    if not news:
        return labels["no_news"]

    lines = []
    for idx, n in enumerate(news):
        lines.append(f"• **{n['title']}**")
        summary = (n.get("summary") or "").strip()
        if summary:
            lines.append(f"  **Resumo:** {summary}")
        if idx < len(news) - 1:
            lines.append("")

    return "\n".join(lines)


def format_broadcasts(broadcasts, locale="pt"):
    labels = LABELS.get(locale, LABELS["pt"])

    if not broadcasts:
        return labels["no_broadcasts"]

    return "\n".join(f"• {item}" for item in broadcasts)


def format_round(round_number, competition_type, locale="pt"):
    if competition_type != "LEAGUE" or round_number in (None, ""):
        return "N/A"

    if locale == "en":
        return f"Round {round_number}"

    return f"Rodada {round_number}"
