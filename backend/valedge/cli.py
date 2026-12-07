"""Interface CLI ValEdge FR pour tester un cycle complet ou lancer le serveur."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from valedge.db import Database
from valedge.engine.scanner import ScannerEngine


def main() -> None:
    parser = argparse.ArgumentParser(prog="valedge", description="CLI ValEdge FR")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_scan = sub.add_parser("scan-once", help="Exécute un cycle complet de scan et affiche le résumé")
    p_scan.add_argument("--data-dir", default="./data", help="Dossier SQLite")
    p_scan.add_argument("--horizon", type=float, default=36.0, help="Horizon en heures")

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


if __name__ == "__main__":
    main()
