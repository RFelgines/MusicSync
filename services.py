"""Accès à Spotify, Deezer et YouTube Music avec la session du profil Chrome dédié.

Le seul retrait (unlike) sert à remplacer un titre devenu inécoutable, sur demande explicite.
Techniques reprises de music-liked-sync et SongMirror (licences MIT, voir LICENSES).
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import requests

from matching import Track, search_title

HOME = Path(os.environ.get("MUSICSYNC_HOME") or Path.home() / ".musicsync")
PROFILE = HOME / "chrome-profile"
SITES = {
    "Spotify": "https://open.spotify.com/collection/tracks",
    "Deezer": "https://www.deezer.com/fr/library/loved",
    "YouTube Music": "https://music.youtube.com/playlist?list=LM",
}


class NotLoggedIn(RuntimeError):
    pass


def chrome_path() -> str:
    """Chrome (ou Chromium) installé. MUSICSYNC_BROWSER permet d'imposer un autre chemin."""
    if os.environ.get("MUSICSYNC_BROWSER"):
        return os.environ["MUSICSYNC_BROWSER"]
    if sys.platform == "win32":
        for root in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            path = Path(os.environ.get(root, "")) / "Google/Chrome/Application/chrome.exe"
            if path.is_file():
                return str(path)
    elif sys.platform == "darwin":
        path = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
        if path.is_file():
            return str(path)
    else:
        for name in ("google-chrome-stable", "google-chrome", "chromium", "chromium-browser"):
            if shutil.which(name):
                return shutil.which(name)
    raise RuntimeError("Chrome ou Chromium introuvable (variable MUSICSYNC_BROWSER pour indiquer son chemin).")


def _key_storage() -> list[str]:
    # Playwright lit le profil sans trousseau système : la fenêtre de connexion doit écrire les cookies pareil.
    if sys.platform == "win32":
        return []
    return ["--use-mock-keychain"] if sys.platform == "darwin" else ["--password-store=basic"]


def open_login_window() -> None:
    """Chrome ordinaire, sans pilotage : la connexion est faite à la main. Attend sa fermeture."""
    PROFILE.mkdir(parents=True, exist_ok=True)
    if sys.platform != "win32":
        HOME.chmod(0o700)  # le profil donne accès aux comptes
    subprocess.run(
        [chrome_path(), f"--user-data-dir={PROFILE}", "--no-first-run", "--no-default-browser-check",
         "--disable-background-mode", "--new-window", *_key_storage(), *SITES.values()],
        check=False,
    )


def open_browser(playwright):
    return playwright.chromium.launch_persistent_context(
        str(PROFILE), executable_path=chrome_path(), headless=False, no_viewport=True,
        chromium_sandbox=True)  # sans cela, Playwright désactive le bac à sable de Chrome


def _cookies(context, url: str) -> dict[str, str]:
    return {c["name"]: c["value"] for c in context.cookies(url)}


