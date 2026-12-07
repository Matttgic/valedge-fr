import React, { useEffect, useState } from "react";
import { ExternalLink, Gift, RefreshCw } from "lucide-react";
import { api } from "../api";
import type { FreebetConv } from "../types";
import { ANJ_BOOKS_ORDER, formatEur, formatKickoff, formatOutcome, MARKET_NAMES, SPORT_NAMES } from "../utils/format";

export const FreebetConverter: React.FC = () => {
  const [bookmaker, setBookmaker] = useState("winamax");
  const [amount, setAmount] = useState(50);
  const [mode, setMode] = useState<"snr" | "refund_freebet" | "refund_cash">("snr");
  const [minOdds, setMinOdds] = useState(2.5);
  const [maxOdds, setMaxOdds] = useState(10.0);
  const [items, setItems] = useState<FreebetConv[]>([]);
  const [loading, setLoading] = useState(false);

  const load = async () => {
    setLoading(true);
    try {
      const qs = new URLSearchParams({
        bookmaker,
        amount: String(amount),
        mode,
        min_odds: String(minOdds),
        max_odds: String(maxOdds),
      });
      const res = await api.getFreebets(qs);
      setItems(res.items);
    } catch {
      setItems([]);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, [bookmaker, amount, mode, minOdds, maxOdds]);

  return (
    <div className="space-y-4">
      <div className="rounded-xl border border-slate-800 bg-[#0F141D] p-4">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div className="flex flex-wrap items-end gap-3">
            <label className="flex flex-col gap-1 text-xs text-slate-400">
              <span>Bookmaker du Freebet</span>
              <select
                value={bookmaker}
                onChange={(e) => setBookmaker(e.target.value)}
                className="rounded-lg border border-slate-700 bg-[#080B10] px-3 py-1.5 text-xs font-medium text-white focus:border-emerald-500 focus:outline-none"
              >
                {ANJ_BOOKS_ORDER.map((b) => (
                  <option key={b.key} value={b.key}>
                    {b.label}
                  </option>
                ))}
              </select>
            </label>

            <label className="flex flex-col gap-1 text-xs text-slate-400">
              <span>Montant (€)</span>
              <input
                type="number"
                min={5}
                max={2000}
                step={5}
                value={amount}
                onChange={(e) => setAmount(Math.max(5, Number(e.target.value) || 50))}
                className="w-24 rounded-lg border border-slate-700 bg-[#080B10] px-3 py-1.5 font-mono text-xs font-semibold text-white focus:border-emerald-500 focus:outline-none"
              />
            </label>

            <label className="flex flex-col gap-1 text-xs text-slate-400">
              <span>Type de bonus</span>
              <select
                value={mode}
                onChange={(e) => setMode(e.target.value as "snr" | "refund_freebet" | "refund_cash")}
                className="rounded-lg border border-slate-700 bg-[#080B10] px-3 py-1.5 text-xs text-white focus:border-emerald-500 focus:outline-none"
              >
                <option value="snr">Freebet classique (SNR - mise non rendue)</option>
                <option value="refund_freebet">Pari remboursé en Freebet si perdant</option>
                <option value="refund_cash">Pari remboursé en Cash si perdant</option>
              </select>
            </label>

            <label className="flex flex-col gap-1 text-xs text-slate-400">
              <span>Cote min</span>
              <input
                type="number"
                min={1.2}
                max={20}
                step={0.2}
                value={minOdds}
                onChange={(e) => setMinOdds(Number(e.target.value) || 2.0)}
                className="w-20 rounded-lg border border-slate-700 bg-[#080B10] px-2.5 py-1.5 font-mono text-xs text-white focus:border-emerald-500 focus:outline-none"
              />
            </label>

            <label className="flex flex-col gap-1 text-xs text-slate-400">
              <span>Cote max</span>
              <input
                type="number"
                min={2}
                max={40}
                step={0.5}
                value={maxOdds}
                onChange={(e) => setMaxOdds(Number(e.target.value) || 12.0)}
                className="w-20 rounded-lg border border-slate-700 bg-[#080B10] px-2.5 py-1.5 font-mono text-xs text-white focus:border-emerald-500 focus:outline-none"
              />
            </label>
          </div>

          <button
            onClick={() => void load()}
            className="flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Recalculer
          </button>
        </div>
      </div>

      {items.length === 0 ? (
        <div className="rounded-xl border border-slate-800 bg-[#0F141D] px-6 py-12 text-center">
          <Gift className="mx-auto h-8 w-8 text-slate-600" />
          <p className="mt-3 text-sm font-medium text-slate-300">
            Aucune conversion disponible pour ce filtre (ou scan initial en cours)
          </p>
          <p className="mt-1 text-xs text-slate-500">
            Pour un freebet classique SNR, privilégiez des cotes entre 3.00 et 8.00 afin de maximiser le taux de rétention (&gt; 70 %).
          </p>
        </div>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-slate-800 bg-[#0F141D]">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-800 bg-[#080B10]/60 text-[11px] uppercase tracking-wider text-slate-400">
              <tr>
                <th className="px-3.5 py-3">Match</th>
                <th className="px-3.5 py-3">Freebet sur {ANJ_BOOKS_ORDER.find((b) => b.key === bookmaker)?.label}</th>
                <th className="px-3.5 py-3">Couverture ANJ</th>
                <th className="px-3.5 py-3 text-right">Couverture totale</th>
                <th className="px-3.5 py-3 text-right">Gain garanti</th>
                <th className="px-3.5 py-3 text-right">Conversion</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {items.map((c) => (
                <tr key={c.id} className="hover:bg-slate-800/30">
                  <td className="px-3.5 py-3">
                    <div className="font-semibold text-white">
                      {c.home} – {c.away}
                    </div>
                    <div className="text-[11px] text-slate-400">
                      {SPORT_NAMES[c.sport] || c.sport} · {MARKET_NAMES[c.market] || c.market} · {formatKickoff(c.kickoff)}
                    </div>
                  </td>

                  <td className="px-3.5 py-3">
                    <a
                      href={c.target_url}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1.5 font-semibold text-emerald-300 hover:underline"
                    >
                      <span>{formatOutcome(c.target_outcome, c.home, c.away, c.line)}</span>
                      <span className="font-mono text-white">@ {c.target_odds.toFixed(2)}</span>
                      <ExternalLink className="h-3 w-3" />
                    </a>
                    <div className="text-[10px] text-slate-500">Miser {formatEur(c.freebet_amount)} en Freebet</div>
                  </td>

                  <td className="px-3.5 py-3">
                    <div className="space-y-1">
                      {c.hedge_legs.map((h, i) => (
                        <div key={i} className="flex items-center gap-2">
                          <a
                            href={h.url}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex items-center gap-1 text-slate-200 hover:text-emerald-300"
                          >
                            <span className="text-slate-400">{h.bookmaker_label}:</span>
                            <span>{formatOutcome(h.outcome, c.home, c.away, c.line)}</span>
                            <span className="font-mono">@ {h.odds.toFixed(2)}</span>
                            <ExternalLink className="h-2.5 w-2.5" />
                          </a>
                          <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-200">
                            {formatEur(h.stake_eur)}
                          </span>
                        </div>
                      ))}
                    </div>
                  </td>

                  <td className="px-3.5 py-3 text-right font-mono text-slate-300">{formatEur(c.total_hedge_eur)}</td>
                  <td className="px-3.5 py-3 text-right font-mono font-bold text-emerald-400">
                    +{formatEur(c.guaranteed_profit_eur)}
                  </td>
                  <td className="px-3.5 py-3 text-right">
                    <span
                      className={`rounded-md px-2 py-1 font-mono text-xs font-bold ${
                        c.conversion_rate_pct >= 75
                          ? "bg-emerald-500/20 text-emerald-300"
                          : "bg-cyan-500/15 text-cyan-300"
                      }`}
                    >
                      {c.conversion_rate_pct.toFixed(1)}%
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
};
