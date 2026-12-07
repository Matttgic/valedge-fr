import React from "react";
import { Activity, BarChart3, Calculator, Clock, Compass, Flame, Gift, ShieldCheck } from "lucide-react";
import type { ScanSummary } from "../types";
import { formatLastAnalysis } from "../utils/format";

export type TabKey = "radar" | "arbs" | "freebets" | "comparator" | "ledger" | "health";

interface HeaderProps {
  activeTab: TabKey;
  onTabChange: (tab: TabKey) => void;
  summary: ScanSummary;
  sseConnected: boolean;
  nowMs: number;
  scanning: boolean;
}

const TABS: Array<{ key: TabKey; label: string; icon: React.ComponentType<{ className?: string }> }> = [
  { key: "radar", label: "Radar Value", icon: Flame },
  { key: "arbs", label: "Surebets & Milieux", icon: Calculator },
  { key: "freebets", label: "Freebets", icon: Gift },
  { key: "comparator", label: "Comparateur", icon: Compass },
  { key: "ledger", label: "Bilan & CLV", icon: BarChart3 },
  { key: "health", label: "Santé & Alertes", icon: Activity },
];

export const Header: React.FC<HeaderProps> = ({
  activeTab,
  onTabChange,
  summary,
  sseConnected,
  nowMs,
  scanning,
}) => {
  const lastAnalysis = formatLastAnalysis(summary.finished_at, nowMs);
  const dotClass = scanning
    ? "animate-ping bg-amber-400"
    : lastAnalysis.tone === "emerald"
    ? "bg-emerald-400"
    : lastAnalysis.tone === "amber"
    ? "bg-amber-400"
    : lastAnalysis.tone === "rose"
    ? "bg-rose-400"
    : sseConnected
    ? "bg-slate-400"
    : "bg-slate-500";
  const pillToneClass = scanning
    ? "border-amber-500/30 bg-amber-500/10 text-amber-200"
    : lastAnalysis.tone === "emerald"
    ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-200"
    : lastAnalysis.tone === "amber"
    ? "border-amber-500/30 bg-amber-500/10 text-amber-200"
    : lastAnalysis.tone === "rose"
    ? "border-rose-500/30 bg-rose-500/10 text-rose-200"
    : "border-slate-800 bg-[#0F141D] text-slate-300";
  const tooltip = `Mise à jour automatique toutes les 10 min · Dernière analyse le ${lastAnalysis.full} · Cycle #${summary.cycle_id ?? "—"} (${summary.duration_s}s)`;

  return (
    <>
      <header className="sticky top-0 z-30 border-b border-slate-800/80 bg-[#080B10]/95 backdrop-blur-md">
        <div className="mx-auto flex max-w-[1440px] items-center justify-between gap-4 px-4 py-3 sm:px-6">
          {/* Logo & Brand */}
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg border border-emerald-500/30 bg-emerald-500/10 text-emerald-400">
              <ShieldCheck className="h-5 w-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <span className="text-base font-bold tracking-tight text-white">ValEdge FR</span>
                <span className="rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-emerald-400">
                  100 % ANJ
                </span>
              </div>
              <p className="hidden text-[11px] text-slate-400 sm:block">
                Sniper Pinnacle &amp; Bourses Temps Réel · 8 Bookmakers Légaux France
              </p>
            </div>
          </div>

          {/* Navigation Desktop */}
          <nav className="hidden items-center gap-1 lg:flex">
            {TABS.map(({ key, label, icon: Icon }) => {
              const active = activeTab === key;
              return (
                <button
                  key={key}
                  onClick={() => onTabChange(key)}
                  className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                    active
                      ? "bg-emerald-500/15 text-emerald-300 ring-1 ring-emerald-500/40"
                      : "text-slate-400 hover:bg-slate-800/70 hover:text-slate-200"
                  }`}
                >
                  <Icon className="h-3.5 w-3.5" />
                  <span>{label}</span>
                  {key === "radar" && summary.opportunities_jouer > 0 && (
                    <span className="ml-0.5 rounded-full bg-emerald-500 px-1.5 py-0.2 text-[10px] font-bold text-slate-950 font-mono">
                      {summary.opportunities_jouer}
                    </span>
                  )}
                  {key === "arbs" && summary.surebets_count + summary.middles_count > 0 && (
                    <span className="ml-0.5 rounded-full bg-cyan-500/20 px-1.5 py-0.2 text-[10px] font-semibold text-cyan-300 font-mono">
                      {summary.surebets_count + summary.middles_count}
                    </span>
                  )}
                </button>
              );
            })}
          </nav>

          {/* Auto-Sync Status Pill */}
          <div className="flex items-center">
            <div
              title={tooltip}
              className={`flex items-center gap-2 rounded-lg border px-3 py-1.5 text-xs ${pillToneClass}`}
            >
              <span className={`h-2 w-2 shrink-0 rounded-full ${dotClass}`} />
              <Clock className="hidden h-3.5 w-3.5 opacity-80 sm:block" />
              <span className="hidden font-mono text-[11px] sm:inline">
                {scanning
                  ? "Synchronisation…"
                  : lastAnalysis.hm
                  ? `Auto · Mis à jour ${lastAnalysis.relative} (${lastAnalysis.hm})`
                  : "Aucune analyse"}
              </span>
              <span className="font-mono text-[11px] sm:hidden">
                {scanning ? "…" : lastAnalysis.hm ? `Auto · ${lastAnalysis.compact}` : "Aucune analyse"}
              </span>
            </div>
          </div>
        </div>

        {/* Tablet/Sub-nav */}
        <div className="flex items-center gap-1 overflow-x-auto border-t border-slate-800/60 px-4 py-1.5 lg:hidden">
          {TABS.map(({ key, label, icon: Icon }) => {
            const active = activeTab === key;
            return (
              <button
                key={key}
                onClick={() => onTabChange(key)}
                className={`flex shrink-0 items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition ${
                  active
                    ? "bg-emerald-500/15 text-emerald-300 ring-1 ring-emerald-500/30"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                <span>{label}</span>
              </button>
            );
          })}
        </div>
      </header>
    </>
  );
};
