import { useCallback, useEffect, useState } from "react";
import { api, useEventStream } from "./api";
import { BankrollBar } from "./components/BankrollBar";
import { FreebetConverter } from "./components/FreebetConverter";
import { Header, type TabKey } from "./components/Header";
import { HealthAlerts } from "./components/HealthAlerts";
import { LedgerDashboard } from "./components/LedgerDashboard";
import { MarketComparator } from "./components/MarketComparator";
import { MatchDrawer } from "./components/MatchDrawer";
import { SurebetsMiddles } from "./components/SurebetsMiddles";
import { ValueRadar } from "./components/ValueRadar";
import type { LedgerResponse, MiddleOpp, Opportunity, ScanSummary, SourceHealth, Surebet } from "./types";

const EMPTY_SUMMARY: ScanSummary = {
  cycle_id: null,
  running: false,
  started_at: null,
  finished_at: null,
  duration_s: 0,
  sharp_quotes: 0,
  book_quotes: 0,
  matched_matches: 0,
  opportunities_jouer: 0,
  opportunities_surveiller: 0,
  opportunities_piege: 0,
  surebets_count: 0,
  middles_count: 0,
  sniper_refreshed: 0,
};

export function App() {
  const [activeTab, setActiveTab] = useState<TabKey>("radar");
  const [bankroll, setBankroll] = useState<number>(() => Number(localStorage.getItem("ve_bankroll")) || 1000);
  const [kellyMode, setKellyMode] = useState<"0.125" | "0.167" | "0.25" | "fixed1">("0.125");
  const [sportFilter, setSportFilter] = useState("");
  const [bookFilter, setBookFilter] = useState("");
  const [verdictMode, setVerdictMode] = useState<"jouer" | "jouer_surv" | "all">("jouer_surv");
  const [minEdge, setMinEdge] = useState(0);

  const [summary, setSummary] = useState<ScanSummary>(EMPTY_SUMMARY);
  const [sources, setSources] = useState<SourceHealth[]>([]);
  const [nowMs, setNowMs] = useState<number>(() => Date.now());
  const [scanning, setScanning] = useState(false);

  const [opportunities, setOpportunities] = useState<Opportunity[]>([]);
  const [surebets, setSurebets] = useState<Surebet[]>([]);
  const [middles, setMiddles] = useState<MiddleOpp[]>([]);
  const [ledgerKpis, setLedgerKpis] = useState<LedgerResponse["kpis"] | null>(null);
  const [drawerMatchKey, setDrawerMatchKey] = useState<string | null>(null);
  const [browserNotifs, setBrowserNotifs] = useState(false);

  useEffect(() => {
    localStorage.setItem("ve_bankroll", String(bankroll));
  }, [bankroll]);

  const loadData = useCallback(async () => {
    try {
      const oppQs = new URLSearchParams();
      if (sportFilter) oppQs.set("sport", sportFilter);
      if (bookFilter) oppQs.set("bookmaker", bookFilter);
      if (minEdge > 0) oppQs.set("min_edge", String(minEdge));
      if (verdictMode === "jouer") oppQs.set("verdict", "JOUER");
      if (verdictMode === "all") oppQs.set("include_traps", "true");

      const [st, opRes, arbRes, midRes, ledgerRes] = await Promise.all([
        api.getStatus(),
        api.getOpportunities(oppQs),
        api.getSurebets(sportFilter || undefined),
        api.getMiddles(sportFilter || undefined),
        api.getLedger().catch(() => null),
      ]);

      setSummary(st.summary);
      setSources(st.sources);
      setScanning(st.summary.running);
      setOpportunities(opRes.items);
      setSurebets(arbRes.items);
      setMiddles(midRes.items);
      if (ledgerRes?.kpis) {
        setLedgerKpis(ledgerRes.kpis);
      }
      setNowMs(Date.now());
    } catch {
      /* ignore transient fetch errors */
    }
  }, [sportFilter, bookFilter, verdictMode, minEdge]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const handleSseEvent = useCallback(
    (type: string, data: unknown) => {
      if (type === "scan_started") {
        setScanning(true);
      } else if (type === "scan_completed") {
        setScanning(false);
        void loadData();
      } else if (type === "new_sniper" && browserNotifs && "Notification" in window && Notification.permission === "granted") {
        const opp = data as Opportunity;
        new Notification(`⚡ JOUER +${(opp.raw_edge * 100).toFixed(1)}% · ${opp.bookmaker_label}`, {
          body: `${opp.home} – ${opp.away} @ ${opp.book_odds.toFixed(2)}`,
        });
      }
    },
    [browserNotifs, loadData]
  );

  const sseConnected = useEventStream(handleSseEvent);

  useEffect(() => {
    const t = setInterval(() => setNowMs(Date.now()), 15000);
    return () => clearInterval(t);
  }, []);

  useEffect(() => {
    const t = setInterval(() => void loadData(), 30000);
    const onVisible = () => {
      if (!document.hidden) void loadData();
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      clearInterval(t);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [loadData]);

  const handleLogBet = async (opp: Opportunity, stakeEur: number) => {
    await api.createUserBet({
      sport: opp.sport,
      match_label: `${opp.home} – ${opp.away}`,
      bookmaker: opp.bookmaker_label,
      selection: `${opp.market} · ${opp.outcome}${opp.line !== null ? ` (${opp.line})` : ""}`,
      odds: opp.book_odds,
      stake_eur: Math.max(1, stakeEur),
      fair_prob: opp.fair_prob,
      notes: `Sniper +${(opp.raw_edge * 100).toFixed(1)}% (${opp.primary_sharp})`,
      url: opp.url,
    });
  };

  const handleToggleNotifs = async (enabled: boolean) => {
    if (enabled && "Notification" in window) {
      const perm = await Notification.requestPermission();
      setBrowserNotifs(perm === "granted");
    } else {
      setBrowserNotifs(false);
    }
  };

  return (
    <div className="min-h-screen bg-[#080B10] text-slate-100">
      <Header
        activeTab={activeTab}
        onTabChange={setActiveTab}
        summary={summary}
        sseConnected={sseConnected}
        nowMs={nowMs}
        scanning={scanning}
      />

      <main className="mx-auto max-w-[1440px] space-y-4 px-4 py-5 sm:px-6">
        {(activeTab === "radar" || activeTab === "arbs") && (
          <BankrollBar
            bankroll={bankroll}
            onBankrollChange={setBankroll}
            kellyMode={kellyMode}
            onKellyModeChange={setKellyMode}
            sportFilter={sportFilter}
            onSportFilterChange={setSportFilter}
            bookFilter={bookFilter}
            onBookFilterChange={setBookFilter}
            verdictMode={verdictMode}
            onVerdictModeChange={setVerdictMode}
            minEdge={minEdge}
            onMinEdgeChange={setMinEdge}
          />
        )}

        {activeTab === "radar" && (
          <ValueRadar
            opportunities={opportunities}
            summary={summary}
            sources={sources}
            bankroll={bankroll}
            kellyMode={kellyMode}
            ledgerKpis={ledgerKpis}
            onOpenLedger={() => setActiveTab("ledger")}
            onLogBet={handleLogBet}
            onOpenMatch={setDrawerMatchKey}
            scanning={scanning}
            nowMs={nowMs}
          />
        )}

        {activeTab === "arbs" && <SurebetsMiddles surebets={surebets} middles={middles} />}
        {activeTab === "freebets" && <FreebetConverter />}
        {activeTab === "comparator" && <MarketComparator onOpenMatch={setDrawerMatchKey} />}
        {activeTab === "ledger" && <LedgerDashboard />}
        {activeTab === "health" && (
          <HealthAlerts
            sources={sources}
            browserNotifs={browserNotifs}
            onToggleBrowserNotifs={(e) => void handleToggleNotifs(e)}
          />
        )}
      </main>

      <footer className="border-t border-slate-800/70 py-4 text-center text-[11px] text-slate-500">
        ValEdge FR — Outil d&apos;aide à la décision réservé aux sites agréés ANJ (France). Les paris sportifs comportent des
        risques : jouez de façon responsable (09 74 75 13 13).
      </footer>

      <MatchDrawer matchKey={drawerMatchKey} onClose={() => setDrawerMatchKey(null)} />
    </div>
  );
}

export default App;
