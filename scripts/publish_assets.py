#!/usr/bin/env python3
"""Publie frontend/dist vers Cloudflare Workers KV via PUT /api/admin/asset."""
from __future__ import annotations

import argparse
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

MIME_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".json": "application/json; charset=utf-8",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
    ".txt": "text/plain; charset=utf-8",
}


def publish_dist(base_url: str, dist_dir: Path, secret: str) -> None:
    if not dist_dir.is_dir():
        raise SystemExit(f"Répertoire dist introuvable : {dist_dir}")
    if not secret:
        raise SystemExit("VALEDGE_INGEST_SECRET manquant dans l'environnement")

    files = sorted(p for p in dist_dir.rglob("*") if p.is_file())
    if not files:
        raise SystemExit(f"Aucun fichier trouvé dans {dist_dir}")

    base = base_url.rstrip("/")
    for file_path in files:
        rel = "/" + file_path.relative_to(dist_dir).as_posix()
        mime = MIME_TYPES.get(file_path.suffix.lower(), "application/octet-stream")
        data = file_path.read_bytes()
        target = f"{base}/api/admin/asset?path={urllib.parse.quote(rel, safe='/')}"
        req = urllib.request.Request(
            target,
            data=data,
            method="PUT",
            headers={
                "Content-Type": mime,
                "X-ValEdge-Secret": secret,
                "User-Agent": "ValEdgeFR-AssetPublisher/1.0",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                status = resp.status
                body = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as err:
            err_body = err.read().decode("utf-8", errors="replace")
            raise SystemExit(f"Échec publication {rel}: HTTP {err.code} — {err_body}") from err
        except urllib.error.URLError as err:
            raise SystemExit(f"Échec réseau {rel}: {err.reason}") from err

        if status != 200:
            raise SystemExit(f"Échec publication {rel}: HTTP {status} — {body}")
        print(f"[OK] {rel} ({len(data)} B, {mime}) -> HTTP {status}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Publie les assets frontend/dist sur Cloudflare KV")
    parser.add_argument("--url", required=True, help="URL racine du Worker ValEdge FR")
    parser.add_argument("--dist", default="frontend/dist", help="Dossier contenant le build Vite")
    args = parser.parse_args()

    secret = os.environ.get("VALEDGE_INGEST_SECRET", "").strip()
    publish_dist(args.url, Path(args.dist), secret)
    return 0


if __name__ == "__main__":
    sys.exit(main())
