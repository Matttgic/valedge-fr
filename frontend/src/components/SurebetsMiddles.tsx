import React, { useState } from "react";
import { Calculator, ExternalLink, Layers, Sparkles } from "lucide-react";
import type { MiddleOpp, Surebet } from "../types";
import { formatEur, formatKickoff, formatOutcome, MARKET_NAMES, SPORT_NAMES } from "../utils/format";

interface SurebetsMiddlesProps {
  surebets: Surebet[];
  middles: MiddleOpp[];
}

export const SurebetsMiddles: React.FC<SurebetsMiddlesProps> = ({ surebets, middles }) => {
  const [subTab, setSubTab] = useState<"surebets" | "middles">("surebets");
  const [totalStake, setTotalStake] = useState<number>(100);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-[#0F141D] p-3.5">
        <div className="flex items-center gap-2">
          <button
            onClick={() => setSubTab("surebets")}
            className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
              subTab === "surebets"
                ? "bg-emerald-500/15 text-emerald-300 ring-1 ring-emerald-500/40"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <Calculator className="h-3.5 w-3.5" />
            Surebets ANJ ({surebets.length})
          </button>
          <button
            onClick={() => setSubTab("middles")}
            className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
              subTab === "middles"
                ? "bg-cyan-500/15 text-cyan-300 ring-1 ring-cyan-500/40"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <Layers className="h-3.5 w-3.5" />
            Milieux +EV ({middles.length})
          </button>
        </div>

        <label className="flex items-center gap-2 text-xs text-slate-400">
          <span>Mise totale répartie</span>
          <div className="relative flex items-center">
            <input
              type="number"
              min={10}
              max={10000}
              step={10}
              value={totalStake}
              onChange={(e) => setTotalStake(Math.max(10, Number(e.target.value) || 100))}
              className="w-24 rounded-lg border border-slate-700 bg-[#080B10] px-2.5 py-1 pr-6 font-mono text-xs font-semibold text-white focus:border-emerald-500 focus:outline-none"
            />
            <span className="pointer-events-none absolute right-2 text-xs text-slate-400">€</span>
          </div>
        </label>
      </div>

      {subTab === "surebets" ? (
        surebets.length === 0 ? (
          <div className="rounded-xl border border-slate-800 bg-[#0F141D] px-6 py-12 text-center">
            <Calculator className="mx-auto h-8 w-8 text-slate-600" />
            <p className="mt-3 text-sm font-medium text-slate-300">Aucun surebet ANJ pur détecté à cet instant</p>
            <p className="mt-1 text-xs text-slate-500">
              Unibet &amp; Parions Sport En Ligne sont dédupliqués pour ne jamais générer de faux arbitrages.
            </p>
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-3.5 lg:grid-cols-2">
            {surebets.map((arb) => {
              const guaranteedProfit = totalStake * (arb.roi_pct / 100);
              return (
                <div key={arb.id} className="rounded-xl border border-emerald-500/30 bg-[#0F141D] p-4">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <span className="rounded bg-slate-800 px-2 py-0.5 text-[10px] font-medium text-slate-300">
                        {SPORT_NAMES[arb.sport] || arb.sport} · {MARKET_NAMES[arb.market] || arb.market}
                      </span>
                      <h3 className="mt-1.5 text-sm font-semibold text-white">
                        {arb.home} – {arb.away}
                      </h3>
                      <p className="text-[11px] text-slate-400">
                        {arb.league} · {formatKickoff(arb.kickoff)}
                      </p>
                    </div>
                    <div className="text-right">
                      <div className="font-mono text-xl font-bold text-emerald-400">+{arb.roi_pct.toFixed(2)}%</div>
                      <div className="font-mono text-xs text-emerald-300">+{formatEur(guaranteedProfit)} garanti</div>
                    </div>
                  </div>

                  <div className="mt-3 space-y-2">
                    {arb.legs.map((leg, i) => {
                      const stakeEur = (totalStake * leg.stake_pct) / 100;
                      return (
                        <div
                          key={i}
                          className="flex items-center justify-between gap-2 rounded-lg border border-slate-800 bg-[#080B10] px-3 py-2 text-xs"
                        >
                          <div>
                            <div className="font-semibold text-slate-200">
                              {formatOutcome(leg.outcome, arb.home, arb.away, arb.line)}
                            </div>
                            <div className="text-[11px] text-slate-400">{leg.bookmaker_label}</div>
                          </div>
                          <div className="flex items-center gap-3">
                            <div className="text-right font-mono">
                              <div className="font-bold text-white">@ {leg.odds.toFixed(2)}</div>
                              <div className="text-[11px] text-emerald-300">
                                Miser {formatEur(stakeEur)} ({leg.stake_pct}%)
                              </div>
                            </div>
                            <a
                              href={leg.url}
                              target="_blank"
                              rel="noreferrer"
                              className="rounded-md bg-slate-800 p-1.5 text-slate-300 hover:bg-emerald-500 hover:text-slate-950"
                            >
                              <ExternalLink className="h-3.5 w-3.5" />
                            </a>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              );
            })}
          </div>
        )
      ) : middles.length === 0 ? (
        <div className="rounded-xl border border-slate-800 bg-[#0F141D] px-6 py-12 text-center">
          <Sparkles className="mx-auto h-8 w-8 text-slate-600" />
          <p className="mt-3 text-sm font-medium text-slate-300">Aucun milieu +EV disponible actuellement</p>
          <p className="mt-1 text-xs text-slate-500">
            Les milieux +EV exploitent les écarts de lignes de totaux entre deux bookmakers ANJ évalués par Poisson / Sharp.
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-3.5 lg:grid-cols-2">
          {middles.map((m) => (
            <div key={m.id} className="rounded-xl border border-cyan-500/30 bg-[#0F141D] p-4">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <span className="rounded bg-cyan-500/15 px-2 py-0.5 text-[10px] font-medium text-cyan-300">
                    {SPORT_NAMES[m.sport] || m.sport} · {m.estimated_model}
                  </span>
                  <h3 className="mt-1.5 text-sm font-semibold text-white">
                    {m.home} – {m.away}
                  </h3>
                  <p className="text-[11px] text-slate-400">
                    {m.league} · {formatKickoff(m.kickoff)}
                  </p>
                </div>
                <div className="text-right">
                  <div className="font-mono text-xl font-bold text-cyan-400">EV +{m.ev_pct.toFixed(1)}%</div>
                  <div className="font-mono text-[11px] text-slate-300">
                    P(Milieu) {(m.middle_prob * 100).toFixed(1)}%
                  </div>
                </div>
              </div>

              <div className="mt-3 grid grid-cols-2 gap-2 text-xs">
                <a
                  href={m.over_url}
                  target="_blank"
                  rel="noreferrer"
                  className="flex items-center justify-between rounded-lg border border-slate-800 bg-[#080B10] p-2.5 hover:border-cyan-500/40"
                >
                  <div>
                    <div className="text-[10px] text-slate-400">{m.over_bookmaker_label}</div>
                    <div className="font-semibold text-white">Plus de {m.over_line}</div>
                  </div>
                  <span className="font-mono text-base font-bold text-emerald-400">{m.over_odds.toFixed(2)}</span>
                </a>

                <a
                  href={m.under_url}
                  target="_blank"
                  rel="noreferrer"
                  className="flex items-center justify-between rounded-lg border border-slate-800 bg-[#080B10] p-2.5 hover:border-cyan-500/40"
                >
                  <div>
                    <div className="text-[10px] text-slate-400">{m.under_bookmaker_label}</div>
                    <div className="font-semibold text-white">Moins de {m.under_line}</div>
                  </div>
                  <span className="font-mono text-base font-bold text-emerald-400">{m.under_odds.toFixed(2)}</span>
                </a>
              </div>

              <div className="mt-2.5 flex items-center justify-between text-[11px] font-mono text-slate-400">
                <span>Hors milieu : {m.worst_loss_pct.toFixed(2)}%</span>
                <span className="text-emerald-400">Si milieu touche : +{m.middle_win_pct.toFixed(1)}%</span>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};
