"""Modèles Pydantic et structures de données normalisées pour ValEdge FR."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

Verdict = Literal["JOUER", "SURVEILLER", "PIEGE"]
FreshnessTier = Literal["LIVE_EXCHANGE", "PINNACLE_SNIPER", "PINNACLE_CACHE", "STALE", "POLYMARKET_ONLY"]


class BookQuote(BaseModel):
    """Une cote proposée par un bookmaker français agréé ANJ."""

    bookmaker: str           # ex: "pmu", "betclic", "unibet_psel", "winamax", "netbet", "vbet", "olybet"
    bookmaker_label: str     # ex: "PMU", "Unibet / Parions Sport"
    sport: str
    league: str = ""
    match_id: str
    home: str
    away: str
    kickoff: datetime
    market: str              # RESULTAT_1N2, VAINQUEUR, TOTAL, HANDICAP, BOTH_TEAMS_TO_SCORE, ...
    period: str = "MATCH"    # MATCH, TEMPS_REG, MT1, SET1, ...
    line: float | None = None
    outcome: str             # DOM, NUL, EXT, PLUS, MOINS, YES, NO, HOME_DRAW, ...
    odds: float
    collected_at: datetime
    url: str
    secondary_url: str | None = None
    ep_included: bool = False


class SharpQuote(BaseModel):
    """Une probabilité juste issue d'une source sharp (Pinnacle, Matchbook, Smarkets, Polymarket)."""

    source: str              # pinnacle, matchbook, smarkets, polymarket
    sport: str
    league: str = ""
    match_id: str
    home: str
    away: str
    kickoff: datetime
    market: str
    period: str = "MATCH"
    line: float | None = None
    outcome: str
    raw_odds: float | None = None
    fair_prob: float
    fair_odds: float
    margin: float | None = None
    age_s: int | None = None
    freshness: FreshnessTier = "PINNACLE_CACHE"
    liquidity: float | None = None
    spread: float | None = None
    collected_at: datetime
    corroboration_only: bool = False
    is_sniper: bool = False
    raw_matchup_id: str | None = None


class SharpDetail(BaseModel):
    source: str
    fair_prob: float
    fair_odds: float
    age_s: int | None = None
    freshness: str
    liquidity: float | None = None
    is_sniper: bool = False


class Opportunity(BaseModel):
    id: str
    match_key: str
    sport: str
    league: str
    home: str
    away: str
    kickoff: datetime
    market: str
    period: str
    line: float | None = None
    outcome: str
    bookmaker: str
    bookmaker_label: str
    book_odds: float
    fair_prob: float
    fair_odds: float
    raw_edge: float
    eff_edge: float
    min_odds: float
    verdict: Verdict
    confidence: int = Field(ge=0, le=100)
    kelly_stake_pct: float
    kelly_stake_eur: float
    sharp_sources: list[str]
    sharp_details: list[SharpDetail] = Field(default_factory=list)
    primary_sharp: str
    sharp_age_s: int | None = None
    freshness_tier: FreshnessTier
    steam_warning: bool = False
    steam_reason: str | None = None
    reasons: list[str] = Field(default_factory=list)
    url: str
    secondary_url: str | None = None
    ep_included: bool = False
    detected_at: datetime


class SurebetLeg(BaseModel):
    outcome: str
    bookmaker: str
    bookmaker_label: str
    odds: float
    stake_pct: float
    url: str
    secondary_url: str | None = None


class Surebet(BaseModel):
    id: str
    match_key: str
    sport: str
    league: str
    home: str
    away: str
    kickoff: datetime
    market: str
    period: str
    line: float | None = None
    inv_sum: float
    roi_pct: float
    legs: list[SurebetLeg]
    detected_at: datetime


class MiddleOpp(BaseModel):
    id: str
    match_key: str
    sport: str
    league: str
    home: str
    away: str
    kickoff: datetime
    market: str
    period: str
    over_bookmaker: str
    over_bookmaker_label: str
    over_line: float
    over_odds: float
    over_url: str
    under_bookmaker: str
    under_bookmaker_label: str
    under_line: float
    under_odds: float
    under_url: str
    middle_prob: float
    ev_pct: float
    worst_loss_pct: float
    middle_win_pct: float
    estimated_model: str
    detected_at: datetime


class FreebetHedgeLeg(BaseModel):
    outcome: str
    bookmaker: str
    bookmaker_label: str
    odds: float
    stake_eur: float
    url: str
    secondary_url: str | None = None


class FreebetConv(BaseModel):
    id: str
    match_key: str
    sport: str
    league: str
    home: str
    away: str
    kickoff: datetime
    market: str
    period: str
    line: float | None = None
    mode: str  # snr | refund_freebet | refund_cash
    target_bookmaker: str
    target_bookmaker_label: str
    target_outcome: str
    target_odds: float
    target_url: str
    target_secondary_url: str | None = None
    freebet_amount: float
    conversion_rate_pct: float
    guaranteed_profit_eur: float
    total_hedge_eur: float
    hedge_legs: list[FreebetHedgeLeg]


class SourceHealth(BaseModel):
    source_name: str
    display_name: str
    role: Literal["sharp", "bookmaker", "results"]
    ok: bool
    quotes_count: int = 0
    matches_count: int = 0
    latency_ms: int = 0
    last_ok_at: datetime | None = None
    last_error: str | None = None
    age_median_s: int | None = None
    updated_at: datetime


class AlertConfig(BaseModel):
    bankroll: float = 1000.0
    kelly_fraction: float = 0.125
    min_edge_alert: float = 0.035
    discord_webhook_url: str = ""
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    pushover_user: str = ""
    pushover_token: str = ""
    alerts_enabled: bool = False


class UserBetCreate(BaseModel):
    sport: str
    match_label: str
    bookmaker: str
    selection: str
    odds: float = Field(gt=1.0)
    stake_eur: float = Field(gt=0.0)
    fair_prob: float | None = None
    notes: str = ""
    url: str = ""


class UserBetUpdate(BaseModel):
    status: Literal["pending", "won", "lost", "void"] | None = None
    odds: float | None = Field(default=None, gt=1.0)
    stake_eur: float | None = Field(default=None, gt=0.0)
    notes: str | None = None


class SettlePaperRequest(BaseModel):
    status: Literal["won", "lost", "void"]
    score_text: str = ""
    source: str = "manual"


class ScanSummary(BaseModel):
    cycle_id: int | None = None
    running: bool = False
    started_at: datetime | None = None
    finished_at: datetime | None = None
    duration_s: float = 0.0
    sharp_quotes: int = 0
    book_quotes: int = 0
    matched_matches: int = 0
    opportunities_jouer: int = 0
    opportunities_surveiller: int = 0
    opportunities_piege: int = 0
    surebets_count: int = 0
    middles_count: int = 0
    sniper_refreshed: int = 0
    extra: dict[str, Any] = Field(default_factory=dict)
