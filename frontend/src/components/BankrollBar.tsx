import React from "react";
import { Filter, Wallet } from "lucide-react";
import { ANJ_BOOKS_ORDER, SPORT_NAMES } from "../utils/format";

interface BankrollBarProps {
  bankroll: number;
  onBankrollChange: (v: number) => void;
  kellyMode: "0.125" | "0.167" | "0.25" | "fixed1";
  onKellyModeChange: (m: "0.125" | "0.167" | "0.25" | "fixed1") => void;
  sportFilter: string;
  onSportFilterChange: (s: string) => void;
  bookFilter: string;
  onBookFilterChange: (b: string) => void;
  verdictMode: "jouer" | "jouer_surv" | "all";
  onVerdictModeChange: (v: "jouer" | "jouer_surv" | "all") => void;
  minEdge: number;
  onMinEdgeChange: (e: number) => void;
}

export const BankrollBar: React.FC<BankrollBarProps> = ({
  bankroll,
  onBankrollChange,
  kellyMode,
  onKellyModeChange,
  sportFilter,
  onSportFilterChange,
  bookFilter,
  onBookFilterChange,
  verdictMode,
  onVerdictModeChange,
  minEdge,
  onMinEdgeChange,
}) => {
  return (
    <div className="rounded-xl border border-slate-800/80 bg-[#0F141D] p-3.5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        {/* Bankroll + Kelly */}
        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-2 text-xs text-slate-400">
            <Wallet className="h-3.5 w-3.5 text-emerald-400" />
            <span>Bankroll</span>
            <div className="relative flex items-center">
              <input
                type="number"
                min={50}
                max={1000000}
                step={50}
                value={bankroll}
                onChange={(e) => onBankrollChange(Math.max(50, Number(e.target.value) || 1000))}
                className="w-24 rounded-lg border border-slate-700 bg-[#080B10] px-2.5 py-1 pr-6 font-mono text-xs font-semibold text-white focus:border-emerald-500 focus:outline-none"
              />
              <span className="pointer-events-none absolute right-2 text-xs text-slate-400">€</span>
            </div>
          </label>

          <label className="flex items-center gap-2 text-xs text-slate-400">
            <span>Mise</span>
            <select
              value={kellyMode}
              onChange={(e) => onKellyModeChange(e.target.value as "0.125" | "0.167" | "0.25" | "fixed1")}
              className="rounded-lg border border-slate-700 bg-[#080B10] px-2.5 py-1 text-xs font-medium text-slate-200 focus:border-emerald-500 focus:outline-none"
            >
              <option value="0.125">Kelly ⅛ corrigé (Recommandé)</option>
              <option value="0.167">Kelly ⅙ corrigé</option>
              <option value="0.25">Kelly ¼ (Dynamique)</option>
              <option value="fixed1">Mise fixe 1 %</option>
            </select>
          </label>
        </div>

        {/* Filtres rapides */}
        <div className="flex flex-wrap items-center gap-2">
          <Filter className="hidden h-3.5 w-3.5 text-slate-500 sm:block" />

          <select
            value={verdictMode}
            onChange={(e) => onVerdictModeChange(e.target.value as "jouer" | "jouer_surv" | "all")}
            className="rounded-lg border border-slate-700 bg-[#080B10] px-2.5 py-1 text-xs font-medium text-slate-200 focus:border-emerald-500 focus:outline-none"
          >
            <option value="jouer">Verdict : JOUER uniquement</option>
            <option value="jouer_surv">JOUER + SURVEILLER</option>
            <option value="all">Tout voir (incl. Pièges / Anti-Steam)</option>
          </select>

          <select
            value={sportFilter}
            onChange={(e) => onSportFilterChange(e.target.value)}
            className="rounded-lg border border-slate-700 bg-[#080B10] px-2.5 py-1 text-xs text-slate-200 focus:border-emerald-500 focus:outline-none"
          >
            <option value="">Tous sports</option>
            {Object.entries(SPORT_NAMES).map(([k, lbl]) => (
              <option key={k} value={k}>
                {lbl}
              </option>
            ))}
          </select>

          <select
            value={bookFilter}
            onChange={(e) => onBookFilterChange(e.target.value)}
            className="rounded-lg border border-slate-700 bg-[#080B10] px-2.5 py-1 text-xs text-slate-200 focus:border-emerald-500 focus:outline-none"
          >
            <option value="">Tous books ANJ</option>
            {ANJ_BOOKS_ORDER.map((b) => (
              <option key={b.key} value={b.key}>
                {b.label}
              </option>
            ))}
          </select>

          <label className="flex items-center gap-1.5 text-xs text-slate-400">
            <span>EV ≥</span>
            <input
              type="number"
              min={0}
              max={50}
              step={0.5}
              value={minEdge}
              onChange={(e) => onMinEdgeChange(Math.max(0, Number(e.target.value) || 0))}
              className="w-14 rounded-lg border border-slate-700 bg-[#080B10] px-2 py-1 font-mono text-xs text-slate-200 focus:border-emerald-500 focus:outline-none"
            />
            <span>%</span>
          </label>
        </div>
      </div>
    </div>
  );
};
