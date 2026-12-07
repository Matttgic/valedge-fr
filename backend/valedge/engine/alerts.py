"""Envoi asynchrone des alertes Sniper (Discord, Telegram, Pushover) avec déduplication 60 min."""
from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from valedge.db import Database
from valedge.models import Opportunity


class AlertDispatcher:
    def __init__(self, db: Database):
        self.db = db

    def _effective_channels(self) -> dict[str, Any]:
        cfg = self.db.get_settings()
        return {
            "enabled": bool(cfg.get("alerts_enabled")),
            "min_edge": float(cfg.get("min_edge_alert") or 0.035),
            "discord": (cfg.get("discord_webhook_url") or os.environ.get("DISCORD_WEBHOOK_URL", "")).strip(),
            "tg_token": (cfg.get("telegram_bot_token") or os.environ.get("TELEGRAM_BOT_TOKEN", "")).strip(),
            "tg_chat": (cfg.get("telegram_chat_id") or os.environ.get("TELEGRAM_CHAT_ID", "")).strip(),
            "push_user": (cfg.get("pushover_user") or os.environ.get("PUSHOVER_USER", "")).strip(),
            "push_token": (cfg.get("pushover_token") or os.environ.get("PUSHOVER_TOKEN", "")).strip(),
        }

    def _is_deduped(self, dedup_key: str, now: datetime) -> bool:
        cutoff = (now - timedelta(minutes=60)).isoformat()
        with self.db.connect() as conn:
            conn.execute("DELETE FROM alert_log WHERE sent_at < ?", (cutoff,))
            row = conn.execute("SELECT 1 FROM alert_log WHERE dedup_key = ?", (dedup_key,)).fetchone()
            return row is not None

    def _mark_sent(self, dedup_key: str, now: datetime) -> None:
        with self.db.connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO alert_log(dedup_key, sent_at) VALUES (?, ?)",
                (dedup_key, now.isoformat()),
            )

    def dispatch_opportunities(self, opportunities: list[Opportunity]) -> int:
        ch = self._effective_channels()
        if not ch["enabled"] and not (ch["discord"] or (ch["tg_token"] and ch["tg_chat"]) or (ch["push_user"] and ch["push_token"])):
            return 0
        if not ch["enabled"]:
            return 0

        now = datetime.now(UTC)
        sent = 0
        for opp in opportunities:
            if opp.verdict != "JOUER" or opp.raw_edge < ch["min_edge"]:
                continue
            dkey = f"{opp.bookmaker}|{opp.match_key}|{opp.market}|{opp.period}|{opp.line}|{opp.outcome}"
            if self._is_deduped(dkey, now):
                continue
            if self._send_one(opp, ch):
                self._mark_sent(dkey, now)
                sent += 1
            if sent >= 5:
                break
        return sent

    def send_test(self) -> dict[str, str]:
        ch = self._effective_channels()
        results: dict[str, str] = {}
        msg = "⚡ Test ValEdge FR : vos alertes Sniper ANJ sont bien connectées !"
        with httpx.Client(timeout=6.0) as client:
            if ch["discord"]:
                try:
                    r = client.post(ch["discord"], json={"content": msg})
                    results["discord"] = f"OK ({r.status_code})" if r.status_code < 300 else f"Erreur HTTP {r.status_code}"
                except Exception as exc:
                    results["discord"] = f"Erreur: {type(exc).__name__}"
            if ch["tg_token"] and ch["tg_chat"]:
                try:
                    r = client.post(
                        f"https://api.telegram.org/bot{ch['tg_token']}/sendMessage",
                        json={"chat_id": ch["tg_chat"], "text": msg},
                    )
                    results["telegram"] = f"OK ({r.status_code})" if r.status_code < 300 else f"Erreur HTTP {r.status_code}"
                except Exception as exc:
                    results["telegram"] = f"Erreur: {type(exc).__name__}"
            if ch["push_user"] and ch["push_token"]:
                try:
                    r = client.post(
                        "https://api.pushover.net/1/messages.json",
                        data={"user": ch["push_user"], "token": ch["push_token"], "message": msg, "title": "ValEdge FR"},
                    )
                    results["pushover"] = f"OK ({r.status_code})" if r.status_code < 300 else f"Erreur HTTP {r.status_code}"
                except Exception as exc:
                    results["pushover"] = f"Erreur: {type(exc).__name__}"
        if not results:
            results["info"] = "Aucun canal configuré (Discord, Telegram ou Pushover)."
        return results

    def _send_one(self, opp: Opportunity, ch: dict[str, Any]) -> bool:
        edge_pct = round(opp.raw_edge * 100, 1)
        title = f"⚡ JOUER +{edge_pct}% | {opp.home} – {opp.away}"
        body = (
            f"Book ANJ : {opp.bookmaker_label} @ {opp.book_odds:.2f} (min {opp.min_odds:.2f})\n"
            f"Sélection : {opp.market} · {opp.outcome}" + (f" ({opp.line})" if opp.line is not None else "") + "\n"
            f"Cote juste : {opp.fair_odds:.2f} ({', '.join(opp.sharp_sources)} · {opp.sharp_age_s if opp.sharp_age_s is not None else '?'}s)\n"
            f"Mise Kelly : {opp.kelly_stake_eur:.0f} € ({opp.kelly_stake_pct*100:.2f}%)\n"
            f"Lien : {opp.url}"
        )
        ok_any = False
        with httpx.Client(timeout=6.0) as client:
            if ch["discord"]:
                try:
                    r = client.post(
                        ch["discord"],
                        json={
                            "embeds": [
                                {
                                    "title": title,
                                    "description": body,
                                    "color": 1096065,
                                    "url": opp.url,
                                }
                            ]
                        },
                    )
                    if r.status_code < 300:
                        ok_any = True
                except Exception:
                    pass
            if ch["tg_token"] and ch["tg_chat"]:
                try:
                    r = client.post(
                        f"https://api.telegram.org/bot{ch['tg_token']}/sendMessage",
                        json={"chat_id": ch["tg_chat"], "text": f"{title}\n\n{body}"},
                    )
                    if r.status_code < 300:
                        ok_any = True
                except Exception:
                    pass
            if ch["push_user"] and ch["push_token"]:
                try:
                    r = client.post(
                        "https://api.pushover.net/1/messages.json",
                        data={
                            "user": ch["push_user"],
                            "token": ch["push_token"],
                            "title": title,
                            "message": body,
                            "url": opp.url,
                        },
                    )
                    if r.status_code < 300:
                        ok_any = True
                except Exception:
                    pass
        return ok_any
