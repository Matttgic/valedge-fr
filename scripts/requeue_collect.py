#!/usr/bin/env python3
"""Relance automatique du workflow collect.yml toutes les 10 minutes."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time


def _run_gh(*args: str) -> tuple[int, str, str]:
    proc = subprocess.run(["gh", *args], capture_output=True, text=True, check=False)
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


def _is_soft_stop(err: str) -> bool:
    return bool(re.search(r"HTTP 422|disabled|désactivé|not active", err, re.IGNORECASE))


def _is_transient(err: str) -> bool:
    return bool(re.search(r"HTTP 5\d\d", err)) or not re.search(r"HTTP \d{3}", err)


def main() -> int:
    repo = os.environ.get("REPO", "").strip()
    run_id_raw = os.environ.get("RUN_ID", "0").strip()
    ref = os.environ.get("REF", "main").strip() or "main"
    start_raw = os.environ.get("START_EPOCH", "").strip()
    interval_s = int(os.environ.get("INTERVAL_S", "600") or "600")

    if not repo:
        print("REPO manquant dans l'environnement.", file=sys.stderr)
        return 1

    try:
        run_id = int(run_id_raw)
    except ValueError:
        run_id = 0

    try:
        start_epoch = int(start_raw)
    except ValueError:
        start_epoch = int(time.time())

    now = int(time.time())
    wait_s = max(0, min(interval_s, start_epoch + interval_s - now))
    if wait_s > 0:
        print(f"Attente de {wait_s}s avant la prochaine collecte ({repo}@{ref})...")
        time.sleep(wait_s)

    rc, state, err = _run_gh("api", f"repos/{repo}/actions/workflows/collect.yml", "--jq", ".state")
    if rc == 0 and state and state != "active":
        print(f"Workflow collect.yml inactif ({state}) : arrêt propre.")
        return 0

    rc, runs_json, _ = _run_gh(
        "run",
        "list",
        "--repo",
        repo,
        "--workflow",
        "collect.yml",
        "--limit",
        "5",
        "--json",
        "databaseId,status",
    )
    if rc == 0 and runs_json:
        try:
            runs = json.loads(runs_json)
            for item in runs:
                rid = int(item.get("databaseId") or 0)
                st = str(item.get("status") or "")
                if rid > run_id and st in ("queued", "in_progress", "waiting", "pending"):
                    print(f"Un cycle plus récent (#{rid}, {st}) est déjà planifié : pas de doublon.")
                    return 0
        except (ValueError, TypeError):
            pass

    for attempt in range(1, 4):
        rc, out, err = _run_gh("workflow", "run", "collect.yml", "--repo", repo, "--ref", ref)
        if rc == 0:
            print(f"Prochaine collecte déclenchée ({out or 'OK'}).")
            return 0
        if _is_soft_stop(err):
            print(f"Arrêt propre (workflow non déclenchable) : {err}")
            return 0
        if not _is_transient(err) or attempt == 3:
            print(f"Échec définitif de relance : {err}", file=sys.stderr)
            return 1
        print(f"Erreur transitoire ({attempt}/3) : {err} — nouvelle tentative dans 15s.")
        time.sleep(15)

    return 1


if __name__ == "__main__":
    sys.exit(main())
