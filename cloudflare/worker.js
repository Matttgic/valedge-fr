/**
 * ValEdge FR — Cloudflare Edge Worker (API + Static Assets SPA + D1).
 */

const ANJ_BOOKMAKERS = {
  pmu: { name: "PMU", color: "#16a34a", home_url: "https://www.pmu.fr/sport/" },
  betclic: { name: "Betclic", color: "#dc2626", home_url: "https://www.betclic.fr/" },
  unibet_psel: {
    name: "Unibet / Parions Sport",
    color: "#10b981",
    home_url: "https://www.unibet.fr/sport",
    secondary_name: "Parions Sport En Ligne",
    secondary_url: "https://www.enligne.parionssport.fdj.fr/",
  },
  winamax: { name: "Winamax", color: "#ef4444", home_url: "https://www.winamax.fr/paris-sportifs" },
  netbet: { name: "NetBet", color: "#eab308", home_url: "https://www.netbet.fr/" },
  vbet: { name: "Vbet", color: "#ec4899", home_url: "https://www.vbet.fr/" },
  olybet: { name: "OlyBet", color: "#8b5cf6", home_url: "https://www.olybet.fr/sportsbook/pre-match/match" },
};

const MARKET_OUTCOMES = {
  RESULTAT_1N2: ["DOM", "NUL", "EXT"],
  VAINQUEUR: ["DOM", "EXT"],
  BOTH_TEAMS_TO_SCORE: ["YES", "NO"],
  DRAW_NO_BET: ["DOM", "EXT"],
  TOTAL: ["PLUS", "MOINS"],
  TOTAL_DOM: ["PLUS", "MOINS"],
  TOTAL_EXT: ["PLUS", "MOINS"],
  JEUX_TOTAL: ["PLUS", "MOINS"],
  SETS_TOTAL: ["PLUS", "MOINS"],
  HANDICAP: ["DOM", "EXT"],
  JEUX_HANDICAP: ["DOM", "EXT"],
  SETS_HANDICAP: ["DOM", "EXT"],
  POINTS_TOTAL: ["PLUS", "MOINS"],
  POINTS_HANDICAP: ["DOM", "EXT"],
};

const DEFAULT_SETTINGS = {
  bankroll: 1000.0,
  kelly_fraction: 0.125,
  min_edge_alert: 0.035,
  discord_webhook_url: "",
  telegram_bot_token: "",
  telegram_chat_id: "",
  pushover_user: "",
  pushover_token: "",
  alerts_enabled: false,
};

const DEFAULT_SUMMARY = {
  cycle_id: null,
  running: false,
  started_at: null,
  finished_at: null,
  duration_s: 0,
  sharp_quotes: 0,
  book_quotes: 0,
  matched_matches: 0,
  opportunities_jouer: 0,
  opportunities_surveiller: 0,
  opportunities_piege: 0,
  surebets_count: 0,
  middles_count: 0,
  sniper_refreshed: 0,
  extra: {},
};

function jsonResp(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Access-Control-Allow-Origin": "*",
      "Access-Control-Allow-Methods": "GET,POST,PUT,PATCH,DELETE,OPTIONS",
      "Access-Control-Allow-Headers": "Content-Type,X-ValEdge-Secret",
    },
  });
}

async function getSnapshot(db, key, fallback) {
  const row = await db.prepare("SELECT payload_json FROM snapshots WHERE key = ?").bind(key).first();
  if (!row || !row.payload_json) return fallback;
  try {
    return JSON.parse(row.payload_json);
  } catch {
    return fallback;
  }
}

async function putSnapshot(db, key, value, nowIso) {
  await db
    .prepare(
      "INSERT INTO snapshots(key, payload_json, updated_at) VALUES (?, ?, ?) " +
        "ON CONFLICT(key) DO UPDATE SET payload_json=excluded.payload_json, updated_at=excluded.updated_at"
    )
    .bind(key, JSON.stringify(value), nowIso)
    .run();
}

