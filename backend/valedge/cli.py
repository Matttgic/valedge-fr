"""Interface CLI ValEdge FR pour tester un cycle complet ou pousser vers Cloudflare Workers."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from valedge.config import HORIZON_HOURS
from valedge.db import Database
from valedge.engine.exporter import build_ingest_payload, push_ingest_payload
from valedge.engine.scanner import ScannerEngine


def main() -> None:
    parser = argparse.ArgumentParser(prog="valedge", description="CLI ValEdge FR")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_scan = sub.add_parser("scan-once", help="Exécute un cycle complet de scan et affiche le résumé")
    p_scan.add_argument("--data-dir", default="./data", help="Dossier SQLite")
    p_scan.add_argument("--horizon", type=float, default=HORIZON_HOURS, help="Horizon en heures")
    p_scan.add_argument("--push-url", default="", help="URL d'ingestion Cloudflare Worker (/api/ingest)")
    p_scan.add_argument("--push-secret", default="", help="Secret d'ingestion (ou env VALEDGE_INGEST_SECRET)")

    args = parser.parse_args()
    if args.cmd == "scan-once":
        data_dir = Path(args.data_dir)
        data_dir.mkdir(parents=True, exist_ok=True)
        db = Database(data_dir / "valedge.db")
        scanner = ScannerEngine(db)
        summary = scanner.run_cycle(horizon_h=args.horizon)
        print("=== RÉSUMÉ DU CYCLE VALEDGE FR ===")
        print(json.dumps(summary.model_dump(mode="json"), indent=2, ensure_ascii=False))
        print("\n=== SANTÉ DES SOURCES ===")
        for src in db.list_source_health():
            status = "OK" if src["ok"] else "ERR"
            print(
                f"- {src['display_name']:28s} [{status}] quotes={src['quotes_count']:5d} "
                f"matchs={src['matches_count']:4d} lat={src['latency_ms']:5d}ms "
                f"age_med={src['age_median_s']}s err={src['last_error']}"
            )
        print(f"\nTop 10 Opportunités (total={len(scanner.opportunities)}, surebets={len(scanner.surebets)}, middles={len(scanner.middles)}):")
        for opp in scanner.opportunities[:10]:
            print(
                f"  [{opp.verdict:10s}] +{opp.raw_edge*100:5.1f}% | {opp.bookmaker_label:22s} @ {opp.book_odds:<5.2f} "
                f"(fair {opp.fair_odds:.2f}, min {opp.min_odds:.2f}) | {opp.home} vs {opp.away} | "
                f"{opp.market} {opp.outcome} {opp.line or ''} | sharps={','.join(opp.sharp_sources)} ({opp.freshness_tier})"
            )

        push_url = (args.push_url or os.environ.get("VALEDGE_PUSH_URL", "")).strip()
        if push_url:
            push_secret = (args.push_secret or os.environ.get("VALEDGE_INGEST_SECRET", "")).strip()
            if not push_secret:
                print("Erreur: --push-secret ou VALEDGE_INGEST_SECRET requis avec --push-url", file=sys.stderr)
                sys.exit(2)
            payload = build_ingest_payload(scanner, db)
            raw_kb = len(json.dumps(payload).encode("utf-8")) // 1024
            code, resp = push_ingest_payload(payload, push_url, push_secret)
            print(f"\n=== PUSH CLOUDFLARE D1 ({raw_kb} Ko) -> HTTP {code} ===")
            print(resp)
            if code >= 300:
                sys.exit(1)


if __name__ == "__main__":
    main()
