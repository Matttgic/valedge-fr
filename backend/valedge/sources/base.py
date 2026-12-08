"""Utilitaires partagés pour tous les collecteurs : liens ANJ directs, filtrage et parsing sûr."""
from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

from valedge.models import BookQuote, SharpQuote

_EXCLUDED_RE = re.compile(
    r"corner|carton|\bcards?\b|booking|pair\s*/\s*impair|impair\s*/\s*pair|"
    r"odd\s*/\s*even|even\s*/\s*odd|buteur|\bscorer\b|\bjoueur\b|\bplayer\b|"
    r"premier\s+but|first\s+goal|last\s+team|race\s+to|prochain\s+but|"
    r"\b\d{1,2}\s*:\s*\d{2}\s*-\s*\d{1,2}\s*:\s*\d{2}\b|"
    r"\b\d{1,2}\s*(?:e|eme|ème|st|nd|rd|th)?\s*-\s*\d{1,2}\s*(?:e|eme|ème|st|nd|rd|th)?\s*min|"
    r"intervalles?|first\s+\d+\s+min|\d+\s+premi[eè]res?\s+min|"
    r"p[eé]nalt(?:y|ies)|tirs?(?:\s+cadr[eé]s?)?|\bshots?\b|\bfautes?\b|\bfouls?\b|"
    r"hors[- ]?jeu|offside|coups?\s+francs?|free\s+kick|throw[- ]?in|"
    r"arr[eê]ts?\b|\bsaves?\b|\baces?\b|double\s+fautes?|double\s+faults?|"
    r"tie[- ]?break|tirs?\s+au\s+but|penalty\s+shootout|"
    r"contre\s+son\s+camp|own\s+goal|poteau|woodwork|rempla[cç]ant|substitut|"
    r"rebonds?|rebounds?|assists?|passes?\s+d[eé]cisives?|3[- ]?points?|three[- ]?points?|power\s+play|"
    r"balles?\s+de\s+break|break\s+points?|jeux?\s+de\s+service|service\s+games?|"
    r"double\s+chance|mi-temps\s*/\s*fin|half\s*time\s*/\s*full\s*time|ht\s*/\s*ft",
    re.I,
)

_BETCLIC_SPORTS: dict[str, str] = {
    "football": "football-sfootball",
    "tennis": "tennis-stennis",
    "basket": "basket-ball-sbasketball",
    "hockey": "hockey-sur-glace-sice_hockey",
    "handball": "handball-shandball",
    "volley": "volley-ball-svolleyball",
    "rugby": "rugby-a-xv-srugby_union",
    "football_americain": "football-americain-samerican_football",
    "baseball": "baseball-sbaseball",
}

_OLYBET_SPORTS: dict[str, str] = {
    "football": "Soccer",
    "tennis": "Tennis",
    "basket": "Basketball",
    "hockey": "IceHockey",
    "handball": "Handball",
    "volley": "Volleyball",
    "rugby": "RugbyUnion",
    "football_americain": "AmericanFootball",
    "baseball": "Baseball",
}


@dataclass
class FetchResult:
    source_name: str
    display_name: str
    role: str  # sharp | bookmaker | results
    ok: bool
    book_quotes: list[BookQuote] = field(default_factory=list)
    sharp_quotes: list[SharpQuote] = field(default_factory=list)
    matches_count: int = 0
    latency_ms: int = 0
    error: str | None = None
    age_median_s: int | None = None
    meta: dict[str, Any] = field(default_factory=dict)


def is_excluded_market(label: str | None) -> bool:
    return bool(label and _EXCLUDED_RE.search(label))


def slugify(text: str | None) -> str:
    base = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", base).strip("-") or "match"


def safe_float(val: Any) -> float | None:
    if isinstance(val, bool) or val is None:
        return None
    try:
        f = float(str(val).replace(",", "."))
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def safe_odds(val: Any) -> float | None:
    f = safe_float(val)
    if f is None or f <= 1.0 or f > 5000.0:
        return None
    return round(f, 4)


def parse_utc_dt(val: Any) -> datetime | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        try:
            # Handle milliseconds vs seconds
            ts = float(val) / 1000.0 if float(val) > 1e12 else float(val)
            return datetime.fromtimestamp(ts, tz=UTC)
        except (ValueError, OSError, OverflowError):
            return None
    s = str(val).strip()
    if not s:
        return None
    if re.fullmatch(r"\d{10}", s):
        try:
            return datetime.strptime(s, "%y%m%d%H%M").replace(tzinfo=UTC)
        except ValueError:
            pass
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
    except ValueError:
        return None


def build_bookmaker_links(
    bookmaker: str,
    raw_id: str | int,
    sport: str,
    league: str = "",
    home: str = "",
    away: str = "",
    lvs_path: str | None = None,
) -> tuple[str, str | None]:
    """Construit le lien direct vers le match chez le bookmaker ANJ (+ lien secondaire PSEL si unibet_psel)."""
    sid = quote(str(raw_id), safe="")
    if bookmaker == "pmu":
        return f"https://www.pmu.fr/sport/event/{sid}", None
    if bookmaker == "winamax":
        return f"https://www.winamax.fr/paris-sportifs/match/{sid}", None
    if bookmaker == "netbet":
        return f"https://www.netbet.fr/evenement/{sid}", None
    if bookmaker == "betclic":
        sp = _BETCLIC_SPORTS.get(sport, "football-sfootball")
        lg = slugify(league or "competition")
        eq = slugify(f"{home} {away}")
        return f"https://www.betclic.fr/{sp}/{lg}-c1/{eq}-m{sid}", None
    if bookmaker == "unibet_psel":
        if lvs_path and lvs_path.startswith("/"):
            u = f"https://www.unibet.fr{lvs_path}"
            p = f"https://www.enligne.parionssport.fdj.fr{lvs_path}"
            return u, p
        sp_map = {
            "football": "football",
            "tennis": "tennis",
            "basket": "basketball",
            "hockey": "hockey-sur-glace",
            "handball": "handball",
            "volley": "volley-ball",
            "rugby": "rugby",
        }
        sp_slug = sp_map.get(sport, "tous-sports")
        return f"https://www.unibet.fr/paris-{sp_slug}", f"https://www.enligne.parionssport.fdj.fr/paris-{sp_slug}"
    if bookmaker == "vbet":
        return "https://www.vbet.fr/", None
    if bookmaker == "olybet":
        sp_oly = _OLYBET_SPORTS.get(sport)
        if sp_oly:
            return f"https://www.olybet.fr/sportsbook/pre-match/match/{sp_oly}", None
        return "https://www.olybet.fr/sportsbook/pre-match/match", None
    return "https://www.anj.fr/", None
