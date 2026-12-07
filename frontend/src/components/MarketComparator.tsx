import React, { useEffect, useState } from "react";
import { Search, SlidersHorizontal } from "lucide-react";
import { api } from "../api";
import type { MatchComparatorItem } from "../types";
import { ANJ_BOOKS_ORDER, formatKickoff, formatOutcome, MARKET_NAMES, SPORT_NAMES } from "../utils/format";

interface MarketComparatorProps {
  onOpenMatch: (matchKey: string) => void;
}

export const MarketComparator: React.FC<MarketComparatorProps> = ({ onOpenMatch }) => {
  const [matches, setMatches] = useState<MatchComparatorItem[]>([]);
  const [query, setQuery] = useState("");
  const [sport, setSport] = useState("");
  const [loading, setLoading] = useState(false);

  const load = async () => {
    setLoading(true);
    try {
      const qs = new URLSearchParams({ limit: "60" });
      if (sport) qs.set("sport", sport);
      if (query.trim()) qs.set("q", query.trim());
      const res = await api.getMatches(qs);
      setMatches(res.items);
    } catch {
      setMatches([]);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    const t = setTimeout(() => {
      void load();
    }, 200);
    return () => clearTimeout(t);
  }, [query, sport]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-[#0F141D] p-3.5">
        <div className="relative flex-1 min-w-[220px]">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-500" />
          <input
            type="text"
            placeholder="Rechercher une équipe, un joueur ou une ligue…"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            className="w-full rounded-lg border border-slate-700 bg-[#080B10] py-1.5 pl-9 pr-3 text-xs text-white placeholder:text-slate-500 focus:border-emerald-500 focus:outline-none"
          />
        </div>

        <div className="flex items-center gap-2">
          <SlidersHorizontal className="h-3.5 w-3.5 text-slate-400" />
          <select
            value={sport}
            onChange={(e) => setSport(e.target.value)}
            className="rounded-lg border border-slate-700 bg-[#080B10] px-3 py-1.5 text-xs text-slate-200 focus:border-emerald-500 focus:outline-none"
          >
            <option value="">Tous les sports</option>
            {Object.entries(SPORT_NAMES).map(([k, lbl]) => (
              <option key={k} value={k}>
                {lbl}
              </option>
            ))}
          </select>
        </div>
      </div>

      {loading && matches.length === 0 ? (
        <div className="rounded-xl border border-slate-800 bg-[#0F141D] p-10 text-center text-xs text-slate-400">
          Chargement de la matrice ANJ…
        </div>
      ) : matches.length === 0 ? (
        <div className="rounded-xl border border-slate-800 bg-[#0F141D] p-10 text-center text-xs text-slate-400">
          Aucun match trouvé pour cette recherche.
        </div>
      ) : (
        <div className="space-y-3">
          {matches.slice(0, 35).map((m) => {
            const mainMkt =
              m.markets.find((mk) => mk.market === "RESULTAT_1N2" && mk.period === "MATCH") ||
              m.markets.find((mk) => mk.market === "VAINQUEUR" && mk.period === "MATCH") ||
              m.markets[0];
            if (!mainMkt) return null;
            const outcomesOrder = Object.keys(mainMkt.outcomes);

            return (
              <div key={m.match_key} className="rounded-xl border border-slate-800 bg-[#0F141D] p-3.5">
                <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] font-medium text-slate-300">
                        {SPORT_NAMES[m.sport] || m.sport}
                      </span>
                      <span className="text-[11px] text-slate-400">{m.league}</span>
                      {m.has_sharp && (
                        <span className="rounded bg-cyan-500/15 px-1.5 py-0.5 text-[10px] font-semibold text-cyan-300">
                          Sharp calibré
                        </span>
                      )}
                    </div>
                    <button
                      onClick={() => onOpenMatch(m.match_key)}
                      className="mt-1 text-sm font-semibold text-white hover:text-emerald-400"
                    >
                      {m.home} – {m.away}
                    </button>
                  </div>
                  <div className="flex items-center gap-3">
                    <span className="text-xs text-slate-400">{formatKickoff(m.kickoff)}</span>
                    <button
                      onClick={() => onOpenMatch(m.match_key)}
                      className="rounded-lg border border-slate-700 bg-slate-800/70 px-2.5 py-1 text-[11px] font-medium text-slate-200 hover:border-emerald-500/40 hover:text-emerald-300"
                    >
                      {m.markets.length} marchés &amp; graphique →
                    </button>
                  </div>
                </div>

                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead>
                      <tr className="border-b border-slate-800/70 text-[10px] uppercase tracking-wider text-slate-500">
                        <th className="py-1.5 pr-3">{MARKET_NAMES[mainMkt.market] || mainMkt.market}</th>
                        <th className="px-2 py-1.5 text-right text-cyan-400">Cote Juste</th>
                        {ANJ_BOOKS_ORDER.map((b) => (
                          <th key={b.key} className="px-2 py-1.5 text-right">
                            {b.label}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800/40">
                      {outcomesOrder.map((oc) => {
                        const fair = mainMkt.fair[oc];
                        const bkMap = mainMkt.outcomes[oc] || {};
                        const bestOdds = Math.max(0, ...Object.values(bkMap).map((v) => v.odds));

                        return (
                          <tr key={oc}>
                            <td className="py-1.5 pr-3 font-medium text-slate-200">
                              {formatOutcome(oc, m.home, m.away, mainMkt.line)}
                            </td>
                            <td className="px-2 py-1.5 text-right font-mono font-semibold text-cyan-300">
                              {fair ? fair.fair_odds.toFixed(2) : "—"}
                            </td>
                            {ANJ_BOOKS_ORDER.map((b) => {
                              const cell = bkMap[b.key];
                              if (!cell) {
                                return (
                                  <td key={b.key} className="px-2 py-1.5 text-right font-mono text-slate-600">
                                    —
                                  </td>
                                );
                              }
                              const isBest = cell.odds === bestOdds && bestOdds > 0;
                              const isValue = fair ? cell.odds * fair.fair_prob - 1 >= 0.03 : false;
                              return (
                                <td key={b.key} className="px-2 py-1.5 text-right font-mono">
                                  <a
                                    href={cell.url}
                                    target="_blank"
                                    rel="noreferrer"
                                    className={`inline-block rounded px-1.5 py-0.5 transition ${
                                      isValue
                                        ? "bg-emerald-500/20 font-bold text-emerald-300 ring-1 ring-emerald-500/40"
                                        : isBest
                                        ? "bg-slate-800 font-semibold text-white"
                                        : "text-slate-400 hover:text-slate-200"
                                    }`}
                                  >
                                    {cell.odds.toFixed(2)}
                                  </a>
                                </td>
                              );
                            })}
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};
