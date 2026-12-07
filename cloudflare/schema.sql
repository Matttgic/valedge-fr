CREATE TABLE IF NOT EXISTS snapshots (
  key TEXT PRIMARY KEY,
  payload_json TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS user_bets (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  created_at TEXT NOT NULL,
  sport TEXT NOT NULL,
  match_label TEXT NOT NULL,
  bookmaker TEXT NOT NULL,
  selection TEXT NOT NULL,
  odds REAL NOT NULL,
  stake_eur REAL NOT NULL,
  fair_prob REAL,
  status TEXT NOT NULL DEFAULT 'pending',
  profit_eur REAL,
  notes TEXT NOT NULL DEFAULT '',
  url TEXT NOT NULL DEFAULT '',
  settled_at TEXT
);

CREATE TABLE IF NOT EXISTS settings (
  key TEXT PRIMARY KEY,
  value_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS paper_overrides (
  bet_id INTEGER PRIMARY KEY,
  status TEXT NOT NULL,
  score_text TEXT NOT NULL DEFAULT '',
  settled_at TEXT NOT NULL
);
