import React, { useState } from "react";
import {
  AlertTriangle,
  BarChart3,
  BookmarkCheck,
  CheckCircle2,
  Clock,
  ExternalLink,
  LayoutGrid,
  List,
  ShieldAlert,
  Sparkles,
  Target,
  TrendingUp,
  Zap,
} from "lucide-react";
import type { LedgerResponse, Opportunity, ScanSummary, SourceHealth } from "../types";
import {
  computeDynamicStakeEur,
  formatFreshnessBadge,
  formatKickoff,
  formatLastAnalysis,
  formatOutcome,
  formatWholeEur,
  MARKET_NAMES,
  SPORT_NAMES,
} from "../utils/format";

interface ValueRadarProps {
  opportunities: Opportunity[];
  summary: ScanSummary;
  sources: SourceHealth[];
  bankroll: number;
  kellyMode: "0.125" | "0.167" | "0.25" | "fixed1";
  ledgerKpis?: LedgerResponse["kpis"] | null;
  onOpenLedger?: () => void;
  onLogBet: (opp: Opportunity, stakeEur: number) => Promise<void>;
  onOpenMatch: (matchKey: string) => void;
  scanning: boolean;
  nowMs?: number;
}

export const ValueRadar: React.FC<ValueRadarProps> = ({
  opportunities,
  summary,
  sources,
  bankroll,
  kellyMode,
  ledgerKpis,
  onOpenLedger,
  onLogBet,
  onOpenMatch,
  scanning,
  nowMs = Date.now(),
}) => {
  const [viewMode, setViewMode] = useState<"cards" | "table">("cards");
  const [loggedIds, setLoggedIds] = useState<Set<string>>(new Set());

  const activeSharps = sources.filter((s) => s.role === "sharp" && Boolean(s.ok)).length;
  const activeBooks = sources.filter((s) => s.role === "bookmaker" && Boolean(s.ok)).length;
  const lastAnalysis = formatLastAnalysis(summary.finished_at, nowMs);

  const handleLog = async (opp: Opportunity, stakeEur: number) => {
    await onLogBet(opp, stakeEur);
    setLoggedIds((prev) => new Set(prev).add(opp.id));
  };

  const clvVal = ledgerKpis?.avg_clv_pct;
  const playableClvVal = ledgerKpis?.avg_playable_clv_pct;
  const clvText = clvVal !== null && clvVal !== undefined ? `${clvVal >= 0 ? "+" : ""}${clvVal.toFixed(2)}%` : "—";
  const playableClvText =
    playableClvVal !== null && playableClvVal !== undefined
      ? `${playableClvVal >= 0 ? "+" : ""}${playableClvVal.toFixed(2)}%`
      : "—";
  const roiVal = ledgerKpis?.roi_pct ?? 0;
  const profitVal = ledgerKpis?.profit_u ?? 0;
  const expectedVal = ledgerKpis?.expected_u ?? 0;

  return (
    <div className="space-y-4">
      {/* KPI Strip — Collecte & Sniper */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <div className="rounded-xl border border-slate-800/80 bg-[#0F141D] p-3.5">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>Signaux SNIPER (JOUER)</span>
            <Zap className="h-4 w-4 text-emerald-400" />
          </div>
          <div className="mt-1.5 flex items-baseline gap-2">
            <span className="font-mono text-2xl font-bold text-emerald-400">{summary.opportunities_jouer}</span>
            <span className="text-xs text-slate-400">+ {summary.opportunities_surveiller} à surveiller</span>
          </div>
        </div>

        <div className="rounded-xl border border-slate-800/80 bg-[#0F141D] p-3.5">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>Pinnacle Sniper Live</span>
            <Sparkles className="h-4 w-4 text-cyan-400" />
          </div>
          <div className="mt-1.5 flex items-baseline gap-2">
            <span className="font-mono text-2xl font-bold text-white">{summary.sniper_refreshed}</span>
            <span className="text-xs text-slate-400">
              matchs revérifiés · {summary.matched_matches} couverts (72h)
            </span>
          </div>
        </div>

        <div className="rounded-xl border border-slate-800/80 bg-[#0F141D] p-3.5">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>Flux ANJ actifs</span>
            <CheckCircle2 className="h-4 w-4 text-emerald-400" />
          </div>
          <div className="mt-1.5 flex items-baseline gap-2">
            <span className="font-mono text-2xl font-bold text-white">{activeBooks}/7</span>
            <span className="text-xs text-slate-400">{summary.book_quotes.toLocaleString("fr-FR")} cotes FR</span>
          </div>
        </div>

        <div className="rounded-xl border border-slate-800/80 bg-[#0F141D] p-3.5">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>Références Sharp</span>
            <ShieldAlert className="h-4 w-4 text-amber-400" />
          </div>
          <div className="mt-1.5 flex items-baseline gap-2">
            <span className="font-mono text-2xl font-bold text-white">{activeSharps}/4</span>
            <span className="text-xs text-slate-400">{summary.opportunities_piege} pièges filtrés</span>
          </div>
        </div>
      </div>

      {/* KPI Strip — Stats de base & CLV */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <button
          type="button"
          onClick={onOpenLedger}
          className="rounded-xl border border-slate-800/80 bg-[#0F141D] p-3.5 text-left transition hover:border-cyan-500/40"
        >
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>CLV Clôture (Pinnacle)</span>
            <TrendingUp className="h-4 w-4 text-cyan-400" />
          </div>
          <div className="mt-1.5 flex items-baseline gap-2">
            <span
              className={`font-mono text-2xl font-bold ${
                clvVal === null || clvVal === undefined
                  ? "text-slate-400"
                  : clvVal >= 0
                  ? "text-emerald-400"
                  : "text-rose-400"
              }`}
            >
              {clvText}
            </span>
            <span className="text-xs text-slate-400">
              {ledgerKpis?.clv_samples ?? 0} clôtures ·{" "}
              {ledgerKpis?.clv_beat_rate_pct !== null && ledgerKpis?.clv_beat_rate_pct !== undefined
                ? `${ledgerKpis.clv_beat_rate_pct}% battues`
                : "en attente"}
            </span>
          </div>
        </button>

        <button
          type="button"
          onClick={onOpenLedger}
          className="rounded-xl border border-slate-800/80 bg-[#0F141D] p-3.5 text-left transition hover:border-cyan-500/40"
        >
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>CLV Jouable (+3 min)</span>
            <Clock className="h-4 w-4 text-amber-400" />
          </div>
          <div className="mt-1.5 flex items-baseline gap-2">
            <span
              className={`font-mono text-2xl font-bold ${
                playableClvVal === null || playableClvVal === undefined
                  ? "text-slate-400"
                  : playableClvVal >= 0
                  ? "text-emerald-400"
                  : "text-rose-400"
              }`}
            >
              {playableClvText}
            </span>
            <span className="text-xs text-slate-400">Cote ANJ relue +3 min</span>
          </div>
        </button>

        <button
          type="button"
          onClick={onOpenLedger}
          className="rounded-xl border border-slate-800/80 bg-[#0F141D] p-3.5 text-left transition hover:border-cyan-500/40"
        >
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>ROI &amp; Profit (Simulé)</span>
            <Target className="h-4 w-4 text-emerald-400" />
          </div>
          <div className="mt-1.5 flex items-baseline gap-2">
            <span
              className={`font-mono text-2xl font-bold ${
                roiVal >= 0 ? "text-emerald-400" : "text-rose-400"
              }`}
            >
              {roiVal >= 0 ? "+" : ""}
              {roiVal.toFixed(1)}%
            </span>
            <span className="text-xs text-slate-400">
              {profitVal >= 0 ? "+" : ""}
              {profitVal.toFixed(2)} u · EV {expectedVal >= 0 ? "+" : ""}
              {expectedVal.toFixed(2)} u
            </span>
          </div>
        </button>

        <button
          type="button"
          onClick={onOpenLedger}
          className="rounded-xl border border-slate-800/80 bg-[#0F141D] p-3.5 text-left transition hover:border-cyan-500/40"
        >
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>Paris suivis (Bilan)</span>
            <BarChart3 className="h-4 w-4 text-indigo-400" />
          </div>
          <div className="mt-1.5 flex items-baseline justify-between gap-2">
            <div className="flex items-baseline gap-2">
              <span className="font-mono text-2xl font-bold text-white">{ledgerKpis?.total ?? 0}</span>
              <span className="text-xs text-slate-400">
                {ledgerKpis?.won ?? 0} G · {ledgerKpis?.lost ?? 0} P · {ledgerKpis?.pending ?? 0} en cours
              </span>
            </div>
            {onOpenLedger && <span className="text-[11px] font-medium text-cyan-400">Bilan →</span>}
          </div>
        </button>
      </div>

      {/* View Toggle Header */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="text-xs text-slate-400">
          <span className="font-semibold text-slate-200">{opportunities.length}</span> opportunités affichées
          {summary.finished_at && (
            <span className="ml-2 text-slate-400">
              · Dernière analyse : <span className="text-slate-200">{lastAnalysis.full}</span> ({lastAnalysis.relative}) ·
              Cycle #{summary.cycle_id ?? "—"} en {summary.duration_s}s · Collecte auto 72h toutes les 10 min
            </span>
          )}
        </div>
        <div className="flex items-center gap-1 rounded-lg border border-slate-800 bg-[#0F141D] p-1">
          <button
            onClick={() => setViewMode("cards")}
            className={`flex items-center gap-1 rounded-md px-2.5 py-1 text-xs font-medium ${
              viewMode === "cards" ? "bg-slate-800 text-white" : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <LayoutGrid className="h-3.5 w-3.5" />
            Cartes
          </button>
          <button
            onClick={() => setViewMode("table")}
            className={`flex items-center gap-1 rounded-md px-2.5 py-1 text-xs font-medium ${
              viewMode === "table" ? "bg-slate-800 text-white" : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <List className="h-3.5 w-3.5" />
            Tableau
          </button>
        </div>
      </div>

      {/* Empty State */}
      {opportunities.length === 0 ? (
        <div className="rounded-xl border border-slate-800/80 bg-[#0F141D] px-6 py-12 text-center">
          <Zap className="mx-auto h-8 w-8 text-slate-600" />
          <h3 className="mt-3 text-sm font-semibold text-slate-200">
            {scanning ? "Collecte des bookmakers ANJ et des références sharp en cours…" : "Aucun signal correspondant aux filtres actuels"}
          </h3>
          <p className="mx-auto mt-1.5 max-w-2xl text-xs text-slate-400">
            {summary.finished_at ? (
              <>
                Dernière analyse : <span className="text-slate-200">{lastAnalysis.full}</span> ({lastAnalysis.relative}) —{" "}
                <span className="font-mono text-slate-200">{summary.book_quotes.toLocaleString("fr-FR")}</span> cotes ANJ et{" "}
                <span className="font-mono text-slate-200">{summary.matched_matches}</span> matchs appariés examinés sur
                les 72 prochaines heures, sans écart fiable répondant aux critères (anti-cache &amp; anti-steam). Prochaine
                collecte automatique toutes les 10 min.
              </>
            ) : (
              "Le moteur surveille les ouvertures jusqu'à 72 h avant coup d'envoi et ne retient que les cotes fraîchement vérifiées (sans piège de cache ni contre-steam)."
            )}
          </p>
        </div>
      ) : viewMode === "cards" ? (
        <div className="grid grid-cols-1 gap-3.5 md:grid-cols-2 xl:grid-cols-3">
          {opportunities.map((opp) => {
            const stake = computeDynamicStakeEur(opp, bankroll, kellyMode);
            const badge = formatFreshnessBadge(opp.freshness_tier, opp.sharp_age_s, opp.primary_sharp);
            const verdictStyles =
              opp.verdict === "JOUER"
                ? "border-emerald-500/40 bg-emerald-500/5"
                : opp.verdict === "SURVEILLER"
                ? "border-amber-500/30 bg-amber-500/[0.03]"
                : "border-rose-500/30 bg-rose-500/[0.03]";
            const freshBadgeClass =
              badge.tone === "cyan"
                ? "border-cyan-500/40 bg-cyan-500/10 text-cyan-300"
                : badge.tone === "emerald"
                ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-300"
                : badge.tone === "amber"
                ? "border-amber-500/40 bg-amber-500/10 text-amber-300"
                : "border-rose-500/40 bg-rose-500/10 text-rose-300";

            const isLogged = loggedIds.has(opp.id);

            return (
              <div
                key={opp.id}
                className={`flex flex-col justify-between rounded-xl border p-4 transition hover:border-slate-600 ${verdictStyles}`}
              >
                <div>
                  {/* Top row */}
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span
                        className={`rounded-md px-2 py-0.5 font-mono text-[11px] font-bold ${
                          opp.verdict === "JOUER"
                            ? "bg-emerald-500 text-slate-950"
                            : opp.verdict === "SURVEILLER"
                            ? "bg-amber-500/20 text-amber-300"
                            : "bg-rose-500/20 text-rose-300"
                        }`}
                      >
                        {opp.verdict}
                      </span>
                      <span className={`rounded-md border px-2 py-0.5 font-mono text-[10px] font-medium ${freshBadgeClass}`}>
                        {badge.text}
                      </span>
                      <span className="rounded-md bg-slate-800 px-2 py-0.5 text-[10px] font-medium text-slate-300">
                        {SPORT_NAMES[opp.sport] || opp.sport}
                      </span>
                    </div>

                    <div className="text-right">
                      <span className="font-mono text-lg font-bold text-emerald-400">
                        +{(opp.raw_edge * 100).toFixed(1)}%
                      </span>
                      <div className="text-[10px] text-slate-400 font-mono">Conf. {opp.confidence}/100</div>
                    </div>
                  </div>

                  {/* Match & League */}
                  <div className="mt-3">
                    <button
                      onClick={() => onOpenMatch(opp.match_key)}
                      className="text-left text-sm font-semibold text-white hover:text-emerald-400 transition"
                    >
                      {opp.home} – {opp.away}
                    </button>
                    <div className="mt-0.5 flex flex-wrap items-center gap-2 text-[11px] text-slate-400">
                      <span>{opp.league || "Compétition"}</span>
                      <span>•</span>
                      <span>{formatKickoff(opp.kickoff)}</span>
                    </div>
                  </div>

                  {/* Selection Box */}
                  <div className="mt-3 rounded-lg border border-slate-800 bg-[#080B10] p-2.5">
                    <div className="flex items-center justify-between gap-2">
                      <div>
                        <div className="text-[10px] uppercase tracking-wider text-slate-500">
                          {MARKET_NAMES[opp.market] || opp.market}
                          {opp.ep_included && (
                            <span className="ml-1.5 rounded bg-emerald-500/15 px-1 py-0.5 text-[9px] font-semibold text-emerald-300">
                              Early Payout +2
                            </span>
                          )}
                        </div>
                        <div className="mt-0.5 text-sm font-semibold text-slate-100">
                          {formatOutcome(opp.outcome, opp.home, opp.away, opp.line)}
                        </div>
                      </div>
                      <div className="text-right">
                        <div className="text-[11px] font-medium text-slate-400">{opp.bookmaker_label}</div>
                        <div className="font-mono text-xl font-bold text-white">{opp.book_odds.toFixed(2)}</div>
                      </div>
                    </div>

                    <div className="mt-2 flex items-center justify-between border-t border-slate-800/80 pt-2 text-[11px]">
                      <span className="text-slate-400">
                        Cote juste : <strong className="font-mono text-slate-200">{opp.fair_odds.toFixed(2)}</strong>
                      </span>
                      <span className="text-slate-400">
                        Cote min : <strong className="font-mono text-amber-300">{opp.min_odds.toFixed(2)}</strong>
                      </span>
                    </div>

                    {/* Encadré Mise à jouer arrondie à l'euro supérieur */}
                    <div
                      className={`mt-2 flex items-center justify-between rounded-md border px-2.5 py-1.5 ${
                        stake.eur > 0
                          ? "border-emerald-500/30 bg-emerald-500/10"
                          : "border-slate-800 bg-slate-900/60"
                      }`}
                    >
                      <span className="text-[11px] text-slate-300">
                        Mise à jouer{" "}
                        <span className="text-[10px] text-slate-400">({stake.pct}% · arrondi ↑)</span>
                      </span>
                      <strong
                        className={`font-mono text-base font-bold ${
                          stake.eur > 0 ? "text-emerald-300" : "text-slate-400"
                        }`}
                      >
                        {formatWholeEur(stake.eur)}
                      </strong>
                    </div>
                  </div>

                  {/* Anti-Steam / Reasons */}
                  {opp.steam_warning && (
                    <div className="mt-2 flex items-center gap-1.5 rounded-lg border border-rose-500/30 bg-rose-500/10 px-2.5 py-1.5 text-[11px] text-rose-300">
                      <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                      <span>{opp.steam_reason || "Anti-Steam : cote française en hausse"}</span>
                    </div>
                  )}
                </div>

                {/* Action buttons */}
                <div className="mt-3 flex flex-wrap items-center gap-2 pt-1">
                  <a
                    href={opp.url}
                    target="_blank"
                    rel="noreferrer"
                    className="flex flex-1 items-center justify-center gap-1.5 rounded-lg bg-emerald-500 px-3 py-2 text-xs font-semibold text-slate-950 transition hover:bg-emerald-400"
                  >
                    <span>
                      Parier sur {opp.bookmaker === "unibet_psel" ? "Unibet" : opp.bookmaker_label}
                    </span>
                    <ExternalLink className="h-3.5 w-3.5" />
                  </a>

                  {opp.secondary_url && (
                    <a
                      href={opp.secondary_url}
                      target="_blank"
                      rel="noreferrer"
                      className="flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-800/70 px-2.5 py-2 text-xs font-medium text-slate-200 hover:bg-slate-700"
                      title="Ouvrir sur Parions Sport En Ligne"
                    >
                      <span>PSEL</span>
                      <ExternalLink className="h-3 w-3" />
                    </a>
                  )}

                  <button
                    onClick={() => handleLog(opp, stake.eur)}
                    disabled={isLogged}
                    className={`flex items-center gap-1 rounded-lg border px-2.5 py-2 text-xs font-medium transition ${
                      isLogged
                        ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                        : "border-slate-700 bg-[#080B10] text-slate-300 hover:border-slate-500 hover:text-white"
                    }`}
                  >
                    <BookmarkCheck className="h-3.5 w-3.5" />
                    <span>{isLogged ? "Noté" : "J'ai parié"}</span>
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      ) : (
        /* Dense Table View */
        <div className="overflow-x-auto rounded-xl border border-slate-800 bg-[#0F141D]">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-800 bg-[#080B10]/60 text-[11px] uppercase tracking-wider text-slate-400">
              <tr>
                <th className="px-3 py-2.5">Verdict</th>
                <th className="px-3 py-2.5">Match</th>
                <th className="px-3 py-2.5">Sélection</th>
                <th className="px-3 py-2.5">Book ANJ</th>
                <th className="px-3 py-2.5 text-right">Cote</th>
                <th className="px-3 py-2.5 text-right">Juste</th>
                <th className="px-3 py-2.5 text-right">Min</th>
                <th className="px-3 py-2.5 text-right">EV</th>
                <th className="px-3 py-2.5 text-right">Mise</th>
                <th className="px-3 py-2.5">Source / Âge</th>
                <th className="px-3 py-2.5 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {opportunities.map((opp) => {
                const stake = computeDynamicStakeEur(opp, bankroll, kellyMode);
                const badge = formatFreshnessBadge(opp.freshness_tier, opp.sharp_age_s, opp.primary_sharp);
                return (
                  <tr key={opp.id} className="hover:bg-slate-800/30">
                    <td className="px-3 py-2.5">
                      <span
                        className={`rounded px-1.5 py-0.5 font-mono text-[10px] font-bold ${
                          opp.verdict === "JOUER"
                            ? "bg-emerald-500 text-slate-950"
                            : opp.verdict === "SURVEILLER"
                            ? "bg-amber-500/20 text-amber-300"
                            : "bg-rose-500/20 text-rose-300"
                        }`}
                      >
                        {opp.verdict}
                      </span>
                    </td>
                    <td className="px-3 py-2.5">
                      <button
                        onClick={() => onOpenMatch(opp.match_key)}
                        className="font-medium text-white hover:text-emerald-400"
                      >
                        {opp.home} – {opp.away}
                      </button>
                      <div className="text-[10px] text-slate-400">
                        {SPORT_NAMES[opp.sport] || opp.sport} · {formatKickoff(opp.kickoff)}
                      </div>
                    </td>
                    <td className="px-3 py-2.5">
                      <div className="text-slate-200">{formatOutcome(opp.outcome, opp.home, opp.away, opp.line)}</div>
                      <div className="text-[10px] text-slate-400">{MARKET_NAMES[opp.market] || opp.market}</div>
                    </td>
                    <td className="px-3 py-2.5 text-slate-200">{opp.bookmaker_label}</td>
                    <td className="px-3 py-2.5 text-right font-mono font-bold text-white">{opp.book_odds.toFixed(2)}</td>
                    <td className="px-3 py-2.5 text-right font-mono text-slate-300">{opp.fair_odds.toFixed(2)}</td>
                    <td className="px-3 py-2.5 text-right font-mono text-amber-300">{opp.min_odds.toFixed(2)}</td>
                    <td className="px-3 py-2.5 text-right font-mono font-bold text-emerald-400">
                      +{(opp.raw_edge * 100).toFixed(1)}%
                    </td>
                    <td className="px-3 py-2.5 text-right font-mono font-semibold text-emerald-300">
                      {formatWholeEur(stake.eur)}
                    </td>
                    <td className="px-3 py-2.5 font-mono text-[11px] text-slate-300">{badge.text}</td>
                    <td className="px-3 py-2.5 text-right">
                      <a
                        href={opp.url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 rounded bg-emerald-500/20 px-2 py-1 text-[11px] font-semibold text-emerald-300 hover:bg-emerald-500/30"
                      >
                        Parier <ExternalLink className="h-3 w-3" />
                      </a>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
};
