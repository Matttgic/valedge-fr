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
    return { pct: 1.0, eur: Math.round(bankroll * 0.01) };
  }
  const frac = Number(kellyMode);
  const baseFrac = 0.125;
  const scaled = Math.min(0.05, (opp.kelly_stake_pct / baseFrac) * frac);
  const eur = Math.round(scaled * bankroll);
  return { pct: Number((scaled * 100).toFixed(2)), eur };
}

export function formatEur(val: number): string {
  return new Intl.NumberFormat("fr-FR", { style: "currency", currency: "EUR", maximumFractionDigits: 2 }).format(val);
}
