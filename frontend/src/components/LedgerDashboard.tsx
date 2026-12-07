import React, { useEffect, useState } from "react";
import { Check, Download, Plus, RefreshCw, Trash2, TrendingUp } from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api } from "../api";
import type { LedgerResponse, UserBetsResponse } from "../types";
import { ANJ_BOOKS_ORDER, formatEur, formatOutcome, MARKET_NAMES, SPORT_NAMES } from "../utils/format";

export const LedgerDashboard: React.FC = () => {
  const [mode, setMode] = useState<"paper" | "user">("paper");
  const [verdictFilter, setVerdictFilter] = useState<string>("");
  const [ledger, setLedger] = useState<LedgerResponse | null>(null);
  const [userBets, setUserBets] = useState<UserBetsResponse | null>(null);
  const [settling, setSettling] = useState(false);

  // Add manual user bet form
  const [showAdd, setShowAdd] = useState(false);
  const [form, setForm] = useState({
    sport: "football",
    match_label: "",
    bookmaker: "Winamax",
    selection: "",
    odds: 2.0,
    stake_eur: 20,
    notes: "",
  });

  const loadAll = async () => {
    try {
      const [lRes, uRes] = await Promise.all([api.getLedger(verdictFilter || undefined), api.getUserBets()]);
      setLedger(lRes);
      setUserBets(uRes);
    } catch {
      /* ignore */
    }
  };

  useEffect(() => {
    void loadAll();
  }, [verdictFilter]);

  const handleAutoSettle = async () => {
    setSettling(true);
    try {
      await api.autoSettleLedger();
      await loadAll();
    } finally {
      setSettling(false);
    }
  };

  const handlePaperSettle = async (id: number, status: "won" | "lost" | "void") => {
    await api.settlePaper(id, status);
    await loadAll();
  };

  const handleCreateUserBet = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!form.match_label.trim() || !form.selection.trim()) return;
    await api.createUserBet(form);
    setShowAdd(false);
    setForm({ ...form, match_label: "", selection: "", notes: "" });
    await loadAll();
  };

  const exportCsv = () => {
    const rows = userBets?.bets || [];
    const header = "Date,Sport,Match,Bookmaker,Selection,Cote,Mise_EUR,Statut,Profit_EUR\n";
    const body = rows
      .map(
        (b) =>
          `"${b.created_at}","${b.sport}","${b.match_label}","${b.bookmaker}","${b.selection}",${b.odds},${b.stake_eur},${b.status},${b.profit_eur ?? ""}`
      )
      .join("\n");
    const blob = new Blob([header + body], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "valedge-mes-paris.csv";
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-[#0F141D] p-3.5">
        <div className="flex items-center gap-2">
          <button
            onClick={() => setMode("paper")}
            className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
              mode === "paper"
                ? "bg-emerald-500/15 text-emerald-300 ring-1 ring-emerald-500/40"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            Simulation Auto (Preuve CLV)
          </button>
          <button
            onClick={() => setMode("user")}
            className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
              mode === "user"
                ? "bg-cyan-500/15 text-cyan-300 ring-1 ring-cyan-500/40"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            Mes Paris Réels ({userBets?.kpis.total || 0})
          </button>
        </div>

        {mode === "paper" ? (
          <div className="flex items-center gap-2">
            <select
              value={verdictFilter}
              onChange={(e) => setVerdictFilter(e.target.value)}
              className="rounded-lg border border-slate-700 bg-[#080B10] px-2.5 py-1.5 text-xs text-slate-200"
            >
              <option value="">JOUER + SURVEILLER</option>
              <option value="JOUER">JOUER uniquement</option>
              <option value="SURVEILLER">SURVEILLER uniquement</option>
            </select>
            <button
              onClick={() => void handleAutoSettle()}
              disabled={settling}
              className="flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${settling ? "animate-spin" : ""}`} />
              Auto-régler ESPN/NHL
            </button>
          </div>
        ) : (
          <div className="flex items-center gap-2">
            <button
              onClick={exportCsv}
              className="flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700"
            >
              <Download className="h-3.5 w-3.5" />
              Export CSV
            </button>
            <button
              onClick={() => setShowAdd(!showAdd)}
              className="flex items-center gap-1.5 rounded-lg bg-emerald-500 px-3 py-1.5 text-xs font-semibold text-slate-950 hover:bg-emerald-400"
            >
              <Plus className="h-3.5 w-3.5" />
              Ajouter un pari
            </button>
          </div>
        )}
      </div>

      {mode === "paper" && ledger && (
        <>
          {/* KPIs */}
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
            <div className="rounded-xl border border-slate-800 bg-[#0F141D] p-3.5">
              <div className="text-[11px] text-slate-400">CLV Clôture (Non figée)</div>
              <div className="mt-1 font-mono text-2xl font-bold text-cyan-400">
                {ledger.kpis.avg_clv_pct !== null ? `${ledger.kpis.avg_clv_pct > 0 ? "+" : ""}${ledger.kpis.avg_clv_pct}%` : "—"}
              </div>
              <div className="text-[10px] text-slate-500">
                {ledger.kpis.clv_samples} clôtures · {ledger.kpis.clv_beat_rate_pct ?? "—"}% battues
              </div>
            </div>

            <div className="rounded-xl border border-slate-800 bg-[#0F141D] p-3.5">
              <div className="text-[11px] text-slate-400">CLV Jouable (+3 min)</div>
              <div className="mt-1 font-mono text-2xl font-bold text-emerald-400">
                {ledger.kpis.avg_playable_clv_pct !== null
                  ? `${ledger.kpis.avg_playable_clv_pct > 0 ? "+" : ""}${ledger.kpis.avg_playable_clv_pct}%`
                  : "—"}
              </div>
              <div className="text-[10px] text-slate-500">Prix réel après latence</div>
            </div>

            <div className="rounded-xl border border-slate-800 bg-[#0F141D] p-3.5">
              <div className="text-[11px] text-slate-400">ROI Réalisé</div>
              <div
                className={`mt-1 font-mono text-2xl font-bold ${
                  ledger.kpis.roi_pct >= 0 ? "text-emerald-400" : "text-rose-400"
                }`}
              >
                {ledger.kpis.roi_pct > 0 ? "+" : ""}
                {ledger.kpis.roi_pct}%
              </div>
              <div className="text-[10px] text-slate-500">
                {ledger.kpis.won}G / {ledger.kpis.lost}P / {ledger.kpis.pending} en cours
              </div>
            </div>

            <div className="rounded-xl border border-slate-800 bg-[#0F141D] p-3.5">
              <div className="text-[11px] text-slate-400">Profit (Unités % BR)</div>
              <div
                className={`mt-1 font-mono text-2xl font-bold ${
                  ledger.kpis.profit_u >= 0 ? "text-emerald-400" : "text-rose-400"
                }`}
              >
                {ledger.kpis.profit_u > 0 ? "+" : ""}
                {ledger.kpis.profit_u.toFixed(2)}u
              </div>
              <div className="text-[10px] text-slate-500">EV attendue : +{ledger.kpis.expected_u.toFixed(2)}u</div>
            </div>

            <div className="rounded-xl border border-slate-800 bg-[#0F141D] p-3.5">
              <div className="text-[11px] text-slate-400">Paris tracés</div>
              <div className="mt-1 font-mono text-2xl font-bold text-white">{ledger.kpis.total}</div>
              <div className="text-[10px] text-slate-500">Misé réglé : {ledger.kpis.staked_u.toFixed(1)}u</div>
            </div>
          </div>

          {/* Charts */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <div className="rounded-xl border border-slate-800 bg-[#0F141D] p-4">
              <h3 className="mb-3 flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
                <TrendingUp className="h-3.5 w-3.5 text-emerald-400" />
                Courbe Profit Réel vs EV Théorique (Unités)
              </h3>
              <div className="h-56 w-full">
                {ledger.curve.length > 0 ? (
                  <ResponsiveContainer width="100%" height="100%">
                    <LineChart data={ledger.curve}>
                      <CartesianGrid stroke="#1e293b" strokeDasharray="3 3" />
                      <XAxis dataKey="idx" stroke="#64748b" fontSize={10} />
                      <YAxis stroke="#64748b" fontSize={10} />
                      <Tooltip contentStyle={{ backgroundColor: "#0F141D", borderColor: "#334155", fontSize: "11px" }} />
                      <Legend wrapperStyle={{ fontSize: "11px" }} />
                      <Line type="monotone" dataKey="profit_u" name="Profit réel (u)" stroke="#10b981" strokeWidth={2} dot={false} />
                      <Line type="monotone" dataKey="expected_u" name="EV attendue (u)" stroke="#06b6d4" strokeWidth={2} strokeDasharray="4 4" dot={false} />
                    </LineChart>
                  </ResponsiveContainer>
                ) : (
                  <div className="flex h-full items-center justify-center text-xs text-slate-500">
                    En attente des premiers matchs réglés…
                  </div>
                )}
              </div>
            </div>

            <div className="rounded-xl border border-slate-800 bg-[#0F141D] p-4">
              <h3 className="mb-3 text-xs font-semibold uppercase tracking-wider text-slate-400">
                CLV moyenne par fraîcheur de référence
              </h3>
              <div className="h-56 w-full">
                {ledger.by_freshness.length > 0 ? (
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={ledger.by_freshness}>
                      <CartesianGrid stroke="#1e293b" strokeDasharray="3 3" />
                      <XAxis dataKey="tier" stroke="#64748b" fontSize={10} />
                      <YAxis stroke="#64748b" fontSize={10} unit="%" />
                      <Tooltip contentStyle={{ backgroundColor: "#0F141D", borderColor: "#334155", fontSize: "11px" }} />
                      <Bar dataKey="avg_clv_pct" name="CLV %" fill="#06b6d4" radius={[4, 4, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                ) : (
                  <div className="flex h-full items-center justify-center text-xs text-slate-500">
                    La CLV s’accumule automatiquement jusqu’au coup d’envoi.
                  </div>
                )}
              </div>
            </div>
          </div>

          {/* Paper Bets Table */}
          <div className="overflow-x-auto rounded-xl border border-slate-800 bg-[#0F141D]">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-800 bg-[#080B10]/60 text-[11px] uppercase tracking-wider text-slate-400">
                <tr>
                  <th className="px-3 py-2.5">Match</th>
                  <th className="px-3 py-2.5">Book ANJ</th>
                  <th className="px-3 py-2.5">Sélection</th>
                  <th className="px-3 py-2.5 text-right">Cote</th>
                  <th className="px-3 py-2.5 text-right">+3 min</th>
                  <th className="px-3 py-2.5 text-right">Clôture</th>
                  <th className="px-3 py-2.5 text-right">CLV</th>
                  <th className="px-3 py-2.5 text-center">Statut</th>
                  <th className="px-3 py-2.5 text-right">Règlement</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {ledger.bets.slice(0, 80).map((b) => (
                  <tr key={b.id} className="hover:bg-slate-800/30">
                    <td className="px-3 py-2.5">
                      <div className="font-medium text-white">
                        {b.home} – {b.away}
                      </div>
                      <div className="text-[10px] text-slate-400">
                        {SPORT_NAMES[b.sport] || b.sport} · {b.verdict} · {b.freshness_tier}
                      </div>
                    </td>
                    <td className="px-3 py-2.5 text-slate-300">{b.bookmaker_label}</td>
                    <td className="px-3 py-2.5">
                      <div className="text-slate-200">{formatOutcome(b.outcome, b.home, b.away, b.line)}</div>
                      <div className="text-[10px] text-slate-500">{MARKET_NAMES[b.market] || b.market}</div>
                    </td>
                    <td className="px-3 py-2.5 text-right font-mono font-semibold text-white">{b.book_odds.toFixed(2)}</td>
                    <td className="px-3 py-2.5 text-right font-mono text-slate-400">
                      {b.playable_odds ? b.playable_odds.toFixed(2) : "—"}
                    </td>
                    <td className="px-3 py-2.5 text-right font-mono text-cyan-300">
                      {b.closing_fair_prob ? (1 / b.closing_fair_prob).toFixed(2) : "—"}
                      {b.closing_frozen === 1 && <span className="ml-1 text-[9px] text-amber-400">(figé)</span>}
                    </td>
                    <td className="px-3 py-2.5 text-right font-mono font-semibold">
                      {b.clv !== null ? (
                        <span className={b.clv >= 0 ? "text-emerald-400" : "text-rose-400"}>
                          {b.clv >= 0 ? "+" : ""}
                          {(b.clv * 100).toFixed(1)}%
                        </span>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td className="px-3 py-2.5 text-center">
                      <span
                        className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                          b.status === "won"
                            ? "bg-emerald-500/20 text-emerald-300"
                            : b.status === "lost"
                            ? "bg-rose-500/20 text-rose-300"
                            : b.status === "void"
                            ? "bg-slate-700 text-slate-300"
                            : "bg-amber-500/15 text-amber-300"
                        }`}
                      >
                        {b.status === "won" ? "Gagné" : b.status === "lost" ? "Perdu" : b.status === "void" ? "Remb." : "En cours"}
                      </span>
                    </td>
                    <td className="px-3 py-2.5 text-right">
                      {b.status === "pending" ? (
                        <div className="inline-flex gap-1">
                          <button
                            onClick={() => void handlePaperSettle(b.id, "won")}
                            className="rounded bg-emerald-500/20 px-1.5 py-0.5 text-[10px] text-emerald-300 hover:bg-emerald-500/30"
                          >
                            G
                          </button>
                          <button
                            onClick={() => void handlePaperSettle(b.id, "lost")}
                            className="rounded bg-rose-500/20 px-1.5 py-0.5 text-[10px] text-rose-300 hover:bg-rose-500/30"
                          >
                            P
                          </button>
                          <button
                            onClick={() => void handlePaperSettle(b.id, "void")}
                            className="rounded bg-slate-700 px-1.5 py-0.5 text-[10px] text-slate-300 hover:bg-slate-600"
                          >
                            R
                          </button>
                        </div>
                      ) : (
                        <span className="font-mono text-[11px] text-slate-400">{b.score_text || "—"}</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}

      {mode === "user" && userBets && (
        <div className="space-y-4">
          {/* User KPIs */}
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <div className="rounded-xl border border-slate-800 bg-[#0F141D] p-3.5">
              <div className="text-[11px] text-slate-400">Profit Net Réel</div>
              <div className={`mt-1 font-mono text-2xl font-bold ${userBets.kpis.profit_eur >= 0 ? "text-emerald-400" : "text-rose-400"}`}>
                {formatEur(userBets.kpis.profit_eur)}
              </div>
            </div>
            <div className="rounded-xl border border-slate-800 bg-[#0F141D] p-3.5">
              <div className="text-[11px] text-slate-400">ROI Réel</div>
              <div className="mt-1 font-mono text-2xl font-bold text-white">{userBets.kpis.roi_pct}%</div>
            </div>
            <div className="rounded-xl border border-slate-800 bg-[#0F141D] p-3.5">
              <div className="text-[11px] text-slate-400">Total Misé (réglés)</div>
              <div className="mt-1 font-mono text-2xl font-bold text-slate-200">{formatEur(userBets.kpis.staked_eur)}</div>
            </div>
            <div className="rounded-xl border border-slate-800 bg-[#0F141D] p-3.5">
              <div className="text-[11px] text-slate-400">Bilan Paris</div>
              <div className="mt-1 font-mono text-lg font-bold text-slate-200">
                {userBets.kpis.won}G / {userBets.kpis.lost}P ({userBets.kpis.pending} en cours)
              </div>
            </div>
          </div>

          {showAdd && (
            <form onSubmit={(e) => void handleCreateUserBet(e)} className="grid grid-cols-1 gap-3 rounded-xl border border-emerald-500/30 bg-[#0F141D] p-4 sm:grid-cols-3">
              <input
                placeholder="Match (ex: PSG vs Lens)"
                value={form.match_label}
                onChange={(e) => setForm({ ...form, match_label: e.target.value })}
                className="rounded-lg border border-slate-700 bg-[#080B10] px-3 py-1.5 text-xs text-white"
                required
              />
              <input
                placeholder="Sélection (ex: PSG 1N2)"
                value={form.selection}
                onChange={(e) => setForm({ ...form, selection: e.target.value })}
                className="rounded-lg border border-slate-700 bg-[#080B10] px-3 py-1.5 text-xs text-white"
                required
              />
              <select
                value={form.bookmaker}
                onChange={(e) => setForm({ ...form, bookmaker: e.target.value })}
                className="rounded-lg border border-slate-700 bg-[#080B10] px-3 py-1.5 text-xs text-white"
              >
                {ANJ_BOOKS_ORDER.map((b) => (
                  <option key={b.key} value={b.label}>
                    {b.label}
                  </option>
                ))}
              </select>
              <input
                type="number"
                step="0.01"
                min="1.01"
                value={form.odds}
                onChange={(e) => setForm({ ...form, odds: Number(e.target.value) })}
                placeholder="Cote"
                className="rounded-lg border border-slate-700 bg-[#080B10] px-3 py-1.5 font-mono text-xs text-white"
              />
              <input
                type="number"
                step="1"
                min="1"
                value={form.stake_eur}
                onChange={(e) => setForm({ ...form, stake_eur: Number(e.target.value) })}
                placeholder="Mise €"
                className="rounded-lg border border-slate-700 bg-[#080B10] px-3 py-1.5 font-mono text-xs text-white"
              />
              <button type="submit" className="flex items-center justify-center gap-1 rounded-lg bg-emerald-500 px-3 py-1.5 text-xs font-semibold text-slate-950">
                <Check className="h-3.5 w-3.5" />
                Enregistrer
              </button>
            </form>
          )}

          <div className="overflow-x-auto rounded-xl border border-slate-800 bg-[#0F141D]">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-800 bg-[#080B10]/60 text-[11px] uppercase tracking-wider text-slate-400">
                <tr>
                  <th className="px-3 py-2.5">Match</th>
                  <th className="px-3 py-2.5">Book ANJ</th>
                  <th className="px-3 py-2.5">Sélection</th>
                  <th className="px-3 py-2.5 text-right">Cote</th>
                  <th className="px-3 py-2.5 text-right">Mise</th>
                  <th className="px-3 py-2.5 text-right">Gain</th>
                  <th className="px-3 py-2.5 text-right">Statut</th>
                  <th className="px-3 py-2.5 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {userBets.bets.map((b) => (
                  <tr key={b.id} className="hover:bg-slate-800/30">
                    <td className="px-3 py-2.5 font-medium text-white">{b.match_label}</td>
                    <td className="px-3 py-2.5 text-slate-300">{b.bookmaker}</td>
                    <td className="px-3 py-2.5 text-slate-200">{b.selection}</td>
                    <td className="px-3 py-2.5 text-right font-mono">{b.odds.toFixed(2)}</td>
                    <td className="px-3 py-2.5 text-right font-mono">{formatEur(b.stake_eur)}</td>
                    <td className="px-3 py-2.5 text-right font-mono font-semibold">
                      {b.profit_eur !== null ? (
                        <span className={b.profit_eur >= 0 ? "text-emerald-400" : "text-rose-400"}>
                          {formatEur(b.profit_eur)}
                        </span>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td className="px-3 py-2.5 text-right">
                      <select
                        value={b.status}
                        onChange={(e) => {
                          void api.updateUserBet(b.id, { status: e.target.value as "pending" | "won" | "lost" | "void" }).then(loadAll);
                        }}
                        className="rounded border border-slate-700 bg-[#080B10] px-2 py-1 text-[11px] text-slate-200"
                      >
                        <option value="pending">En cours</option>
                        <option value="won">Gagné</option>
                        <option value="lost">Perdu</option>
                        <option value="void">Remboursé</option>
                      </select>
                    </td>
                    <td className="px-3 py-2.5 text-right">
                      <button
                        onClick={() => void api.deleteUserBet(b.id).then(loadAll)}
                        className="rounded p-1 text-slate-500 hover:bg-rose-500/15 hover:text-rose-400"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
};
