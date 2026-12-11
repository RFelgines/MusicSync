"""Comparaison de titres entre services (aucun accès réseau ici)."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import cache

SURE, DOUBT = "sûr", "douteux"


@dataclass(frozen=True)
class Track:
    id: str
    title: str
    artists: tuple[str, ...]
    duration: int | None = None  # secondes


@cache
def norm(text: str) -> str:
    """Minuscules sans accents ni ponctuation ; conserve les alphabets non latins."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c)).casefold()
    text = text.replace("&", " and ").replace("'", "").replace("’", "")
    return " ".join(re.sub(r"[\W_]+", " ", text).split())


# Mentions qui désignent un enregistrement différent.
_VERSION = re.compile(
    r"\b(live|remix|mix|rmx|acoustic|acoustique|instrumental|karaoke|cover|sped up|slowed|reverb|"
    r"nightcore|demo|extended|unplugged|8d|piano|orchestral|a ?cappella|reprise|edit|version)\b"
)
# Mentions sans effet sur l'identité du morceau (retirées avant de chercher les versions).
_NOISE = re.compile(
    r"\b((\d{4} )?(digital(ly)? )?remaster(ed)?( version)?( \d{4})?|radio edit|radio version|single version|"
    r"single edit|album version|original version|original mix|mono version|stereo version|mono|stereo|"
    r"explicit( version)?|clean|deluxe( edition| version)?|official( music| lyric)?( video| audio)?|"
    r"lyric(s)?( video)?|clip officiel|audio officiel|music video|visualizer|audio|video|hd|hq|4k)\b"
)
_FEAT = re.compile(r"^(feat|ft|featuring|with|avec)\b")
_SEGMENT = re.compile(r"\(([^()]*)\)|\[([^\[\]]*)\]|\s[-–—|]\s+(.+)$")


@cache
def split_title(title: str) -> tuple[str, str, frozenset[str]]:
    """Renvoie (titre de base, titre complet normalisé, mentions de version)."""
    versions: set[str] = set()
    extras: list[str] = []

    def take(match: re.Match) -> str:
        part = norm(next(g for g in match.groups() if g is not None))
        if _FEAT.match(part) or part.startswith("from "):
            return " "
        rest = " ".join(_NOISE.sub(" ", part).split())
        if not rest or rest.isdigit():
            return " "
        (versions.add if _VERSION.search(rest) else extras.append)(rest)
        return " "

    base = _SEGMENT.sub(take, title or "")
    base = re.split(r"\s(?:feat|ft)\.?\s", base, flags=re.IGNORECASE)[0]
    base = norm(base) or norm(title)
    full = " ".join([base, *extras])
    return base, full, frozenset(versions)


_ARTIST_SEP = re.compile(r"\s*(?:,|;|/|&|\+|\bfeat\.?\s|\bft\.?\s|\bfeaturing\b|\bvs\.?\s|\s[x×]\s|\band\b|\bet\b)\s*", re.I)


@cache
def artist_names(artists: tuple[str, ...]) -> set[str]:
    names: set[str] = set()
    for artist in artists:
        artist = re.sub(r"\s*-\s*topic$|vevo$|\s+official$", "", artist or "", flags=re.I)
        for part in [artist, *_ARTIST_SEP.split(artist)]:
            value = norm(part)
            if value:
                names.add(value.removeprefix("the "))
    return names


def same_artist(a: tuple[str, ...], b: tuple[str, ...]) -> bool:
    for x in artist_names(a):
        for y in artist_names(b):
            if x.replace(" ", "") == y.replace(" ", "") or SequenceMatcher(None, x, y).ratio() >= 0.88:
                return True
            short, long = sorted((x.split(), y.split()), key=len)
            if len(" ".join(short)) >= 4 and set(short) <= set(long):
                return True
    return False