class Spotify:
    name = "Spotify"
    URL = "https://api-partner.spotify.com/pathfinder/v2/query"
    # Valeurs de repli ; celles observées dans la page les remplacent.
    HASHES = {
        "fetchLibraryTracks": "087278b20b743578a6262c2b0b4bcd20d879c503cc359a2285baf083ef944240",
        "searchTopResultsList": "75a88491b7c54a02065a24d6e836121ab20ca42d1bede25a0e06fe5018033ffe",
        "addToLibrary": "7c5a69420e2bfae3da5cc4e14cbc8bb3f6090f80afc00ffc179177f19be3f33d",
    }

    def __init__(self, context):
        self.context = context
        self.hashes = dict(self.HASHES)
        self.headers: dict[str, str] = {}
        self.unavailable: set[str] = set()  # titres likés que Spotify ne permet pas d'écouter ici
        self._connect()

    def _connect(self):
        if "sp_dc" not in _cookies(self.context, "https://open.spotify.com"):
            raise NotLoggedIn(self.name)
        page = self.context.new_page()

        def watch(request):
            if "api-partner.spotify.com/pathfinder" not in request.url:
                return
            headers = request.all_headers()
            for key in ("authorization", "client-token", "spotify-app-version", "user-agent"):
                if headers.get(key):
                    self.headers[key] = headers[key]
            try:
                body = request.post_data_json or {}
                self.hashes[body["operationName"]] = body["extensions"]["persistedQuery"]["sha256Hash"]
            except (KeyError, TypeError, ValueError):
                pass

        page.on("request", watch)
        for url in (SITES["Spotify"], "https://open.spotify.com/search/daft%20punk"):
            page.goto(url, wait_until="domcontentloaded")
            page.wait_for_timeout(6000)
        page.close()
        if "authorization" not in self.headers:
            raise RuntimeError("Spotify : la page n'a pas fourni de session utilisable.")

    def _query(self, operation: str, variables: dict, retry: bool = True) -> dict:
        for attempt in range(5):
            response = self.context.request.post(
                self.URL,
                headers={**self.headers, "app-platform": "WebPlayer", "accept": "application/json",
                         "origin": "https://open.spotify.com", "referer": "https://open.spotify.com/"},
                data={"operationName": operation, "variables": variables,
                      "extensions": {"persistedQuery": {"version": 1, "sha256Hash": self.hashes[operation]}}},
            )
            if response.status == 401 and retry:
                self._connect()
                return self._query(operation, variables, retry=False)
            if response.status == 429 or response.status >= 500:
                time.sleep(min(float(response.headers.get("retry-after") or 2 ** attempt), 60))
                continue
            if not response.ok:
                raise RuntimeError(f"Spotify : erreur HTTP {response.status} ({operation})")
            body = response.json()
            if body.get("errors"):
                raise RuntimeError(f"Spotify : {str(body['errors'])[:200]}")
            return body.get("data") or {}
        raise RuntimeError("Spotify limite le débit : réessayez plus tard.")

    @staticmethod
    def _track(wrapper: dict) -> Track | None:
        data = wrapper.get("data") or wrapper
        uri = wrapper.get("_uri") or data.get("uri") or ""
        if not uri.startswith("spotify:track:") or not data.get("name"):
            return None
        artists = tuple(a["profile"]["name"] for a in (data.get("artists") or {}).get("items", []) if a.get("profile"))
        ms = (data.get("duration") or data.get("trackDuration") or {}).get("totalMilliseconds")
        return Track(uri, data["name"], artists, round(ms / 1000) if ms else None)

    @staticmethod
    def _playable(wrapper: dict) -> bool:
        data = wrapper.get("data") or wrapper
        return (data.get("playability") or {}).get("playable") is not False

    def liked(self) -> list[Track]:
        tracks, offset, total = [], 0, None
        self.unavailable = set()
        while total is None or offset < total:
            data = self._query("fetchLibraryTracks", {"offset": offset, "limit": 50})
            page = data["me"]["library"]["tracks"]
            total = int(page["totalCount"])
            items = page.get("items") or []
            if not items and offset < total:
                raise RuntimeError("Spotify : lecture incomplète des titres likés.")
            for item in items:
                wrapper = item.get("track") or {}
                track = self._track(wrapper)
                if track:
                    tracks.append(track)
                    if not self._playable(wrapper):
                        self.unavailable.add(track.id)
            offset += 50
        return tracks

    def search(self, wanted: Track) -> list[Track]:
        found: dict[str, Track] = {}

        def walk(value):
            if isinstance(value, dict):
                if value.get("__typename") == "TrackResponseWrapper":
                    track = self._track(value)
                    if track and self._playable(value.get("item") or value):
                        found.setdefault(track.id, track)
                    return
                value = value.values()
            if not isinstance(value, (str, int, float, bool, type(None))):
                for child in value:
                    walk(child)

        query = f"{search_title(wanted.title)} {wanted.artists[0] if wanted.artists else ''}".strip()[:200]
        walk(self._query("searchTopResultsList", {
            "query": query, "limit": 10, "offset": 0, "numberOfTopResults": 10,
            "includeArtistHasConcertsField": False, "includeAudiobooks": True, "includeAuthors": False,
            "includePreReleases": True, "includeEpisodeContentRatingsV2": False,
            "sectionFilters": ["GENERIC", "VIDEO_CONTENT"],
        }))
        return list(found.values())[:10]

    def like(self, track_id: str) -> None:
        self._query("addToLibrary", {"libraryItemUris": [track_id]})

    def unlike(self, track_id: str) -> None:
        # Même document GraphQL que l'ajout : il contient les deux mutations.
        self.hashes.setdefault("removeFromLibrary", self.hashes["addToLibrary"])
        self._query("removeFromLibrary", {"libraryItemUris": [track_id]})


