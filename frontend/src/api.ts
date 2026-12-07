import { useEffect, useState } from "react";
import type {
  AlertConfig,
  FreebetConv,
  LedgerResponse,
  MatchComparatorItem,
  MiddleOpp,
  Opportunity,
  StatusResponse,
  Surebet,
  UserBet,
  UserBetsResponse,
} from "./types";

async function req<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
    ...init,
  });
  if (!res.ok) {
    const txt = await res.text();
    throw new Error(txt || `HTTP ${res.status}`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  getStatus: () => req<StatusResponse>("/api/status"),
  triggerScan: () => req<{ accepted: boolean; message: string }>("/api/scan", { method: "POST" }),
  getOpportunities: (params: URLSearchParams) =>
    req<{ items: Opportunity[]; total: number }>(`/api/opportunities?${params.toString()}`),
  getSurebets: (sport?: string) =>
    req<{ items: Surebet[]; total: number }>(`/api/surebets${sport ? `?sport=${sport}` : ""}`),
  getMiddles: (sport?: string) =>
    req<{ items: MiddleOpp[]; total: number }>(`/api/middles${sport ? `?sport=${sport}` : ""}`),
  getFreebets: (params: URLSearchParams) =>
    req<{ items: FreebetConv[]; total: number }>(`/api/freebets?${params.toString()}`),
  getMatches: (params: URLSearchParams) =>
    req<{ items: MatchComparatorItem[]; total: number }>(`/api/matches?${params.toString()}`),
  getMatchDetail: (matchKey: string) =>
    req<{ match: MatchComparatorItem; history: Array<{ selection_key: string; bookmaker: string; odds: number; ts: string }> }>(
      `/api/matches/${encodeURIComponent(matchKey)}`
    ),
  getLedger: (verdict?: string) =>
    req<LedgerResponse>(`/api/ledger${verdict ? `?verdict=${verdict}` : ""}`),
  autoSettleLedger: () => req<{ settled: number }>("/api/ledger/auto-settle", { method: "POST" }),
  settlePaper: (betId: number, status: "won" | "lost" | "void", score_text = "") =>
    req(`/api/ledger/${betId}/settle`, {
      method: "POST",
      body: JSON.stringify({ status, score_text, source: "manual" }),
    }),
  getUserBets: () => req<UserBetsResponse>("/api/user-bets"),
  createUserBet: (payload: {
    sport: string;
    match_label: string;
    bookmaker: string;
    selection: string;
    odds: number;
    stake_eur: number;
    fair_prob?: number | null;
    notes?: string;
    url?: string;
  }) => req<UserBet>("/api/user-bets", { method: "POST", body: JSON.stringify(payload) }),
  updateUserBet: (betId: number, payload: Partial<Pick<UserBet, "status" | "odds" | "stake_eur" | "notes">>) =>
    req<UserBet>(`/api/user-bets/${betId}`, { method: "PATCH", body: JSON.stringify(payload) }),
  deleteUserBet: (betId: number) =>
    req<{ deleted: boolean }>(`/api/user-bets/${betId}`, { method: "DELETE" }),
  getSettings: () => req<AlertConfig>("/api/settings"),
  putSettings: (cfg: AlertConfig) =>
    req<AlertConfig>("/api/settings", { method: "PUT", body: JSON.stringify(cfg) }),
  testAlerts: () => req<Record<string, string>>("/api/alerts/test", { method: "POST" }),
};

export function useEventStream(onScanEvent: (type: string, data: unknown) => void) {
  const [connected, setConnected] = useState(false);

  useEffect(() => {
    const es = new EventSource("/api/stream");
    es.onopen = () => setConnected(true);
    es.onerror = () => setConnected(false);

    const handle = (type: string) => (ev: MessageEvent) => {
      setConnected(true);
      try {
        const parsed = JSON.parse(ev.data);
        onScanEvent(type, parsed.data ?? parsed);
      } catch {
        onScanEvent(type, ev.data);
      }
    };

    const events = ["hello", "scan_started", "source_done", "scan_completed", "new_sniper"];
    const listeners = events.map((t) => {
      const fn = handle(t);
      es.addEventListener(t, fn);
      return [t, fn] as const;
    });

    return () => {
      listeners.forEach(([t, fn]) => es.removeEventListener(t, fn));
      es.close();
    };
  }, [onScanEvent]);

  return connected;
}
