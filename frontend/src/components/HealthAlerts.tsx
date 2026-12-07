import React, { useEffect, useState } from "react";
import { Activity, Bell, CheckCircle2, Info, Save, Send, XCircle } from "lucide-react";
import { api } from "../api";
import type { AlertConfig, SourceHealth } from "../types";

interface HealthAlertsProps {
  sources: SourceHealth[];
  browserNotifs: boolean;
  onToggleBrowserNotifs: (enabled: boolean) => void;
}

export const HealthAlerts: React.FC<HealthAlertsProps> = ({
  sources,
  browserNotifs,
  onToggleBrowserNotifs,
}) => {
  const [cfg, setCfg] = useState<AlertConfig | null>(null);
  const [saving, setSaving] = useState(false);
  const [testResult, setTestResult] = useState<Record<string, string> | null>(null);

  useEffect(() => {
    api.getSettings().then(setCfg).catch(() => {});
  }, []);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!cfg) return;
    setSaving(true);
    try {
      const updated = await api.putSettings(cfg);
      setCfg(updated);
    } finally {
      setSaving(false);
    }
  };

  const handleTest = async () => {
    const res = await api.testAlerts();
    setTestResult(res);
  };

  return (
    <div className="space-y-5">
      {/* Telemetry Grid */}
      <div className="rounded-xl border border-slate-800 bg-[#0F141D] p-4">
        <h2 className="mb-3 flex items-center gap-2 text-sm font-semibold text-white">
          <Activity className="h-4 w-4 text-emerald-400" />
          Télémétrie des Sources Temps Réel (ANJ &amp; Sharp)
        </h2>

        <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
          {sources.map((s) => {
            const isOk = Boolean(s.ok);
            return (
              <div
                key={s.source_name}
                className={`rounded-lg border p-3 ${
                  isOk ? "border-slate-800 bg-[#080B10]" : "border-rose-500/30 bg-rose-500/5"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    {isOk ? (
                      <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                    ) : (
                      <XCircle className="h-4 w-4 text-rose-400" />
                    )}
                    <span className="text-xs font-semibold text-white">{s.display_name}</span>
                  </div>
                  <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] uppercase text-slate-400">
                    {s.role === "sharp" ? "Sharp" : "ANJ"}
                  </span>
                </div>

                <div className="mt-2 flex items-center justify-between font-mono text-[11px] text-slate-400">
                  <span>{s.quotes_count.toLocaleString("fr-FR")} cotes</span>
                  <span>{s.matches_count} matchs</span>
                  <span>{s.latency_ms} ms</span>
                  {s.age_median_s !== null && <span className="text-cyan-300">âge {s.age_median_s}s</span>}
                </div>
                {s.last_error && (
                  <div className="mt-1.5 truncate text-[10px] text-rose-300">Err: {s.last_error}</div>
                )}
              </div>
            );
          })}
        </div>
      </div>

      {/* Alerts Configuration */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <form onSubmit={(e) => void handleSave(e)} className="rounded-xl border border-slate-800 bg-[#0F141D] p-4 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="flex items-center gap-2 text-sm font-semibold text-white">
              <Bell className="h-4 w-4 text-amber-400" />
              Alertes Sniper (Discord, Telegram, Pushover)
            </h2>
            {cfg && (
              <label className="flex items-center gap-2 text-xs text-slate-300">
                <input
                  type="checkbox"
                  checked={cfg.alerts_enabled}
                  onChange={(e) => setCfg({ ...cfg, alerts_enabled: e.target.checked })}
                  className="rounded border-slate-600 bg-[#080B10] text-emerald-500"
                />
                Activer l&apos;envoi
              </label>
            )}
          </div>

          {cfg && (
            <>
              <div className="space-y-2.5 text-xs">
                <label className="block">
                  <span className="text-slate-400">Discord Webhook URL</span>
                  <input
                    type="url"
                    value={cfg.discord_webhook_url}
                    onChange={(e) => setCfg({ ...cfg, discord_webhook_url: e.target.value })}
                    placeholder="https://discord.com/api/webhooks/..."
                    className="mt-1 w-full rounded-lg border border-slate-700 bg-[#080B10] px-3 py-1.5 text-xs text-white"
                  />
                </label>

                <div className="grid grid-cols-2 gap-2">
                  <label className="block">
                    <span className="text-slate-400">Telegram Bot Token</span>
                    <input
                      type="text"
                      value={cfg.telegram_bot_token}
                      onChange={(e) => setCfg({ ...cfg, telegram_bot_token: e.target.value })}
                      className="mt-1 w-full rounded-lg border border-slate-700 bg-[#080B10] px-3 py-1.5 text-xs text-white"
                    />
                  </label>
                  <label className="block">
                    <span className="text-slate-400">Telegram Chat ID</span>
                    <input
                      type="text"
                      value={cfg.telegram_chat_id}
                      onChange={(e) => setCfg({ ...cfg, telegram_chat_id: e.target.value })}
                      className="mt-1 w-full rounded-lg border border-slate-700 bg-[#080B10] px-3 py-1.5 text-xs text-white"
                    />
                  </label>
                </div>

                <div className="grid grid-cols-2 gap-2">
                  <label className="block">
                    <span className="text-slate-400">Pushover User Key</span>
                    <input
                      type="text"
                      value={cfg.pushover_user}
                      onChange={(e) => setCfg({ ...cfg, pushover_user: e.target.value })}
                      className="mt-1 w-full rounded-lg border border-slate-700 bg-[#080B10] px-3 py-1.5 text-xs text-white"
                    />
                  </label>
                  <label className="block">
                    <span className="text-slate-400">Pushover App Token</span>
                    <input
                      type="text"
                      value={cfg.pushover_token}
                      onChange={(e) => setCfg({ ...cfg, pushover_token: e.target.value })}
                      className="mt-1 w-full rounded-lg border border-slate-700 bg-[#080B10] px-3 py-1.5 text-xs text-white"
                    />
                  </label>
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 pt-2">
                <label className="flex items-center gap-2 text-xs text-slate-300">
                  <input
                    type="checkbox"
                    checked={browserNotifs}
                    onChange={(e) => onToggleBrowserNotifs(e.target.checked)}
                    className="rounded border-slate-600 bg-[#080B10]"
                  />
                  Notifications navigateur en direct (SSE)
                </label>

                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => void handleTest()}
                    className="flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700"
                  >
                    <Send className="h-3.5 w-3.5" />
                    Tester
                  </button>
                  <button
                    type="submit"
                    disabled={saving}
                    className="flex items-center gap-1 rounded-lg bg-emerald-500 px-3 py-1.5 text-xs font-semibold text-slate-950 hover:bg-emerald-400"
                  >
                    <Save className="h-3.5 w-3.5" />
                    {saving ? "Enreg…" : "Sauvegarder"}
                  </button>
                </div>
              </div>

              {testResult && (
                <div className="rounded-lg border border-slate-700 bg-[#080B10] p-2.5 font-mono text-[11px] text-slate-300">
                  {Object.entries(testResult).map(([k, v]) => (
                    <div key={k}>
                      <strong>{k}</strong>: {v}
                    </div>
                  ))}
                </div>
              )}
            </>
          )}
        </form>

        {/* Methodology & Legal Notice */}
        <div className="rounded-xl border border-slate-800 bg-[#0F141D] p-4 space-y-3 text-xs text-slate-300">
          <h2 className="flex items-center gap-2 text-sm font-semibold text-white">
            <Info className="h-4 w-4 text-cyan-400" />
            Méthodologie Quant &amp; Conformité France (ANJ)
          </h2>
          <ul className="space-y-2 text-slate-400 leading-relaxed">
            <li>
              <strong className="text-slate-200">1. Sniper Pinnacle 2 phases &amp; Bourses Live :</strong> Les bourses Matchbook
              &amp; Smarkets fournissent un carnet sans cache (0s). Pour Pinnacle, les candidats détectés sur le cache bulk sont
              revérifiés en direct sur <code className="text-cyan-300">/matchups/&#123;id&#125;/markets/straight</code> avec
              lecture de l&apos;en-tête <code className="text-cyan-300">Age</code>.
            </li>
            <li>
              <strong className="text-slate-200">2. Garde Anti-Steam :</strong> Toute cote française en hausse rapide (&ge; +1,5 % sur 10 min)
              ou contredite par la hausse d&apos;autres bookmakers ANJ est automatiquement rétrogradée en <strong className="text-rose-400">PIÈGE</strong>.
            </li>
            <li>
              <strong className="text-slate-200">3. Déduplication Unibet / Parions Sport En Ligne :</strong> Les deux marques partagent le même flux
              LVS (FDJ/Unibet) : elles comptent pour un seul opérateur afin d&apos;éviter les faux surebets et doubles mises.
            </li>
            <li>
              <strong className="text-slate-200">4. Preuve CLV non biaisée :</strong> Les clôtures Pinnacle lues moins de 20 min après la détection au même
              prix sont exclues des moyennes CLV (artefact de cache figé), et la cote réelle disponible à +3 min est tracée.
            </li>
          </ul>
          <div className="rounded-lg border border-amber-500/20 bg-amber-500/5 p-2.5 text-[11px] text-amber-200/90">
            <strong>Jeu responsable (ANJ) :</strong> Réservé aux opérateurs agréés en France. Les paris sportifs comportent des
            risques d&apos;endettement et de perte financière. Aide : <strong>Joueurs Info Service — 09 74 75 13 13</strong> (appel non surtaxé).
          </div>
        </div>
      </div>
    </div>
  );
};