class Deezer:
    name = "Deezer"
    RENEW = "https://auth.deezer.com/login/renew?jo=p&rto=c&i=c"
    PIPE = "https://pipe.deezer.com/api"
    HEADERS = {"origin": "https://www.deezer.com", "referer": "https://www.deezer.com/", "accept": "application/json"}
    FAVORITES = """query Favorites($first: Int!, $after: String) { me { userFavorites {
      tracks(first: $first, after: $after) {
        edges { node { id title duration media { rights { sub { available } } } contributors { edges { node { ... on Artist { name } } } } } }
        pageInfo { hasNextPage endCursor } } } } }"""
    ADD = "mutation Add($trackId: String!) { addTrackToFavorite(trackId: $trackId) { track { id } } }"

    AVAILABILITY = "query Rights($ids: [String!]!) { tracksByIds(ids: $ids) { id media { rights { sub { available } } } } }"

    REMOVE = "mutation Remove($trackId: String!) { removeTrackFromFavorite(trackId: $trackId) { track { id } } }"

    def __init__(self, context):
        self.context = context
        self.unavailable: set[str] = set()
        self.token = ""
        self.token_time = 0.0
        if "refresh-token" not in _cookies(context, self.RENEW):
            raise NotLoggedIn(self.name)
        self._renew()

    def _renew(self):
        # Le cookie de renouvellement reste dans le profil Chrome, qui le fait tourner lui-même.
        response = self.context.request.post(self.RENEW, headers=self.HEADERS)
        if response.status in (400, 401, 403):
            raise NotLoggedIn(self.name)
        self.token = response.json().get("jwt") or ""
        if not self.token:
            raise RuntimeError("Deezer n'a pas renvoyé de session utilisable.")
        self.token_time = time.time()

    def _graphql(self, query: str, variables: dict) -> dict:
        if time.time() - self.token_time > 240:
            self._renew()
        # Sans les cookies du navigateur : Deezer rejette la requête (HTTP 400) quand ils sont joints.
        response = requests.post(
            self.PIPE, headers={**self.HEADERS, "authorization": f"Bearer {self.token}"},
            json={"query": query, "variables": variables}, timeout=60,
        )
        if response.status_code != 200:
            raise RuntimeError(f"Deezer : erreur HTTP {response.status_code} {response.text[:300]}")
        body = response.json()
        if body.get("errors") and not any((body.get("data") or {}).values()):
            raise RuntimeError(f"Deezer : {str(body['errors'])[:200]}")
        return body.get("data") or {}

    @staticmethod
    def _playable(node: dict) -> bool:
        # Un titre non écoutable avec l'abonnement n'a pas de droit « sub » (valeur vide ou fausse).
        return bool((((node.get("media") or {}).get("rights") or {}).get("sub") or {}).get("available"))

    def liked(self) -> list[Track]:
        tracks, cursor = [], None
        self.unavailable = set()
        while True:
            page = self._graphql(self.FAVORITES, {"first": 100, "after": cursor})["me"]["userFavorites"]["tracks"]
            for edge in page["edges"]:
                node = edge.get("node") or {}
                if node.get("id"):
                    artists = tuple(c["node"]["name"] for c in (node.get("contributors") or {}).get("edges", [])
                                    if (c.get("node") or {}).get("name"))
                    tracks.append(Track(str(node["id"]), node.get("title") or "", artists, node.get("duration")))
                    if not self._playable(node):
                        self.unavailable.add(str(node["id"]))
            info = page["pageInfo"]
            if not info["hasNextPage"]:
                return tracks
            if not info.get("endCursor") or info["endCursor"] == cursor:
                raise RuntimeError("Deezer : lecture incomplète des coups de cœur.")
            cursor = info["endCursor"]

    def search(self, wanted: Track) -> list[Track]:
        artist = wanted.artists[0] if wanted.artists else ""
        title = search_title(wanted.title)
        found: dict[str, Track] = {}
        for query in (f'artist:"{artist}" track:"{title}"', f"{artist} {title}"):
            for attempt in range(5):
                time.sleep(0.12)
                body = self.context.request.get("https://api.deezer.com/search", params={"q": query, "limit": 10}).json()
                if (body.get("error") or {}).get("code") != 4:  # 4 = quota
                    break
                time.sleep(2 ** attempt)
            if body.get("error"):
                raise RuntimeError(f"Deezer recherche : {body['error']}")
            for item in body.get("data") or []:
                if item.get("readable", True):
                    found.setdefault(str(item["id"]), Track(str(item["id"]), item.get("title") or "",
                                                            (item["artist"]["name"],), item.get("duration")))
            if found:
                found = self._only_available(found)
            if found:
                break
        return list(found.values())

    def _only_available(self, found: dict[str, Track]) -> dict[str, Track]:
        rows = self._graphql(self.AVAILABILITY, {"ids": list(found)}).get("tracksByIds") or []
        usable = {str(r["id"]) for r in rows if r and self._playable(r)}
        return {key: track for key, track in found.items() if key in usable}

    def like(self, track_id: str) -> None:
        if not self._graphql(self.ADD, {"trackId": str(track_id)}).get("addTrackToFavorite"):
            raise RuntimeError("Deezer n'a pas confirmé l'ajout.")

    def unlike(self, track_id: str) -> None:
        if not self._graphql(self.REMOVE, {"trackId": str(track_id)}).get("removeTrackFromFavorite"):
            raise RuntimeError("Deezer n'a pas confirmé le retrait.")


