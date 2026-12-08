"""Configuration et constantes métier 100 % ANJ pour ValEdge FR."""
from __future__ import annotations

import os
from pathlib import Path

ANJ_BOOKMAKERS: dict[str, dict[str, str]] = {
    "pmu": {"name": "PMU", "color": "#16a34a", "home_url": "https://www.pmu.fr/sport/"},
    "betclic": {"name": "Betclic", "color": "#dc2626", "home_url": "https://www.betclic.fr/"},
    "unibet_psel": {
        "name": "Unibet / Parions Sport",
        "color": "#10b981",
        "home_url": "https://www.unibet.fr/sport",
        "secondary_name": "Parions Sport En Ligne",
        "secondary_url": "https://www.enligne.parionssport.fdj.fr/",
    },
    "winamax": {"name": "Winamax", "color": "#ef4444", "home_url": "https://www.winamax.fr/paris-sportifs"},
    "netbet": {"name": "NetBet", "color": "#eab308", "home_url": "https://www.netbet.fr/"},
    "vbet": {"name": "Vbet", "color": "#ec4899", "home_url": "https://www.vbet.fr/"},
    "olybet": {"name": "OlyBet", "color": "#8b5cf6", "home_url": "https://www.olybet.fr/sportsbook/pre-match/match"},
}

SHARP_SOURCES: tuple[str, ...] = ("pinnacle", "matchbook", "smarkets", "polymarket")

SPORTS_LABELS: dict[str, str] = {
    "football": "Football",
    "tennis": "Tennis",
    "basket": "Basketball",
    "hockey": "Hockey sur glace",
    "rugby": "Rugby à XV",
    "handball": "Handball",
    "volley": "Volleyball",
    "football_americain": "Football US",
    "baseball": "Baseball",
}

MARKETS_LABELS: dict[str, str] = {
    "RESULTAT_1N2": "Résultat 1N2",
    "VAINQUEUR": "Vainqueur",
    "TOTAL": "Total (Plus / Moins)",
    "TOTAL_DOM": "Total Domicile",
    "TOTAL_EXT": "Total Extérieur",
    "HANDICAP": "Handicap",
    "BOTH_TEAMS_TO_SCORE": "Les 2 équipes marquent",
    "DRAW_NO_BET": "Remboursé si nul (DNB)",
    "DOUBLE_CHANCE": "Double Chance",
    "JEUX_TOTAL": "Total de jeux",
    "JEUX_HANDICAP": "Handicap de jeux",
    "SETS_TOTAL": "Total de sets",
    "SETS_HANDICAP": "Handicap de sets",
    "POINTS_TOTAL": "Total de points",
    "POINTS_HANDICAP": "Handicap de points",
}

# Seuils calibrés (issus de l'audit empirique cotes-value)
DEFAULT_BANKROLL: float = 1000.0
DEFAULT_KELLY_FRACTION: float = 0.125  # Kelly 1/8
MAX_STAKE_PCT_TICKET: float = 0.05     # 5 % max par ticket
MAX_STAKE_PCT_MATCH: float = 0.05      # 5 % max cumulé par match
MIN_STAKE_PCT_JOUER: float = 0.004     # 0.4 % min (4 € pour 1 000 €)

MIN_RAW_EDGE_JOUER: float = 0.035      # +3.5 % brut mini
MIN_RAW_EDGE_BETCLIC_SOLO: float = 0.06  # +6 % sur Betclic si 1 seule source sharp
MIN_RAW_EDGE_SURVEILLER: float = 0.025
MIN_ODDS_JOUER: float = 1.25
MAX_ODDS_JOUER: float = 6.0
MAX_ODDS_SURVEILLER: float = 8.0

PINNACLE_FRESH_SNIPER_S: int = 90
SHARP_MAX_AGE_SURVEILLER_S: int = 300
CLOSING_FROZEN_WINDOW_S: int = 20 * 60
PLAYABLE_CHECK_MIN_S: int = 180

# Garde Anti-Steam
STEAM_SELF_RISE_PCT: float = 0.015     # +1.5 % sur 10 min chez le même book
STEAM_SELF_WINDOW_S: int = 10 * 60
STEAM_CROSS_BOOKS_MIN: int = 2         # >= 2 autres books ANJ montent sur 15 min
STEAM_CROSS_WINDOW_S: int = 15 * 60

SCAN_INTERVAL_S: int = int(os.environ.get("VALEDGE_SCAN_INTERVAL", "75") or "75")
HORIZON_HOURS: float = float(os.environ.get("VALEDGE_HORIZON_HOURS", "72") or "72")


def get_data_dir() -> Path:
    env_dir = os.environ.get("VALEDGE_DATA_DIR", "").strip()
    if env_dir:
        p = Path(env_dir)
        p.mkdir(parents=True, exist_ok=True)
        return p
    railway_vol = Path("/data")
    if railway_vol.exists() and os.access(railway_vol, os.W_OK):
        return railway_vol
    local = Path.cwd() / "data"
    local.mkdir(parents=True, exist_ok=True)
    return local