def video_reading(track: Track) -> Track | None:
    """Lit une vidéo YouTube « Artiste - Titre » mise en ligne par une chaîne quelconque."""
    parts = re.split(r"\s[-–—]\s", track.title, maxsplit=1)
    if len(parts) != 2:
        return None
    suffix = norm(parts[1])
    # « Titre - Remastered 2011 » ou « Titre - Live » ne sont pas de la forme « Artiste - Titre ».
    if not " ".join(_NOISE.sub(" ", suffix).split()).strip("0123456789 ") or _VERSION.match(suffix):
        return None
    return Track(track.id, parts[1], (parts[0],), track.duration)


def readings(track: Track) -> list[Track]:
    other = video_reading(track)
    if not other:
        return [track]
    # Si la partie gauche est bien l'artiste, seule cette lecture vaut : sinon deux chansons
    # « Artiste - A » et « Artiste - B » auraient le même titre de base.
    return [other] if same_artist(other.artists, track.artists) else [track, other]


def base_words(track: Track) -> set[str]:
    return {word for r in readings(track) for word in split_title(r.title)[0].split()}


def _compare_once(a: Track, b: Track) -> tuple[str | None, float, str]:
    base_a, full_a, ver_a = split_title(a.title)
    base_b, full_b, ver_b = split_title(b.title)
    if not base_a or not base_b:
        return None, 0.0, ""
    matchers = [SequenceMatcher(None, full_a, full_b)]
    # Le titre sans sous-titre ne compte que si les deux sous-titres ne se contredisent pas.
    if full_a == base_a or full_b == base_b:
        matchers.append(SequenceMatcher(None, base_a, base_b))
    if all(x.quick_ratio() < 0.8 for x in matchers):  # raccourci : aucune chance d'atteindre les seuils
        return None, 0.0, ""
    ratio = max(x.ratio() for x in matchers)
    gap = abs(a.duration - b.duration) if a.duration and b.duration else None
    artist = same_artist(a.artists, b.artists)
    score = ratio + (0.5 if artist else 0) - min(gap or 0, 60) / 300 - (0.2 if ver_a != ver_b else 0)

    if not artist:
        if base_a == base_b and gap is not None and gap <= 2:
            return DOUBT, score, "même titre et même durée, artiste écrit autrement"
        return None, score, ""
    # « 1 » et « 2 » ne diffèrent que d'un caractère mais ne sont pas le même morceau.
    if re.findall(r"\d+", base_a) != re.findall(r"\d+", base_b):
        return None, score, ""
    needed = 0.93 if gap is not None else 0.97
    if ratio >= needed and ver_a == ver_b and (gap is None or gap <= 5):
        return SURE, score, ""
    if ratio >= 0.8:
        reasons = []
        if ver_a != ver_b:
            reasons.append("version différente (" + ", ".join(sorted(ver_a ^ ver_b)) + ")")
        if gap is not None and gap > 5:
            reasons.append(f"durée différente de {gap} s")
        if ratio < needed:
            reasons.append("titre un peu différent")
        return DOUBT, score, " ; ".join(reasons)
    return None, score, ""


def compare(a: Track, b: Track) -> tuple[str | None, float, str]:
    """(niveau, score, raison) : niveau = SURE, DOUBT ou None."""
    rank = {SURE: 2, DOUBT: 1, None: 0}
    results = [_compare_once(x, y) for x in readings(a) for y in readings(b)]
    return max(results, key=lambda r: (rank[r[0]], r[1]))


def best(wanted: Track, candidates: list[Track]) -> tuple[Track | None, str | None, str]:
    rank = {SURE: 2, DOUBT: 1}
    found = None
    for candidate in candidates:
        level, score, reason = compare(wanted, candidate)
        if level and (found is None or (rank[level], score) > found[0]):
            found = ((rank[level], score), candidate, level, reason)
    return (found[1], found[2], found[3]) if found else (None, None, "")


def search_title(title: str) -> str:
    """Titre débarrassé du bruit, pour les requêtes de recherche."""
    base, _, versions = split_title(title)
    return " ".join([base, *sorted(versions)])
