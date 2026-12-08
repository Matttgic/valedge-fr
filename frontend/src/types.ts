export type Verdict = "JOUER" | "SURVEILLER" | "PIEGE";

export type FreshnessTier =
  | "LIVE_EXCHANGE"
  | "PINNACLE_SNIPER"
  | "PINNACLE_CACHE"
  | "STALE"
  | "POLYMARKET_ONLY";

export interface SharpDetail {
  source: string;
  fair_prob: number;
  fair_odds: number;
  age_s: number | null;
  freshness: string;
  liquidity: number | null;
  is_sniper: boolean;
}

export interface Opportunity {
  id: string;
  match_key: string;
  sport: string;
  league: string;
  home: string;
  away: string;
  kickoff: string;
  market: string;
  period: string;
  line: number | null;
  outcome: string;
  bookmaker: string;
  bookmaker_label: string;
  book_odds: number;
  fair_prob: number;
  fair_odds: number;
  raw_edge: number;
  eff_edge: number;
  min_odds: number;
  verdict: Verdict;
  confidence: number;
  kelly_stake_pct: number;
  kelly_stake_eur: number;
  sharp_sources: string[];
  sharp_details: SharpDetail[];
  primary_sharp: string;
  sharp_age_s: number | null;
  freshness_tier: FreshnessTier;
  steam_warning: boolean;
  steam_reason: string | null;
  reasons: string[];
  url: string;
  secondary_url: string | null;
  ep_included: boolean;
  detected_at: string;
}

export interface SurebetLeg {
  outcome: string;
  bookmaker: string;
  bookmaker_label: string;
  odds: number;
  stake_pct: number;
  url: string;
  secondary_url: string | null;
}

export interface Surebet {
  id: string;
  match_key: string;
  sport: string;
  league: string;
  home: string;
  away: string;
  kickoff: string;
  market: string;
  period: string;
  line: number | null;
  inv_sum: number;
  roi_pct: number;
  legs: SurebetLeg[];
  detected_at: string;
}

export interface MiddleOpp {
  id: string;
  match_key: string;
  sport: string;
  league: string;
  home: string;
  away: string;
  kickoff: string;
  market: string;
  period: string;
  over_bookmaker: string;
  over_bookmaker_label: string;
  over_line: number;
  over_odds: number;
  over_url: string;
  under_bookmaker: string;
  under_bookmaker_label: string;
  under_line: number;
  under_odds: number;
  under_url: string;
  middle_prob: number;
  ev_pct: number;
  worst_loss_pct: number;
  middle_win_pct: number;
  estimated_model: string;
  detected_at: string;
}

export interface FreebetHedgeLeg {
  outcome: string;
  bookmaker: string;
  bookmaker_label: string;
  odds: number;
  stake_eur: number;
  url: string;
  secondary_url: string | null;
}

export interface FreebetConv {
  id: string;
  match_key: string;
  sport: string;
  league: string;
  home: string;
  away: string;
  kickoff: string;
  market: string;
  period: string;
  line: number | null;
  mode: string;
  target_bookmaker: string;
  target_bookmaker_label: string;
  target_outcome: string;
  target_odds: number;
  target_url: string;
  target_secondary_url: string | null;
  freebet_amount: number;
  conversion_rate_pct: number;
  guaranteed_profit_eur: number;
  total_hedge_eur: number;
  hedge_legs: FreebetHedgeLeg[];
}

export interface MatchMarketEntry {
  market: string;
  period: string;
  line: number | null;
  outcomes: Record<
    string,
    Record<
      string,
      {
        odds: number;
        label?: string;
        url: string;
        secondary_url?: string | null;
      }
    >
  >;
  fair: Record<
    string,
    {
      fair_prob: number;
      fair_odds: number;
      sources: string[];
    }
  >;
}

export interface MatchComparatorItem {
  match_key: string;
  sport: string;
  league: string;
  home: string;
  away: string;
  kickoff: string;
  books_count: number;
  books: string[];
  has_sharp: boolean;
  markets: MatchMarketEntry[];
}

export interface SourceHealth {
  source_name: string;
  display_name: string;
  role: "sharp" | "bookmaker" | "results";
  ok: number | boolean;
  quotes_count: number;
  matches_count: number;
  latency_ms: number;
  last_ok_at: string | null;
  last_error: string | null;
  age_median_s: number | null;
  updated_at: string;
}

export interface ScanSummary {
  cycle_id: number | null;
  running: boolean;
  started_at: string | null;
  finished_at: string | null;
  duration_s: number;
  sharp_quotes: number;
  book_quotes: number;
  matched_matches: number;
  opportunities_jouer: number;
  opportunities_surveiller: number;
  opportunities_piege: number;
  surebets_count: number;
  middles_count: number;
  sniper_refreshed: number;
}

export interface StatusResponse {
  summary: ScanSummary;
  sources: SourceHealth[];
  scan_interval_s: number;
}

export interface PaperBet {
  id: number;
  bet_key: string;
  match_key: string;
  created_at: string;
  kickoff: string;
  sport: string;
  league: string;
  home: string;
  away: string;
  bookmaker: string;
  bookmaker_label: string;
  market: string;
  period: string;
  line: number | null;
  outcome: string;
  book_odds: number;
  fair_prob: number;
  raw_edge: number;
  eff_edge: number;
  verdict: Verdict;
  sharp_sources: string;
  primary_sharp: string;
  sharp_age_s: number | null;
  freshness_tier: FreshnessTier;
  steam_warning: number;
  kelly_stake_pct: number;
  min_odds: number;
  url: string;
  secondary_url: string | null;
  playable_odds: number | null;
  closing_fair_prob: number | null;
  closing_frozen: number;
  clv: number | null;
  playable_clv: number | null;
  status: "pending" | "won" | "lost" | "void";
  score_text: string | null;
  profit_units: number | null;
  settled_at: string | null;
}

export interface LedgerResponse {
  bets: PaperBet[];
  kpis: {
    total: number;
    won: number;
    lost: number;
    void: number;
    pending: number;
    staked_u: number;
    profit_u: number;
    expected_u: number;
    roi_pct: number;
    avg_clv_pct: number | null;
    avg_playable_clv_pct: number | null;
    clv_samples: number;
    clv_beat_rate_pct: number | null;
  };
  by_freshness: Array<{ tier: string; count: number; avg_clv_pct: number }>;
  by_bookmaker: Array<{
    bookmaker: string;
    count: number;
    settled: number;
    roi_pct: number;
    profit_u: number;
    avg_clv_pct: number | null;
  }>;
  by_sport: Array<{
    sport: string;
    count: number;
    settled: number;
    roi_pct: number;
    profit_u: number;
    avg_clv_pct: number | null;
  }>;
  curve: Array<{ idx: number; date: string; profit_u: number; expected_u: number }>;
}

export interface UserBet {
  id: number;
  created_at: string;
  sport: string;
  match_label: string;
  bookmaker: string;
  selection: string;
  odds: number;
  stake_eur: number;
  fair_prob: number | null;
  status: "pending" | "won" | "lost" | "void";
  profit_eur: number | null;
  notes: string;
  url: string;
}

export interface UserBetsResponse {
  bets: UserBet[];
  kpis: {
    total: number;
    pending: number;
    won: number;
    lost: number;
    staked_eur: number;
    profit_eur: number;
    roi_pct: number;
  };
}

export interface AlertConfig {
  bankroll: number;
  kelly_fraction: number;
  min_edge_alert: number;
  discord_webhook_url: string;
  telegram_bot_token: string;
  telegram_chat_id: string;
  pushover_user: string;
  pushover_token: string;
  alerts_enabled: boolean;
}