function computeFreebets(quotes, params) {
  const targetBook = params.get("bookmaker") || "winamax";
  const amount = Math.max(1, Math.min(5000, Number(params.get("amount")) || 50));
  const mode = params.get("mode") || "snr";
  const minOdds = Math.max(1.1, Number(params.get("min_odds")) || 2.0);
  const maxOdds = Math.min(50, Number(params.get("max_odds")) || 12.0);
  const retentionFactor = mode === "refund_cash" ? 1.0 : 0.72;

  const grouped = new Map();
  for (const q of quotes) {
    if (!MARKET_OUTCOMES[q.mk]) continue;
    const gKey = `${q.mk_key}|${q.mk}|${q.per}|${q.ln ?? ""}`;
    if (!grouped.has(gKey)) grouped.set(gKey, {});
    const ocMap = grouped.get(gKey);
    if (!ocMap[q.oc]) ocMap[q.oc] = [];
    ocMap[q.oc].push(q);
  }

  const results = [];
  for (const [, ocMap] of grouped.entries()) {
    const sampleArr = Object.values(ocMap)[0];
    if (!sampleArr || !sampleArr.length) continue;
    const reqOutcomes = MARKET_OUTCOMES[sampleArr[0].mk];
    if (!reqOutcomes || reqOutcomes.some((oc) => !ocMap[oc])) continue;

    for (const targetOc of reqOutcomes) {
      const cands = ocMap[targetOc].filter((q) => q.bk === targetBook && q.od >= minOdds && q.od <= maxOdds);
      if (!cands.length) continue;
      cands.sort((a, b) => b.od - a.od);
      const tq = cands[0];
      const tKo = new Date(tq.ko).getTime();

      const hedgeQuotes = [];
      let valid = true;
      for (const hoc of reqOutcomes) {
        if (hoc === targetOc) continue;
        const others = ocMap[hoc].filter(
          (q) => q.bk !== targetBook && Math.abs(new Date(q.ko).getTime() - tKo) <= 45 * 60 * 1000
        );
        if (!others.length) {
          valid = false;
          break;
        }
        others.sort((a, b) => b.od - a.od);
        hedgeQuotes.push(others[0]);
      }
      if (!valid) continue;

      const sumHedgeInv = hedgeQuotes.reduce((acc, h) => acc + 1 / h.od, 0);
      if (sumHedgeInv <= 0) continue;

      const o1 = tq.od;
      let totalHedge = 0;
      let guaranteedProfit = 0;
      let hedgeStakes = [];

      if (mode === "snr") {
        if (sumHedgeInv >= 1.0) continue;
        const targetReturn = amount * (o1 - 1.0);
        totalHedge = targetReturn * sumHedgeInv;
        guaranteedProfit = targetReturn - totalHedge;
        hedgeStakes = hedgeQuotes.map((h) => targetReturn / h.od);
      } else {
        const cVal = amount * Math.max(0.0, o1 - retentionFactor);
        totalHedge = cVal * sumHedgeInv;
        guaranteedProfit = amount * (o1 - 1.0) - totalHedge;
        if (guaranteedProfit <= 0) continue;
        hedgeStakes = hedgeQuotes.map((h) => cVal / h.od);
      }

      const convRate = (guaranteedProfit / amount) * 100.0;
      if (convRate < 20.0 || convRate > 125.0) continue;

      results.push({
        id: `${mode}_${tq.mk_key}_${tq.mk}_${tq.oc}_${tq.ln ?? ""}`,
        match_key: tq.mk_key,
        sport: tq.sp,
        league: tq.lg || "",
        home: tq.h,
        away: tq.a,
        kickoff: tq.ko,
        market: tq.mk,
        period: tq.per,
        line: tq.ln ?? null,
        mode,
        target_bookmaker: tq.bk,
        target_bookmaker_label: tq.bl,
        target_outcome: targetOc,
        target_odds: Number(o1.toFixed(3)),
        target_url: tq.u,
        target_secondary_url: tq.su ?? null,
        freebet_amount: Number(amount.toFixed(2)),
        conversion_rate_pct: Number(convRate.toFixed(2)),
        guaranteed_profit_eur: Number(guaranteedProfit.toFixed(2)),
        total_hedge_eur: Number(totalHedge.toFixed(2)),
        hedge_legs: hedgeQuotes.map((h, i) => ({
          outcome: h.oc,
          bookmaker: h.bk,
          bookmaker_label: h.bl,
          odds: Number(h.od.toFixed(3)),
          stake_eur: Number(hedgeStakes[i].toFixed(2)),
          url: h.u,
          secondary_url: h.su ?? null,
        })),
      });
    }
  }

  results.sort((a, b) => b.conversion_rate_pct - a.conversion_rate_pct);
  return results.slice(0, 50);
}

