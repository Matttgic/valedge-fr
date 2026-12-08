import type { FreshnessTier, Opportunity } from "../types";

export const SPORT_NAMES: Record<string, string> = {
  football: "Football",
  tennis: "Tennis",
  basket: "Basket",
  hockey: "Hockey",
  rugby: "Rugby",
  handball: "Handball",
  volley: "Volley",
  football_americain: "Foot US",
  baseball: "Baseball",
};

export const MARKET_NAMES: Record<string, string> = {
  RESULTAT_1N2: "1N2",
  VAINQUEUR: "Vainqueur",
  TOTAL: "Total",
  TOTAL_DOM: "Total Dom.",
  TOTAL_EXT: "Total Ext.",
  HANDICAP: "Handicap",
  BOTH_TEAMS_TO_SCORE: "BTTS (Les 2 marquent)",
  DRAW_NO_BET: "Remboursé si nul",
  DOUBLE_CHANCE: "Double Chance",
  JEUX_TOTAL: "Total Jeux",
  JEUX_HANDICAP: "Handicap Jeux",
  SETS_TOTAL: "Total Sets",
  SETS_HANDICAP: "Handicap Sets",
  POINTS_TOTAL: "Total Points",
  POINTS_HANDICAP: "Handicap Points",
};

export const ANJ_BOOKS_ORDER = [
  { key: "pmu", label: "PMU" },
  { key: "winamax", label: "Winamax" },
  { key: "betclic", label: "Betclic" },
  { key: "unibet_psel", label: "Unibet / PSEL" },
  { key: "netbet", label: "NetBet" },
  { key: "vbet", label: "Vbet" },
  { key: "olybet", label: "OlyBet" },
];

export function formatOutcome(outcome: string, home: string, away: string, line: number | null): string {
  const lnStr = line !== null && line !== undefined ? ` ${line > 0 && outcome !== "PLUS" && outcome !== "MOINS" ? `+${line}` : line}` : "";
  if (outcome === "DOM") return `${home}${lnStr}`;
  if (outcome === "EXT") return `${away}${lnStr}`;
  if (outcome === "NUL") return "Match Nul";
  if (outcome === "PLUS") return `Plus de${lnStr}`;
  if (outcome === "MOINS") return `Moins de${lnStr}`;
  if (outcome === "YES") return "Oui";
  if (outcome === "NO") return "Non";
  return `${outcome}${lnStr}`;
}

export function formatKickoff(iso: string): string {
  const d = new Date(iso);
  const diffMin = Math.round((d.getTime() - Date.now()) / 60000);
  const hm = d.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
  if (diffMin <= 0) return `En cours / ${hm}`;
  if (diffMin < 60) return `Dans ${diffMin} min · ${hm}`;
  const h = Math.floor(diffMin / 60);
  const m = diffMin % 60;
  if (h < 24) return `Dans ${h}h${m.toString().padStart(2, "0")} · ${hm}`;
  return d.toLocaleDateString("fr-FR", { day: "2-digit", month: "short" }) + ` · ${hm}`;
}

export function formatFreshnessBadge(tier: FreshnessTier, ageS: number | null, primary: string): { text: string; tone: "cyan" | "emerald" | "amber" | "rose" } {
  if (tier === "LIVE_EXCHANGE") {
    const src = primary === "matchbook" ? "Matchbook" : primary === "smarkets" ? "Smarkets" : primary;
    return { text: `${src} LIVE 0s`, tone: "cyan" };
  }
  if (tier === "PINNACLE_SNIPER") {
    return { text: `Pinnacle ${ageS ?? 0}s ⚡`, tone: "emerald" };
  }
  if (tier === "PINNACLE_CACHE") {
    return { text: `Pinnacle ${ageS ?? "?"}s`, tone: "amber" };
  }
  if (tier === "POLYMARKET_ONLY") {
    return { text: "Polymarket seul", tone: "amber" };
  }
  return { text: `Cache périmé ${ageS ?? "?"}s`, tone: "rose" };
}

export function computeDynamicStakeEur(
  opp: Opportunity,
  bankroll: number,
  kellyMode: "0.125" | "0.167" | "0.25" | "fixed1"
): { pct: number; eur: number } {
  if (kellyMode === "fixed1") {
    const rawFixed = bankroll * 0.01;
    return { pct: 1.0, eur: rawFixed > 0 ? Math.ceil(Number(rawFixed.toFixed(6))) : 0 };
  }
  const frac = Number(kellyMode);
  const baseFrac = 0.125;
  const scaled = Math.min(0.05, (opp.kelly_stake_pct / baseFrac) * frac);
  const rawEur = scaled * bankroll;
  const eur = rawEur > 0 ? Math.ceil(Number(rawEur.toFixed(6))) : 0;
  return { pct: Number((scaled * 100).toFixed(2)), eur };
}

export function formatWholeEur(val: number): string {
  const rounded = val > 0 ? Math.ceil(Number(val.toFixed(6))) : 0;
  return new Intl.NumberFormat("fr-FR", {
    style: "currency",
    currency: "EUR",
    minimumFractionDigits: 0,
    maximumFractionDigits: 0,
  }).format(rounded);
}

export function formatEur(val: number): string {
  return new Intl.NumberFormat("fr-FR", { style: "currency", currency: "EUR", maximumFractionDigits: 2 }).format(val);
}

export function formatLastAnalysis(
  iso: string | null | undefined,
  nowMs: number = Date.now()
): {
  hm: string;
  short: string;
  compact: string;
  full: string;
  relative: string;
  ageMin: number | null;
  tone: "emerald" | "amber" | "rose" | "slate";
} {
  if (!iso) {
    return {
      hm: "",
      short: "Aucune analyse",
      compact: "—",
      full: "Aucune collecte effectuée",
      relative: "jamais",
      ageMin: null,
      tone: "slate",
    };
  }
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) {
    return {
      hm: "",
      short: "Aucune analyse",
      compact: "—",
      full: "Aucune collecte effectuée",
      relative: "jamais",
      ageMin: null,
      tone: "slate",
    };
  }

  const ageMin = Math.max(0, Math.floor((nowMs - d.getTime()) / 60000));
  const hm = d.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
  const nowDate = new Date(nowMs);
  const sameDay =
    d.getDate() === nowDate.getDate() &&
    d.getMonth() === nowDate.getMonth() &&
    d.getFullYear() === nowDate.getFullYear();
  const datePrefix = sameDay ? "" : `${d.toLocaleDateString("fr-FR", { day: "2-digit", month: "2-digit" })} `;

  let relative = "à l'instant";
  let compactAge = "0m";
  if (ageMin >= 1 && ageMin < 60) {
    relative = `il y a ${ageMin} min`;
    compactAge = `${ageMin}m`;
  } else if (ageMin >= 60 && ageMin < 24 * 60) {
    const h = Math.floor(ageMin / 60);
    const m = ageMin % 60;
    relative = `il y a ${h}h${m.toString().padStart(2, "0")}`;
    compactAge = `${h}h${m.toString().padStart(2, "0")}`;
  } else if (ageMin >= 24 * 60) {
    const days = Math.floor(ageMin / (24 * 60));
    relative = `il y a ${days} j`;
    compactAge = `${days}j`;
  }

  const full = d.toLocaleString("fr-FR", {
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
  const short = `${datePrefix}${hm} (${relative})`;
  const compact = `${hm} · ${compactAge}`;
  const tone: "emerald" | "amber" | "rose" = ageMin <= 15 ? "emerald" : ageMin <= 45 ? "amber" : "rose";

  return { hm, short, compact, full, relative, ageMin, tone };
}
