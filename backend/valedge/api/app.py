"""Application FastAPI principale pour ValEdge FR : API REST, SSE temps réel et SPA React."""
from __future__ import annotations

import asyncio
import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from valedge import __version__
from valedge.config import ANJ_BOOKMAKERS, MARKETS_LABELS, SCAN_INTERVAL_S, SPORTS_LABELS, get_data_dir
from valedge.db import Database
from valedge.engine.scanner import ScannerEngine
from valedge.models import AlertConfig, SettlePaperRequest, UserBetCreate, UserBetUpdate


def _resolve_frontend_dist() -> Path | None:
    env_dist = os.environ.get("VALEDGE_FRONTEND_DIST", "").strip()
    candidates = [
        Path(env_dist) if env_dist else None,
        Path("/app/frontend/dist"),
        Path(__file__).resolve().parents[3] / "frontend" / "dist",
        Path.cwd() / "frontend" / "dist",
    ]
    for p in candidates:
        if p and (p / "index.html").exists():
            return p
    return None


def create_app(
    db_path: Path | str | None = None,
    start_background_scanner: bool = True,
) -> FastAPI:
    resolved_db = Path(db_path) if db_path else (get_data_dir() / "valedge.db")
    db = Database(resolved_db)
    scanner = ScannerEngine(db)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        scanner.bus.bind_loop(asyncio.get_running_loop())
        task: asyncio.Task | None = None
        if start_background_scanner:
            async def _loop():
                await asyncio.sleep(1.0)
                while True:
                    try:
                        await asyncio.to_thread(scanner.run_cycle)
                    except asyncio.CancelledError:
                        break
                    except Exception:
                        pass
                    try:
                        await asyncio.sleep(max(30, SCAN_INTERVAL_S))
                    except asyncio.CancelledError:
                        break

            task = asyncio.create_task(_loop())
        try:
            yield
        finally:
            if task:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

    app = FastAPI(title="ValEdge FR API", version=__version__, lifespan=lifespan)
    app.state.db = db
    app.state.scanner = scanner

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": __version__,
            "scanner_running": scanner._running,
            "last_cycle": scanner.summary.cycle_id,
        }

    @app.get("/api/meta")
    def meta() -> dict[str, Any]:
        return {
            "version": __version__,
            "anj_bookmakers": ANJ_BOOKMAKERS,
            "sports_labels": SPORTS_LABELS,
            "markets_labels": MARKETS_LABELS,
            "scan_interval_s": SCAN_INTERVAL_S,
        }

    @app.get("/api/status")
    def status() -> dict[str, Any]:
        summary = scanner.summary.model_dump(mode="json")
        summary["running"] = scanner._running
        return {
            "summary": summary,
            "sources": db.list_source_health(),
            "scan_interval_s": SCAN_INTERVAL_S,
        }

    @app.post("/api/scan")
    async def trigger_scan() -> dict[str, Any]:
        if scanner._running:
            return {"accepted": False, "message": "Un cycle de scan est déjà en cours."}
        asyncio.create_task(asyncio.to_thread(scanner.run_cycle))
        return {"accepted": True, "message": "Cycle de scan démarré."}

    @app.get("/api/stream")
    async def stream():
        q = scanner.bus.subscribe()

        async def _gen():
            try:
                yield f"event: hello\ndata: {json.dumps({'ok': True})}\n\n"
                while True:
                    try:
                        msg = await asyncio.wait_for(q.get(), timeout=20.0)
                        yield f"event: {msg['type']}\ndata: {json.dumps(msg)}\n\n"
                    except TimeoutError:
                        yield ": keepalive\n\n"
            finally:
                scanner.bus.unsubscribe(q)

        return StreamingResponse(_gen(), media_type="text/event-stream")

    @app.get("/api/opportunities")
    def get_opportunities(
        sport: str | None = None,
        bookmaker: str | None = None,
        verdict: str | None = None,
        freshness: str | None = None,
        min_edge: float = Query(default=0.0, ge=0.0),
        include_traps: bool = False,
    ) -> dict[str, Any]:
        with scanner._state_lock:
            items = list(scanner.opportunities)
        out = []
        for o in items:
            if not include_traps and not verdict and o.verdict == "PIEGE":
                continue
            if sport and o.sport != sport:
                continue
            if bookmaker and o.bookmaker != bookmaker:
                continue
            if verdict and o.verdict != verdict:
                continue
            if freshness and o.freshness_tier != freshness:
                continue
            if o.raw_edge * 100.0 < min_edge:
                continue
            out.append(o.model_dump(mode="json"))
        return {"items": out, "total": len(out)}

    @app.get("/api/surebets")
    def get_surebets(sport: str | None = None) -> dict[str, Any]:
        with scanner._state_lock:
            items = [s for s in scanner.surebets if not sport or s.sport == sport]
        return {"items": [s.model_dump(mode="json") for s in items], "total": len(items)}

    @app.get("/api/middles")
    def get_middles(sport: str | None = None) -> dict[str, Any]:
        with scanner._state_lock:
            items = [m for m in scanner.middles if not sport or m.sport == sport]
        return {"items": [m.model_dump(mode="json") for m in items], "total": len(items)}

    @app.get("/api/freebets")
    def get_freebets(
        bookmaker: str = Query(default="winamax"),
        amount: float = Query(default=50.0, gt=0.0, le=5000.0),
        mode: str = Query(default="snr", pattern="^(snr|refund_freebet|refund_cash)$"),
        min_odds: float = Query(default=2.0, ge=1.1),
        max_odds: float = Query(default=12.0, le=50.0),
    ) -> dict[str, Any]:
        if bookmaker not in ANJ_BOOKMAKERS:
            raise HTTPException(status_code=400, detail="Bookmaker ANJ inconnu")
        items = scanner.get_freebets(
            bookmaker=bookmaker, amount=amount, mode=mode, min_odds=min_odds, max_odds=max_odds
        )
        return {"items": [i.model_dump(mode="json") for i in items], "total": len(items)}

    @app.get("/api/matches")
    def get_matches(sport: str | None = None, q: str | None = None, limit: int = 80) -> dict[str, Any]:
        with scanner._state_lock:
            items = list(scanner.matches_index.values())
        ql = (q or "").strip().lower()
        filtered = []
        for m in items:
            if sport and m["sport"] != sport:
                continue
            if ql and ql not in f"{m['home']} {m['away']} {m['league']}".lower():
                continue
            filtered.append(m)
        filtered.sort(key=lambda m: (not m["has_sharp"], -m["books_count"], m["kickoff"]))
        return {"items": filtered[:limit], "total": len(filtered)}

    @app.get("/api/matches/{match_key:path}")
    def get_match_detail(match_key: str) -> dict[str, Any]:
        res = scanner.get_match_history(match_key)
        if not res.get("match"):
            raise HTTPException(status_code=404, detail="Match introuvable")
        return res

    @app.get("/api/ledger")
    def get_ledger(verdict: str | None = None) -> dict[str, Any]:
        return scanner.ledger.get_paper_ledger_summary(verdict_filter=verdict)

    @app.post("/api/ledger/auto-settle")
    async def run_auto_settle() -> dict[str, Any]:
        n = await asyncio.to_thread(scanner.ledger.auto_settle_pending)
        return {"settled": n}

    @app.post("/api/ledger/{bet_id}/settle")
    def settle_paper(bet_id: int, req: SettlePaperRequest) -> dict[str, Any]:
        row = scanner.ledger.settle_paper_manual(bet_id, req.status, req.score_text, req.source)
        if not row:
            raise HTTPException(status_code=404, detail="Pari paper introuvable")
        return row

    @app.get("/api/user-bets")
    def list_user_bets() -> dict[str, Any]:
        return scanner.ledger.list_user_bets()

    @app.post("/api/user-bets")
    def create_user_bet(req: UserBetCreate) -> dict[str, Any]:
        return scanner.ledger.create_user_bet(req)

    @app.patch("/api/user-bets/{bet_id}")
    def update_user_bet(bet_id: int, req: UserBetUpdate) -> dict[str, Any]:
        row = scanner.ledger.update_user_bet(bet_id, req)
        if not row:
            raise HTTPException(status_code=404, detail="Pari utilisateur introuvable")
        return row

    @app.delete("/api/user-bets/{bet_id}")
    def delete_user_bet(bet_id: int) -> dict[str, Any]:
        if not scanner.ledger.delete_user_bet(bet_id):
            raise HTTPException(status_code=404, detail="Pari utilisateur introuvable")
        return {"deleted": True}

    @app.get("/api/settings")
    def get_settings() -> dict[str, Any]:
        return db.get_settings()

    @app.put("/api/settings")
    def put_settings(cfg: AlertConfig) -> dict[str, Any]:
        return db.update_settings(cfg.model_dump())

    @app.post("/api/alerts/test")
    async def test_alerts() -> dict[str, str]:
        return await asyncio.to_thread(scanner.alerts.send_test)

    # Frontend SPA static serving
    dist = _resolve_frontend_dist()
    if dist:
        assets_dir = dist / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}")
        def spa_fallback(full_path: str):
            if full_path.startswith("api/") or full_path == "health":
                raise HTTPException(status_code=404, detail="Not found")
            target = dist / full_path
            if full_path and target.is_file():
                return FileResponse(str(target))
            return FileResponse(str(dist / "index.html"))

    return app


app = create_app()
