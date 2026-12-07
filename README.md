# ValEdge FR — Scanner Temps Réel de Value Betting & Arbitrage (100 % ANJ France)

Plateforme autonome de détection de **Value Bets**, **Surebets**, **Milieux +EV** et **Convertisseur de Freebets** strictement réservée aux **bookmakers légaux agréés par l'Autorité Nationale des Jeux (ANJ) en France**.

🌐 **Application live** : [https://valedge-fr.matthieu-gonthier.workers.dev](https://valedge-fr.matthieu-gonthier.workers.dev)

---

## Architecture Hybride Edge (Cloudflare Workers + D1 + KV + GitHub Actions)

- **Interface & API Edge (`cloudflare/worker.js`)** : déployées sur Cloudflare Workers (`valedge-fr.matthieu-gonthier.workers.dev`), stockant les instantanés live, le journal des paris utilisateur et les réglages dans **Cloudflare D1 (`valedge-fr-db`)** et les fichiers SPA React dans **Workers KV (`valedge-fr-assets`)**.
- **Collecte continue (`.github/workflows/collect.yml`)** : exécute toutes les **10 minutes** un scan complet des **11 flux** (4 sharp + 7 ANJ couvrant 8 marques), met à jour la preuve CLV et pousse le snapshot JSON vers `/api/ingest`.
- **Déploiement continu frontend (`scripts/publish_assets.py`)** : à chaque push sur `main`, le bundle React compilé est publié vers KV via `PUT /api/admin/asset`.

---

## Architecture Scientifique & Anti-Pièges

L'analyse empirique des scanners classiques montre que deux biais détruisent l'espérance de gain : les **faux écarts sur cache sharp périmé** et le **contre-steam (cotes françaises qui viennent de monter)**. **ValEdge FR** intègre nativement les contre-mesures suivantes :

1. **Sniper Pinnacle en 2 phases** :
   - *Phase 1 (Bulk)* : collecte rapide des marchés par sport sur l'API guest Pinnacle.
   - *Phase 2 (Sniper Live)* : tout match affichant un écart candidat $\ge 2{,}0\%$ est immédiatement ré-interrogé via `/0.1/matchups/{id}/markets/straight` avec mesure exacte de l'en-tête HTTP `Age` / `Date - last-modified`.
2. **Bourses d'échange temps réel (0 s de cache)** :
   - **Matchbook Exchange** (`cf=DYNAMIC`) & **Smarkets Exchange** (v3 Back/Lay), filtrés sur le spread ($\le 6\%$) et la liquidité disponible ($\ge 15\,\text{€}$).
   - **Polymarket Sports** utilisé uniquement comme signal de corroboration multi-sources (jamais déclencheur solo).
3. **Garde Anti-Steam** :
   - Historique glissant en SQLite WAL (`quote_history`) : si la cote française a monté de $\ge +1{,}5\%$ dans les 10 dernières minutes ou si $\ge 2$ autres bookmakers ANJ montent sur 15 minutes, l'opportunité est automatiquement déclassée en **PIÈGE**.
4. **Déduplication Unibet / Parions Sport En Ligne** :
   - Unibet.fr et Parions Sport En Ligne (FDJ) partagent le même flux LVS : ils sont traités comme une source unique (`unibet_psel`) avec liens directs vers **les deux opérateurs**, évitant ainsi tout faux surebet ou double mise Kelly.
5. **Preuve CLV non biaisée (Paper Ledger)** :
   - Enregistrement automatique de chaque signal `JOUER` / `SURVEILLER`, suivi de la cote réellement jouable à `+3 min`, exclusion des clôtures Pinnacle figées (`< 20 min` au même prix), et auto-règlement gratuit via ESPN Scoreboard & NHL Official API.

---

## Bookmakers Légaux ANJ Couverts (7 flux / 8 marques)

| Flux | Bookmaker(s) ANJ | Transport |
|---|---|---|
| `pmu` | **PMU.fr** | API publique Kambi (`pmusportsfr`) |
| `betclic` | **Betclic.fr** | API gRPC-web protobuf |
| `unibet_psel` | **Unibet.fr / Parions Sport En Ligne** | API LVS unifiée (`HsToken`) |
| `winamax` | **Winamax.fr** | WebSocket Socket.IO (`curl_cffi`) |
| `netbet` | **NetBet.fr** | Extraction lecture seule `window.__NUXT__` |
| `vbet` | **Vbet.fr** | WebSocket BetConstruct Swarm (`site_id=277`) |
| `olybet` | **OlyBet.fr** | WebSocket BetConstruct Swarm (`site_id=18769041`) |

*Exclusion stricte du périmètre hors ANJ : aucun bookmaker étranger, aucun marché corners/cartons/pair-impair.*

---

## Modèle Mathématique

- **Retrait de marge (Devigging)** : méthode *Power* ($\sum (1/o_i)^k = 1$ via Newton-Raphson) + milieu Back/Lay sur bourses.
- **Avantage corrigé & Kelly** : $\text{EV}_{\text{eff}} = \max(0,\, 0{,}72 \cdot \text{EV}_{\text{brut}} - 0{,}012)$, mise **Kelly $\frac{1}{8}$** modulée par le nombre de sources sharp concordantes et plafonnée à **5 % par ticket et par match**.
- **Matching strict** : normalisation FR→EN, gestion des initiales tennis, égalité stricte des drapeaux féminins (`(F)`, `Women`, `Femmes`) et réserves/jeunes (`U21`, `B`/`II`).

---

## Lancement Local

```bash
# Backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt pytest ruff
pip install --no-deps -e .
pytest -v tests/

# Tester un cycle complet en CLI
python -m valedge.cli scan-once --data-dir ./data

# Frontend
cd frontend && npm install && npm run build && cd ..

# Lancer le serveur complet (API + SSE + Frontend)
uvicorn valedge.api.app:app --host 0.0.0.0 --port 8000
```

## Déploiement Docker

```bash
docker build -t valedge-fr .
docker run -p 8000:8000 -v $(pwd)/data:/data -e VALEDGE_DATA_DIR=/data valedge-fr
```

---

> ⚠️ **Avertissement Jeu Responsable (ANJ)** : Les paris sportifs comportent des risques de perte financière et d'isolement. Ce logiciel est un outil d'analyse statistique d'aide à la décision réservé aux opérateurs agréés ANJ en France. Pour être aidé : **Joueurs Info Service — 09 74 75 13 13** (appel non surtaxé).
