"""Normalisation et association stricte des matchs entre bookmakers ANJ et références sharp."""
from __future__ import annotations

import difflib
import functools
import re
import unicodedata
from datetime import datetime

PAYS: dict[str, str] = {
    "allemagne": "germany",
    "angleterre": "england",
    "ecosse": "scotland",
    "pays de galles": "wales",
    "irlande": "ireland",
    "irlande du nord": "northern ireland",
    "espagne": "spain",
    "italie": "italy",
    "pays bas": "netherlands",
    "belgique": "belgium",
    "suisse": "switzerland",
    "autriche": "austria",
    "suede": "sweden",
    "norvege": "norway",
    "danemark": "denmark",
    "finlande": "finland",
    "islande": "iceland",
    "pologne": "poland",
    "tchequie": "czech republic",
    "republique tcheque": "czech republic",
    "czechia": "czech republic",
    "slovaquie": "slovakia",
    "hongrie": "hungary",
    "roumanie": "romania",
    "bulgarie": "bulgaria",
    "grece": "greece",
    "turquie": "turkey",
    "turkiye": "turkey",
    "croatie": "croatia",
    "serbie": "serbia",
    "slovenie": "slovenia",
    "bosnie herzegovine": "bosnia and herzegovina",
    "bosnie": "bosnia and herzegovina",
    "montenegro": "montenegro",
    "macedoine du nord": "north macedonia",
    "albanie": "albania",
    "chypre": "cyprus",
    "malte": "malta",
    "georgie": "georgia",
    "armenie": "armenia",
    "azerbaidjan": "azerbaijan",
    "bielorussie": "belarus",
    "russie": "russia",
    "moldavie": "moldova",
    "lituanie": "lithuania",
    "lettonie": "latvia",
    "estonie": "estonia",
    "andorre": "andorra",
    "bresil": "brazil",
    "argentine": "argentina",
    "colombie": "colombia",
    "mexique": "mexico",
    "etats unis": "usa",
    "united states": "usa",
    "chili": "chile",
    "perou": "peru",
    "bolivie": "bolivia",
    "equateur": "ecuador",
    "maroc": "morocco",
    "algerie": "algeria",
    "tunisie": "tunisia",
    "egypte": "egypt",
    "cote d ivoire": "ivory coast",
    "cameroun": "cameroon",
    "afrique du sud": "south africa",
    "japon": "japan",
    "coree du sud": "south korea",
    "chine": "china",
    "australie": "australia",
    "nouvelle zelande": "new zealand",
    "arabie saoudite": "saudi arabia",
    "emirats arabes unis": "united arab emirates",
    "inde": "india",
    "guinee": "guinea",
    "cap vert": "cape verde",
}

MOTS: dict[str, str] = {
    "cordoue": "cordoba",
    "valence": "valencia",
    "barcelone": "barcelona",
    "bologne": "bologna",
    "salonique": "thessaloniki",
    "athenes": "athens",
    "verone": "verona",
    "naples": "napoli",
    "turin": "torino",
    "rome": "roma",
    "seville": "sevilla",
    "lisbonne": "lisbon",
    "moscou": "moscow",
    "varsovie": "warsaw",
    "cracovie": "krakow",
    "geneve": "geneva",
    "munich": "munchen",
    "ste": "saint",
    "st": "saint",
    "cologne": "koln",
    "mayence": "mainz",
    "brunswick": "braunschweig",
    "milan": "milano",
    "florence": "fiorentina",
    "genes": "genoa",
    "anvers": "antwerp",
    "bruges": "brugge",
    "gand": "gent",
    "liege": "liege",
    "bale": "basel",
    "zurich": "zurich",
    "prague": "praha",
    "bucarest": "bucharest",
    "londres": "london",
}

STOPWORDS = frozenset({
    "fc", "cf", "sc", "ac", "afc", "cd", "ca", "club", "de", "del", "la", "le", "les",
    "the", "sk", "fk", "bk", "ud", "sd", "rc", "cs", "ss", "ssc", "calcio", "un",
    "et", "and", "vb", "bc", "as", "us", "og", "aj", "rcd", "sv", "tsg", "vfb",
    "vfl", "fsv", "rsc", "krc", "kv", "nk", "gnk", "hnk", "fk", "pfc", "if", "ik",
})