class YouTubeMusic:
    name = "YouTube Music"
    ORIGIN = "https://music.youtube.com"

    def __init__(self, context):
        from ytmusicapi import YTMusic

        self.unavailable: set[str] = set()
        page = context.new_page()
        page.goto(SITES["YouTube Music"], wait_until="domcontentloaded")
        page.wait_for_timeout(5000)
        signed_out = page.locator("a[href*='accounts.google.com/ServiceLogin']").count()
        user_agent = page.evaluate("navigator.userAgent")
        page.close()
        cookies = _cookies(context, self.ORIGIN)
        sapisid = cookies.get("__Secure-3PAPISID")
        if signed_out or not sapisid:
            raise NotLoggedIn(self.name)
        stamp = str(int(time.time()))
        digest = hashlib.sha1(f"{stamp} {sapisid} {self.ORIGIN}".encode()).hexdigest()
        self.client = YTMusic({
            "accept": "*/*", "content-type": "application/json", "origin": self.ORIGIN, "x-origin": self.ORIGIN,
            "user-agent": user_agent, "x-goog-authuser": "0", "authorization": f"SAPISIDHASH {stamp}_{digest}",
            "cookie": "; ".join(f"{k}={v}" for k, v in cookies.items()),
        })

    @staticmethod
    def _track(item: dict) -> Track | None:
        if not item.get("videoId") or not item.get("title"):
            return None
        artists = tuple(a["name"] for a in item.get("artists") or [] if a.get("name"))
        return Track(item["videoId"], item["title"], artists, item.get("duration_seconds"))

    def liked(self) -> list[Track]:
        result = self.client.get_liked_songs(limit=10000)
        items = result.get("tracks") or []
        self.unavailable = {i["videoId"] for i in items if i.get("videoId") and i.get("isAvailable") is False}
        return [t for t in map(self._track, items) if t]

    def search(self, wanted: Track) -> list[Track]:
        query = f"{search_title(wanted.title)} {wanted.artists[0] if wanted.artists else ''}".strip()
        time.sleep(0.2)
        items = self.client.search(query, filter="songs", limit=10)
        return [t for t in map(self._track, (i for i in items if i.get("isAvailable") is not False)) if t]

    def like(self, track_id: str) -> None:
        from ytmusicapi.models.content.enums import LikeStatus

        if self.client.rate_song(track_id, LikeStatus.LIKE) is None:
            raise RuntimeError("YouTube Music n'a pas confirmé l'ajout.")
        time.sleep(0.8)

    def unlike(self, track_id: str) -> None:
        from ytmusicapi.models.content.enums import LikeStatus

        if self.client.rate_song(track_id, LikeStatus.INDIFFERENT) is None:
            raise RuntimeError("YouTube Music n'a pas confirmé le retrait.")
        time.sleep(0.8)


SERVICES = (Deezer, Spotify, YouTubeMusic)  # ordre de préférence pour les métadonnées