async function getSettingsRow(db) {
  const row = await db.prepare("SELECT value_json FROM settings WHERE key = 'app_config'").first();
  if (!row || !row.value_json) return { ...DEFAULT_SETTINGS };
  try {
    return { ...DEFAULT_SETTINGS, ...JSON.parse(row.value_json) };
  } catch {
    return { ...DEFAULT_SETTINGS };
  }
}

export default {
  async fetch(request, env) {
    if (request.method === "OPTIONS") {
      return jsonResp({ ok: true }, 204);
    }

    const url = new URL(request.url);
    const path = url.pathname;

    try {
      if (path === "/health") {
        const statusSnap = await getSnapshot(env.DB, "status", { summary: DEFAULT_SUMMARY });
        return jsonResp({
          status: "ok",
          version: "1.0.0-edge",
          scanner_running: false,
          last_cycle: statusSnap.summary?.cycle_id ?? null,
          updated_at: statusSnap.summary?.finished_at ?? null,
        });
      }

      if (path === "/api/meta") {
        return jsonResp({
          version: "1.0.0-edge",
          anj_bookmakers: ANJ_BOOKMAKERS,
          scan_interval_s: 600,
        });
      }

      if (path === "/api/status" && request.method === "GET") {
        const snap = await getSnapshot(env.DB, "status", { summary: DEFAULT_SUMMARY, sources: [] });
        return jsonResp({
          summary: snap.summary || DEFAULT_SUMMARY,
          sources: snap.sources || [],
          scan_interval_s: 600,
        });
      }

      if (path === "/api/stream") {
        const encoder = new TextEncoder();
        let timer = null;
        const stream = new ReadableStream({
          start(controller) {
            controller.enqueue(encoder.encode(`retry: 15000\nevent: hello\ndata: ${JSON.stringify({ ok: true })}\n\n`));
            let pings = 0;
            timer = setInterval(() => {
              pings += 1;
              try {
                if (pings <= 2) {
                  controller.enqueue(encoder.encode(": keepalive\n\n"));
                } else {
                  if (timer !== null) clearInterval(timer);
                  timer = null;
                  controller.close();
                }
              } catch {
                if (timer !== null) clearInterval(timer);
                timer = null;
              }
            }, 15000);
          },
          cancel() {
            if (timer !== null) clearInterval(timer);
            timer = null;
          },
        });
        return new Response(stream, {
          headers: {
            "Content-Type": "text/event-stream",
            "Cache-Control": "no-cache",
            "Access-Control-Allow-Origin": "*",
          },
        });
      }

      if (path === "/api/ingest" && request.method === "POST") {
        const secret = request.headers.get("X-ValEdge-Secret") || "";
        if (!env.INGEST_SECRET || secret !== env.INGEST_SECRET) {
          return jsonResp({ error: "Unauthorized" }, 401);
        }
        const body = await request.json();
        const nowIso = new Date().toISOString();
        await Promise.all([
          putSnapshot(env.DB, "status", { summary: body.summary || DEFAULT_SUMMARY, sources: body.sources || [] }, nowIso),
          putSnapshot(env.DB, "opportunities", body.opportunities || [], nowIso),
          putSnapshot(env.DB, "surebets", body.surebets || [], nowIso),
          putSnapshot(env.DB, "middles", body.middles || [], nowIso),
          putSnapshot(env.DB, "matches", (body.matches || []).slice(0, 120), nowIso),
          putSnapshot(env.DB, "freebet_quotes", (body.freebet_quotes || []).slice(0, 2000), nowIso),
          putSnapshot(env.DB, "ledger", body.ledger || {}, nowIso),
          putSnapshot(env.DB, "quote_history", body.quote_history_recent || [], nowIso),
        ]);
        return jsonResp({ ok: true, ingested_at: nowIso });
      }

      if (path === "/api/admin/asset" && request.method === "PUT") {
        const secret = request.headers.get("X-ValEdge-Secret") || "";
        if (!env.INGEST_SECRET || secret !== env.INGEST_SECRET) {
          return jsonResp({ error: "Unauthorized" }, 401);
        }
        if (!env.SITE_ASSETS) {
          return jsonResp({ error: "SITE_ASSETS KV binding missing" }, 500);
        }
        const assetPath = url.searchParams.get("path") || "";
        if (!assetPath.startsWith("/") || assetPath.length > 200) {
          return jsonResp({ error: "Invalid path query param" }, 400);
        }
        const contentType = request.headers.get("Content-Type") || "application/octet-stream";
        const buf = await request.arrayBuffer();
        await env.SITE_ASSETS.put(assetPath, buf, { metadata: { contentType } });
        if (assetPath === "/index.html") {
          const html = new TextDecoder().decode(buf);
          await putSnapshot(env.DB, "site_index_html", { html, contentType }, new Date().toISOString());
        }
        return jsonResp({ ok: true, path: assetPath, bytes: buf.byteLength, contentType });
      }

      if (path === "/api/scan" && request.method === "POST") {
        if (env.GH_DISPATCH_TOKEN) {
          const r = await fetch(
            "https://api.github.com/repos/Matttgic/valedge-fr/actions/workflows/collect.yml/dispatches",
            {
              method: "POST",
              headers: {
                Authorization: `Bearer ${env.GH_DISPATCH_TOKEN}`,
                Accept: "application/vnd.github+json",
                "User-Agent": "ValEdgeFR-Worker",
              },
              body: JSON.stringify({ ref: "main" }),
            }
          );
          if (r.status === 204 || r.ok) {
            return jsonResp({ accepted: true, message: "Collecte 11 sources déclenchée via GitHub Actions (~30s)." });
          }
        }
        return jsonResp({
          accepted: false,
          message: "La collecte automatique s'exécute toutes les 10 minutes via GitHub Actions.",
        });
      }

      if (path === "/api/opportunities" && request.method === "GET") {
        const all = await getSnapshot(env.DB, "opportunities", []);
        const sport = url.searchParams.get("sport") || "";
        const bookmaker = url.searchParams.get("bookmaker") || "";
        const verdict = url.searchParams.get("verdict") || "";
        const freshness = url.searchParams.get("freshness") || "";
        const minEdge = Number(url.searchParams.get("min_edge")) || 0;
        const includeTraps = url.searchParams.get("include_traps") === "true";

        const items = all.filter((o) => {
          if (!includeTraps && !verdict && o.verdict === "PIEGE") return false;
          if (sport && o.sport !== sport) return false;
          if (bookmaker && o.bookmaker !== bookmaker) return false;
          if (verdict && o.verdict !== verdict) return false;
          if (freshness && o.freshness_tier !== freshness) return false;
          if (o.raw_edge * 100.0 < minEdge) return false;
          return true;
        });
        return jsonResp({ items, total: items.length });
      }

      if (path === "/api/surebets" && request.method === "GET") {
        const all = await getSnapshot(env.DB, "surebets", []);
        const sport = url.searchParams.get("sport") || "";
        const items = sport ? all.filter((s) => s.sport === sport) : all;
        return jsonResp({ items, total: items.length });
      }

      if (path === "/api/middles" && request.method === "GET") {
        const all = await getSnapshot(env.DB, "middles", []);
        const sport = url.searchParams.get("sport") || "";
        const items = sport ? all.filter((m) => m.sport === sport) : all;
        return jsonResp({ items, total: items.length });
      }

      if (path === "/api/freebets" && request.method === "GET") {
        const bookmaker = url.searchParams.get("bookmaker") || "winamax";
        if (!ANJ_BOOKMAKERS[bookmaker]) {
          return jsonResp({ detail: "Bookmaker ANJ inconnu" }, 400);
        }
        const quotes = await getSnapshot(env.DB, "freebet_quotes", []);
        const items = computeFreebets(quotes, url.searchParams);
        return jsonResp({ items, total: items.length });
      }

      if (path === "/api/matches" && request.method === "GET") {
        const all = await getSnapshot(env.DB, "matches", []);
        const sport = url.searchParams.get("sport") || "";
        const q = (url.searchParams.get("q") || "").trim().toLowerCase();
        const limit = Math.min(150, Number(url.searchParams.get("limit")) || 80);

        const filtered = all.filter((m) => {
          if (sport && m.sport !== sport) return false;
          if (q && !`${m.home} ${m.away} ${m.league}`.toLowerCase().includes(q)) return false;
          return true;
        });
        return jsonResp({ items: filtered.slice(0, limit), total: filtered.length });
      }

      if (path.startsWith("/api/matches/") && request.method === "GET") {
        const matchKey = decodeURIComponent(path.slice("/api/matches/".length));
        const all = await getSnapshot(env.DB, "matches", []);
        const match = all.find((m) => m.match_key === matchKey);
        if (!match) return jsonResp({ detail: "Match introuvable" }, 404);
        const hist = await getSnapshot(env.DB, "quote_history", []);
        const matchHist = hist.filter((h) => String(h.selection_key || "").startsWith(`${matchKey}|`));
        return jsonResp({ match, history: matchHist });
      }

      if (path === "/api/ledger" && request.method === "GET") {
        const ledger = await getSnapshot(env.DB, "ledger", {
          bets: [],
          kpis: {
            total: 0,
            won: 0,
            lost: 0,
            void: 0,
            pending: 0,
            staked_u: 0,
            profit_u: 0,
            expected_u: 0,
            roi_pct: 0,
            avg_clv_pct: null,
            avg_playable_clv_pct: null,
            clv_samples: 0,
            clv_beat_rate_pct: null,
          },
          by_freshness: [],
          by_bookmaker: [],
          by_sport: [],
          curve: [],
        });
        const verdict = url.searchParams.get("verdict") || "";
        const ovRes = await env.DB.prepare("SELECT * FROM paper_overrides").all();
        const ovMap = new Map((ovRes.results || []).map((r) => [r.bet_id, r]));

        let bets = (ledger.bets || []).map((b) => {
          const ov = ovMap.get(b.id);
          if (!ov || b.status !== "pending") return b;
          const stakeU = Number(b.kelly_stake_pct) * 100.0;
          const profitU =
            ov.status === "won" ? stakeU * (Number(b.book_odds) - 1.0) : ov.status === "lost" ? -stakeU : 0.0;
          return {
            ...b,
            status: ov.status,
            score_text: ov.score_text || b.score_text,
            profit_units: Number(profitU.toFixed(4)),
            settled_at: ov.settled_at,
          };
        });
        if (verdict) {
          bets = bets.filter((b) => b.verdict === verdict);
        }
        return jsonResp({ ...ledger, bets });
      }

      if (path === "/api/ledger/auto-settle" && request.method === "POST") {
        return jsonResp({ settled: 0, message: "Auto-règlement exécuté automatiquement à chaque cycle." });
      }

      if (path.startsWith("/api/ledger/") && path.endsWith("/settle") && request.method === "POST") {
        const betId = Number(path.split("/")[3]);
        const req = await request.json();
        const nowIso = new Date().toISOString();
        await env.DB.prepare(
          "INSERT INTO paper_overrides(bet_id, status, score_text, settled_at) VALUES (?, ?, ?, ?) " +
            "ON CONFLICT(bet_id) DO UPDATE SET status=excluded.status, score_text=excluded.score_text, settled_at=excluded.settled_at"
        )
          .bind(betId, req.status, req.score_text || "", nowIso)
          .run();
        return jsonResp({ id: betId, status: req.status, settled_at: nowIso });
      }

      if (path === "/api/user-bets" && request.method === "GET") {
        const rowsRes = await env.DB.prepare("SELECT * FROM user_bets ORDER BY created_at DESC").all();
        const bets = rowsRes.results || [];
        const staked = bets.filter((r) => r.status === "won" || r.status === "lost").reduce((a, r) => a + Number(r.stake_eur), 0);
        const profit = bets.filter((r) => r.status === "won" || r.status === "lost").reduce((a, r) => a + Number(r.profit_eur || 0), 0);
        return jsonResp({
          bets,
          kpis: {
            total: bets.length,
            pending: bets.filter((r) => r.status === "pending").length,
            won: bets.filter((r) => r.status === "won").length,
            lost: bets.filter((r) => r.status === "lost").length,
            staked_eur: Number(staked.toFixed(2)),
            profit_eur: Number(profit.toFixed(2)),
            roi_pct: staked > 0 ? Number(((profit / staked) * 100).toFixed(2)) : 0,
          },
        });
      }

      if (path === "/api/user-bets" && request.method === "POST") {
        const p = await request.json();
        const nowIso = new Date().toISOString();
        const res = await env.DB.prepare(
          "INSERT INTO user_bets(created_at, sport, match_label, bookmaker, selection, odds, stake_eur, fair_prob, notes, url) " +
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING *"
        )
          .bind(
            nowIso,
            p.sport || "football",
            p.match_label,
            p.bookmaker,
            p.selection,
            Number(p.odds),
            Number(p.stake_eur),
            p.fair_prob ?? null,
            p.notes || "",
            p.url || ""
          )
          .first();
        return jsonResp(res);
      }

      if (path.startsWith("/api/user-bets/") && request.method === "PATCH") {
        const id = Number(path.slice("/api/user-bets/".length));
        const cur = await env.DB.prepare("SELECT * FROM user_bets WHERE id = ?").bind(id).first();
        if (!cur) return jsonResp({ detail: "Introuvable" }, 404);
        const p = await request.json();
        const status = p.status || cur.status;
        const odds = p.odds !== undefined ? Number(p.odds) : Number(cur.odds);
        const stake = p.stake_eur !== undefined ? Number(p.stake_eur) : Number(cur.stake_eur);
        const notes = p.notes !== undefined ? p.notes : cur.notes;
        let profitEur = null;
        let settledAt = null;
        if (status === "won" || status === "lost" || status === "void") {
          profitEur = status === "won" ? Number((stake * (odds - 1)).toFixed(2)) : status === "lost" ? Number((-stake).toFixed(2)) : 0;
          settledAt = cur.settled_at || new Date().toISOString();
        }
        const upd = await env.DB.prepare(
          "UPDATE user_bets SET status=?, odds=?, stake_eur=?, notes=?, profit_eur=?, settled_at=? WHERE id=? RETURNING *"
        )
          .bind(status, odds, stake, notes, profitEur, settledAt, id)
          .first();
        return jsonResp(upd);
      }

      if (path.startsWith("/api/user-bets/") && request.method === "DELETE") {
        const id = Number(path.slice("/api/user-bets/".length));
        await env.DB.prepare("DELETE FROM user_bets WHERE id = ?").bind(id).run();
        return jsonResp({ deleted: true });
      }

      if (path === "/api/settings" && request.method === "GET") {
        return jsonResp(await getSettingsRow(env.DB));
      }

      if (path === "/api/settings" && request.method === "PUT") {
        const body = await request.json();
        const merged = { ...(await getSettingsRow(env.DB)), ...body };
        await env.DB.prepare(
          "INSERT INTO settings(key, value_json) VALUES ('app_config', ?) " +
            "ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json"
        )
          .bind(JSON.stringify(merged))
          .run();
        return jsonResp(merged);
      }

      if (path === "/api/alerts/test" && request.method === "POST") {
        const cfg = await getSettingsRow(env.DB);
        const msg = "⚡ Test ValEdge FR : vos alertes Sniper ANJ sont bien connectées !";
        const out = {};
        if (cfg.discord_webhook_url) {
          try {
            const r = await fetch(cfg.discord_webhook_url, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ content: msg }),
            });
            out.discord = r.ok ? `OK (${r.status})` : `HTTP ${r.status}`;
          } catch {
            out.discord = "Erreur réseau";
          }
        }
        if (cfg.telegram_bot_token && cfg.telegram_chat_id) {
          try {
            const r = await fetch(`https://api.telegram.org/bot${cfg.telegram_bot_token}/sendMessage`, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ chat_id: cfg.telegram_chat_id, text: msg }),
            });
            out.telegram = r.ok ? `OK (${r.status})` : `HTTP ${r.status}`;
          } catch {
            out.telegram = "Erreur réseau";
          }
        }
        if (cfg.pushover_user && cfg.pushover_token) {
          try {
            const fd = new URLSearchParams({
              user: cfg.pushover_user,
              token: cfg.pushover_token,
              title: "ValEdge FR",
              message: msg,
            });
            const r = await fetch("https://api.pushover.net/1/messages.json", { method: "POST", body: fd });
            out.pushover = r.ok ? `OK (${r.status})` : `HTTP ${r.status}`;
          } catch {
            out.pushover = "Erreur réseau";
          }
        }
        if (!Object.keys(out).length) {
          out.info = "Aucun canal configuré (Discord, Telegram ou Pushover).";
        }
        return jsonResp(out);
      }

      if (path.startsWith("/api/")) {
        return jsonResp({ detail: "Endpoint introuvable" }, 404);
      }

      // Serve React SPA from D1 (0s cache for /index.html) + Workers KV for immutable assets
      let key = path === "/" ? "/index.html" : path;
      const isSpaEntry = key === "/index.html" || (!key.startsWith("/assets/") && !key.includes("."));
      if (isSpaEntry) {
        const snap = await getSnapshot(env.DB, "site_index_html", null);
        if (snap && snap.html) {
          return new Response(snap.html, {
            status: 200,
            headers: {
              "Content-Type": snap.contentType || "text/html; charset=utf-8",
              "Cache-Control": "no-cache",
            },
          });
        }
      }
      if (env.SITE_ASSETS) {
        const isImmutable = key.startsWith("/assets/");
        let asset = await env.SITE_ASSETS.getWithMetadata(key, {
          type: "arrayBuffer",
          cacheTtl: isImmutable ? 3600 : 60,
        });
        if ((!asset || !asset.value) && !isImmutable && !key.includes(".")) {
          key = "/index.html";
          asset = await env.SITE_ASSETS.getWithMetadata(key, { type: "arrayBuffer", cacheTtl: 60 });
        }
        if (asset && asset.value) {
          const finalImmutable = key.startsWith("/assets/");
          return new Response(asset.value, {
            status: 200,
            headers: {
              "Content-Type": asset.metadata?.contentType || "application/octet-stream",
              "Cache-Control": finalImmutable ? "public, max-age=31536000, immutable" : "no-cache",
            },
          });
        }
        return new Response("Not Found", { status: 404 });
      }
      if (env.ASSETS) {
        return env.ASSETS.fetch(request);
      }
      return new Response("Not Found", { status: 404 });
    } catch (err) {
      return jsonResp({ error: err instanceof Error ? err.message : "Internal error" }, 500);
    }
  },
};