_RE_WOMEN = re.compile(
    r"\(\s*(?:f|w|wom|women|fem|feminin)\s*\)|\b(?:women|womens|wom|feminin|feminine|femmes|ladies|frauen)\b|\s(?:f|w)\.?$",
    re.I,
)
_RE_YOUTH_WORD = re.compile(r"^(?:u\d{2}|ii|b|reserves?|youth)$")
_RE_UNDER = re.compile(r"\b(?:u|under)[ -]?(\d{2})\b", re.I)
_RESERVE_MAP = {"ii": "b"}

_CLUB_PREFIX_DISTINCT = frozenset({"deportes", "sporting", "atletico", "real", "inter", "olympique", "racing", "dynamo", "lokomotiv", "spartak", "cska", "united", "city"})


@functools.lru_cache(maxsize=65536)
def normalize_team(name: str | None) -> tuple[tuple[str, ...], bool, frozenset[str], str]:
    """Retourne `(tokens, is_women, youth_reserve_markers, raw_clean)`."""
    raw = (name or "").strip()
    s = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode().lower().strip()
    s = _RE_UNDER.sub(r"u\1", s)
    s = re.sub(r"\bf\.\s?c\.?", "fc", s)
    s = re.sub(r"\bb\.\s?c\.?", "bc", s)
    s = re.sub(r"\((\d{2})\)", r" u\1", s)
    is_women = bool(_RE_WOMEN.search(s))
    s = _RE_WOMEN.sub(" ", s)
    # Initiale de prénom au tennis/snooker : « Woollaston B. » -> ne pas confondre avec équipe B
    if re.fullmatch(r"[a-z' -]+ [a-z]\.", s.strip()) and len(s.split()) <= 3:
        s = re.sub(r" ([a-z])\.$", r" \1init", s.strip())
    s = s.replace("&", " and ").replace("'", " ")
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    raw_words = s.split()

    youth_markers = frozenset(_RESERVE_MAP.get(w, w) for w in raw_words if _RE_YOUTH_WORD.match(w))
    words = [w[:-4] if w.endswith("init") else w for w in raw_words if not _RE_YOUTH_WORD.match(w)]

    joined = " ".join(words)
    no_stop = " ".join(w for w in words if w not in STOPWORDS)
    joined = PAYS.get(joined) or PAYS.get(no_stop) or joined
    words = [MOTS.get(w, w) for w in joined.split()]
    tokens = tuple(w for w in words if w not in STOPWORDS) or tuple(words)
    return tokens, is_women, youth_markers, " ".join(tokens)


def team_similarity(name_a: str | None, name_b: str | None, sport: str = "") -> float:
    """Calcule la similarité [0.0, 1.0] entre deux noms d'équipes/joueurs avec garde-fous stricts."""
    ta, wa, ya, ja = normalize_team(name_a)
    tb, wb, yb, jb = normalize_team(name_b)
    if not ta or not tb:
        return 0.0
    # Garde-fous genre et catégories jeunes/réserves
    if wa != wb:
        return 0.0
    if ya != yb:
        return 0.0
    if ja == jb:
        return 1.0

    sa, sb = set(ta), set(tb)
    if sa == sb:
        return 0.98

    # Gestion tennis/individuel avec initiale : "D. Vekic" vs "Donna Vekic" ou "Vekic D."
    if sport == "tennis" or (len(ta) == 2 and len(tb) == 2 and (any(len(x) == 1 for x in ta) or any(len(x) == 1 for x in tb))):
        long_a = [w for w in ta if len(w) > 1]
        long_b = [w for w in tb if len(w) > 1]
        init_a = [w for w in ta if len(w) == 1]
        init_b = [w for w in tb if len(w) == 1]
        if long_a and long_b and (set(long_a) & set(long_b)):
            shared = set(long_a) & set(long_b)
            if (init_a and any(w.startswith(init_a[0]) for w in long_b if w not in shared)) or (
                init_b and any(w.startswith(init_b[0]) for w in long_a if w not in shared)
            ):
                return 0.95
            if not init_a or not init_b:
                return 0.86

    # Attention : "CD Recoleta" (tokens: ('recoleta',)) vs "Deportes Recoleta" (tokens: ('deportes', 'recoleta'))
    # Si un nom a un préfixe distinctif fort qui n'est pas un stopword et que les deux clubs viennent potentiellement
    # d'équipes différentes, on pénalise la simple inclusion partielle !
    inter = sa & sb
    union = sa | sb
    jaccard = len(inter) / len(union) if union else 0.0
    seq_ratio = difflib.SequenceMatcher(None, ja, jb).ratio()

    if len(inter) > 0 and (sa < sb or sb < sa):
        diff = (sb - sa) | (sa - sb)
        # Si l'unique différence est un qualificatif distinctif de club (ex: deportes vs club, city vs united)
        if diff & _CLUB_PREFIX_DISTINCT:
            return min(seq_ratio * 0.82, 0.70)
        # Sinon inclusion saine (ex: "Seattle Kraken" vs "Kraken", "Atletico Bucaramanga" vs "Bucaramanga")
        coverage = len(inter) / max(len(sa), len(sb))
        return max(seq_ratio, 0.74 + 0.22 * coverage)

    # Mots partageant un préfixe long (>= 5 car) ex: barcelone / barcelona déjà mappé, olympiakos / olympiacos
    fuzzy_hits = 0
    for wa_tok in ta:
        if len(wa_tok) < 4:
            continue
        if any(difflib.SequenceMatcher(None, wa_tok, wb_tok).ratio() >= 0.85 for wb_tok in tb if len(wb_tok) >= 4):
            fuzzy_hits += 1
    fuzzy_score = fuzzy_hits / max(len(ta), len(tb))

    return max(seq_ratio, 0.55 * jaccard + 0.45 * seq_ratio, 0.85 * fuzzy_score if fuzzy_score == 1.0 else 0.0)


