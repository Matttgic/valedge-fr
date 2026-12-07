import React, { useEffect, useState } from "react";
import { X } from "lucide-react";
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../api";
import type { MatchComparatorItem } from "../types";
import { ANJ_BOOKS_ORDER, formatKickoff, formatOutcome, MARKET_NAMES, SPORT_NAMES } from "../utils/format";

interface MatchDrawerProps {
  matchKey: string | null;
  onClose: () => void;
}

const BOOK_COLORS: Record<string, string> = {
  pmu: "#22c55e",
  winamax: "#ef4444",
  betclic: "#f97316",
  unibet_psel: "#10b981",
  netbet: "#eab308",
  vbet: "#ec4899",
  olybet: "#8b5cf6",
};

export const MatchDrawer: React.FC<MatchDrawerProps> = ({ matchKey, onClose }) => {
  const [match, setMatch] = useState<MatchComparatorItem | null>(null);
  const [history, setHistory] = useState<Array<{ selection_key: string; bookmaker: string; odds: number; ts: string }>>([]);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!matchKey) return;
    setLoading(true);
    api
      .getMatchDetail(matchKey)
      .then((res) => {
        setMatch(res.match);
        setHistory(res.history);
      })
      .catch(() => {
        setMatch(null);
      })
      .finally(() => setLoading(false));
  }, [matchKey]);

  if (!matchKey) return null;

  // Préparer série temporelle du marché principal (DOM) pour le graphique Anti-Steam
  const chartData: Array<Record<string, string | number>> = [];
  const booksInChart = new Set<string>();
  const domHistory = history.filter((h) => h.selection_key.endsWith("|DOM"));
  const byTs: Record<string, Record<string, string | number>> = {};
  for (const h of domHistory) {
    const labelTs = new Date(h.ts).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
    byTs[labelTs] = byTs[labelTs] || { time: labelTs };
    byTs[labelTs][h.bookmaker] = h.odds;
    booksInChart.add(h.bookmaker);
  }
  Object.values(byTs).forEach((pt) => chartData.push(pt));

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/70 backdrop-blur-sm">
      <div className="flex h-full w-full max-w-3xl flex-col overflow-y-auto border-l border-slate-800 bg-[#080B10] p-5">
        <div className="flex items-start justify-between gap-4 border-b border-slate-800 pb-4">
          <div>
            {match ? (
              <>
                <span className="rounded bg-slate-800 px-2 py-0.5 text-[10px] font-medium text-slate-300">
                  {SPORT_NAMES[match.sport] || match.sport} · {match.league}
                </span>
                <h2 className="mt-1.5 text-lg font-bold text-white">
                  {match.home} – {match.away}
                </h2>
                <p className="text-xs text-slate-400">{formatKickoff(match.kickoff)}</p>
              </>
            ) : (
              <h2 className="text-lg font-bold text-white">Détail du match</h2>
            )}
          </div>
          <button
            onClick={onClose}
            className="rounded-lg border border-slate-700 bg-[#0F141D] p-1.5 text-slate-400 hover:text-white"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {loading ? (
          <div className="py-12 text-center text-xs text-slate-400">Chargement des marchés…</div>
        ) : !match ? (
          <div className="py-12 text-center text-xs text-slate-400">Match introuvable.</div>
        ) : (
          <div className="mt-4 space-y-5">
            {chartData.length > 1 && (
              <div className="rounded-xl border border-slate-800 bg-[#0F141D] p-4">
                <h3 className="mb-3 text-xs font-semibold uppercase tracking-wider text-slate-400">
                  Évolution des cotes Domicile (Garde Anti-Steam 24h)
                </h3>
                <div className="h-48 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <LineChart data={chartData}>
                      <CartesianGrid stroke="#1e293b" strokeDasharray="3 3" />
                      <XAxis dataKey="time" stroke="#64748b" fontSize={10} />
                      <YAxis domain={["auto", "auto"]} stroke="#64748b" fontSize={10} />
                      <Tooltip
                        contentStyle={{ backgroundColor: "#0F141D", borderColor: "#334155", fontSize: "11px" }}
                      />
                      <Legend wrapperStyle={{ fontSize: "11px" }} />
                      {Array.from(booksInChart).map((bk) => (
                        <Line
                          key={bk}
                          type="monotone"
                          dataKey={bk}
                          stroke={BOOK_COLORS[bk] || "#38bdf8"}
                          strokeWidth={2}
                          dot={false}
                        />
                      ))}
                    </LineChart>
                  </ResponsiveContainer>
                </div>
              </div>
            )}

            <div className="space-y-3">
              {match.markets.map((mkt, idx) => (
                <div key={idx} className="rounded-xl border border-slate-800 bg-[#0F141D] p-3.5">
                  <div className="mb-2 flex items-center justify-between text-xs font-semibold text-slate-200">
                    <span>
                      {MARKET_NAMES[mkt.market] || mkt.market}{" "}
                      {mkt.line !== null && <span className="font-mono text-cyan-300">({mkt.line})</span>}
                    </span>
                    <span className="text-[10px] uppercase text-slate-500">{mkt.period}</span>
                  </div>

                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead>
                        <tr className="border-b border-slate-800 text-[10px] text-slate-500">
                          <th className="py-1 pr-2">Issue</th>
                          <th className="px-2 py-1 text-right text-cyan-400">Juste</th>
                          {ANJ_BOOKS_ORDER.map((b) => (
                            <th key={b.key} className="px-2 py-1 text-right">
                              {b.label}
                            </th>
                          ))}
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-800/50">
                        {Object.entries(mkt.outcomes).map(([oc, bmap]) => {
                          const fair = mkt.fair[oc];
                          return (
                            <tr key={oc}>
                              <td className="py-1.5 pr-2 font-medium text-slate-200">
                                {formatOutcome(oc, match.home, match.away, mkt.line)}
                              </td>
                              <td className="px-2 py-1.5 text-right font-mono text-cyan-300">
                                {fair ? fair.fair_odds.toFixed(2) : "—"}
                              </td>
                              {ANJ_BOOKS_ORDER.map((b) => {
                                const c = bmap[b.key];
                                const isVal = c && fair ? c.odds * fair.fair_prob - 1 >= 0.03 : false;
                                return (
                                  <td key={b.key} className="px-2 py-1.5 text-right font-mono">
                                    {c ? (
                                      <a
                                        href={c.url}
                                        target="_blank"
                                        rel="noreferrer"
                                        className={isVal ? "font-bold text-emerald-400" : "text-slate-300 hover:text-white"}
                                      >
                                        {c.odds.toFixed(2)}
                                      </a>
                                    ) : (
                                      <span className="text-slate-600">—</span>
                                    )}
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
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