def extract_category_flags(home: str, away: str, league: str = "") -> tuple[bool, frozenset[str]]:
    """Retourne `(is_women, youth_reserve_markers)` combinés depuis domicile, extérieur et ligue."""
    _, hw, hy, _ = normalize_team(home)
    _, aw, ay, _ = normalize_team(away)
    lg = unicodedata.normalize("NFKD", league or "").encode("ascii", "ignore").decode().lower().strip()
    lg = _RE_UNDER.sub(r"u\1", lg)
    lg = re.sub(r"\((\d{2})\)", r" u\1", lg)
    lg_women = bool(_RE_WOMEN.search(lg))
    lg_words = re.sub(r"[^a-z0-9 ]+", " ", lg).split()
    lg_youth = frozenset(_RESERVE_MAP.get(w, w) for w in lg_words if _RE_YOUTH_WORD.match(w))
    return (hw or aw or lg_women), (hy | ay | lg_youth)


def match_pair_score(
    home_a: str,
    away_a: str,
    kickoff_a: datetime,
    home_b: str,
    away_b: str,
    kickoff_b: datetime,
    sport: str,
    min_side: float = 0.72,
    min_avg: float = 0.80,
    league_a: str = "",
    league_b: str = "",
) -> tuple[float, bool] | None:
    """Évalue si deux rencontres désignent le même match.

    Retourne `(score_moyen, est_inverse)` ou `None`.
    Vérifie aussi l'inversion éventuelle domicile/extérieur (rare mais possible sur bourses/Polymarket).
    """
    max_dt_s = 120 * 60 if sport == "tennis" else 90 * 60
    if abs((kickoff_a - kickoff_b).total_seconds()) > max_dt_s:
        return None
    if extract_category_flags(home_a, away_a, league_a) != extract_category_flags(home_b, away_b, league_b):
        return None

    sh_dir = team_similarity(home_a, home_b, sport=sport)
    sa_dir = team_similarity(away_a, away_b, sport=sport)
    avg_dir = 0.5 * (sh_dir + sa_dir)

    sh_inv = team_similarity(home_a, away_b, sport=sport)
    sa_inv = team_similarity(away_a, home_b, sport=sport)
    avg_inv = 0.5 * (sh_inv + sa_inv)

    if avg_dir >= avg_inv:
        if sh_dir >= min_side and sa_dir >= min_side and avg_dir >= min_avg:
            return round(avg_dir, 4), False
    else:
        if sh_inv >= min_side and sa_inv >= min_side and avg_inv >= min_avg:
            return round(avg_inv, 4), True
    return None


def canonical_match_key(sport: str, home: str, away: str, kickoff: datetime, league: str = "") -> str:
    """Clé canonique déterministe pour regrouper un match multi-bookmakers ANJ."""
    _, _, _, h_clean = normalize_team(home)
    _, _, _, a_clean = normalize_team(away)
    bucket_date = kickoff.strftime("%Y-%m-%d")
    is_women, youth_markers = extract_category_flags(home, away, league)
    suffix = ""
    if is_women:
        suffix += "|w"
    if youth_markers:
        suffix += f"|y:{','.join(sorted(youth_markers))}"
    return f"{sport}|{bucket_date}|{h_clean}|{a_clean}{suffix}"
