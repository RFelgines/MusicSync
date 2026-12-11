"""Synchronise les titres likés entre Spotify, Deezer et YouTube Music (ajouts ; retrait seulement avec --retirer-indisponibles).

Commandes : connexion, verifier, apercu, ajouter [--max N], auto
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from datetime import datetime
from pathlib import Path

import services
from matching import SURE, Track, base_words, best, compare, split_title, video_reading

ROOT = Path(__file__).resolve().parent
# Hors Windows, les rapports vont dans le dossier de données : le code peut rester en lecture seule.
REPORTS = ROOT / "rapports" if sys.platform == "win32" else services.HOME / "rapports"
CHECK_FILE = REPORTS / "a_verifier.csv"
CHECK_FIELDS = ["ajouter", "destination", "titre_origine", "artiste_origine", "origine",
                "candidat", "artiste_candidat", "raison", "id_candidat"]
RETRY_DAYS = 30


def load(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def save(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    temp.replace(path)


def as_dict(track: Track) -> dict:
    return {"id": track.id, "title": track.title, "artists": list(track.artists), "duration": track.duration}


def cluster(libraries: dict[str, list[Track]], links: list[list[str]]) -> list[dict[str, list[Track]]]:
    """Regroupe les titres likés qui désignent le même morceau. links = paires déjà associées."""
    linked: dict[str, set[str]] = {}
    for a, b in links:
        linked.setdefault(a, set()).add(b)
        linked.setdefault(b, set()).add(a)
    clusters: list[dict[str, list[Track]]] = []
    by_key: dict[str, int] = {}
    by_word: dict[str, set[int]] = {}
    for service, tracks in libraries.items():
        for track in tracks:
            key = f"{service}|{track.id}"
            index = next((by_key[k] for k in linked.get(key, ()) if k in by_key), None)
            words = base_words(track)
            if index is None:
                # Les mots très courants (« the », « de »…) ne servent à chercher que s'il n'y a rien d'autre.
                rare = [w for w in words if len(by_word.get(w, ())) <= 150] or sorted(words, key=lambda w: len(by_word.get(w, ())))[:1]
                candidates = set().union(*(by_word.get(w, set()) for w in rare))
                for i in sorted(candidates):
                    if any(compare(track, other)[0] == SURE for group in clusters[i].values() for other in group):
                        index = i
                        break
            if index is None:
                index = len(clusters)
                clusters.append({})
            clusters[index].setdefault(service, []).append(track)
            by_key[key] = index
            for word in words:
                by_word.setdefault(word, set()).add(index)
    return clusters


def same_version(a: Track, b: Track) -> bool:
    return compare(Track(a.id, a.title, a.artists), Track(b.id, b.title, b.artists))[0] == SURE


def replace_unavailable(plan: dict, service: str, backend, library: list[Track], progress=print) -> None:
    """Pour chaque titre liké devenu inécoutable, cherche une version disponible. Rien n'est retiré."""
    blocked = [t for t in library if t.id in getattr(backend, "unavailable", set())]
    if not blocked:
        return
    progress(f"{service} : {len(blocked)} titres likés indisponibles, recherche de remplaçants…")
    liked = {t.id for t in library}
    for track in blocked:
        entry = {"destination": service, "origin": service, "source": as_dict(track)}
        try:
            candidates = backend.search(track)
            if video_reading(track):
                candidates += backend.search(video_reading(track))
        except Exception as error:
            plan["unavailable"].append({**entry, "status": f"recherche en échec : {str(error)[:120]}"})
            continue
        candidates = [c for c in candidates if c.id != track.id]
        found, level, reason = best(track, candidates)
        if level == SURE and found.id in liked:
            plan["unavailable"].append({**entry, "candidate": as_dict(found), "status": "une version disponible est déjà likée"})
            continue
        if level == SURE:
            plan["add"].append({**entry, "candidate": as_dict(found), "reason": "remplace une version indisponible"})
            plan["unavailable"].append({**entry, "candidate": as_dict(found), "status": "remplacement à ajouter"})
            continue
        if not found:  # même titre par un autre interprète : à décider par l'utilisateur
            title = split_title(track.title)[0]
            found = next((c for c in candidates if split_title(c.title)[0] == title), None)
            reason = "autre interprète"
        if found and found.id not in liked:
            plan["check"].append({**entry, "candidate": as_dict(found),
                                  "reason": "version indisponible, remplacement possible : " + reason})
            plan["unavailable"].append({**entry, "candidate": as_dict(found), "status": "remplacement à valider"})
        else:
            plan["unavailable"].append({**entry, "status": "aucun remplaçant trouvé"})


def make_plan(libraries: dict[str, list[Track]], backends: dict, state: Path, progress=print) -> dict:
    links = load(state / "links.json", [])
    cache = load(state / "searches.json", {})
    clusters = cluster(libraries, links)
    liked_ids = {s: {t.id for t in tracks} for s, tracks in libraries.items()}
    plan = {"created": datetime.now().isoformat(timespec="seconds"), "add": [], "check": [], "missing": [], "present": [], "unavailable": []}
    seen: set[tuple[str, str]] = set()

    for destination, backend in backends.items():
        todo = [c for c in clusters if destination not in c]
        progress(f"{destination} : {len(todo)} morceaux absents à rechercher…")
        unclaimed = libraries[destination]
        for number, group in enumerate(todo, 1):
            origin = next(s for s in libraries if s in group)
            source = group[origin][0]
            entry = {"destination": destination, "origin": origin, "source": as_dict(source)}
            # Un titre très proche est déjà liké là-bas : ne pas créer de doublon sans avis.
            near, level, reason = best(source, unclaimed)
            # Même titre, même artiste, même version (seule la durée diffère) : c'est le même morceau.
            if near and (level == SURE or same_version(source, near)):
                plan["present"].append({**entry, "candidate": as_dict(near)})
                continue
            if near:
                plan["check"].append({**entry, "candidate": as_dict(near),
                                      "reason": "titre proche déjà liké : " + (reason or "à confirmer")})
                continue
            key = f"{destination}|{origin}|{source.id}"
            hit = cache.get(key)
            if hit and hit["track"]:  # le jugement est refait avec les règles actuelles
                known = hit["track"]
                level, _, reason = compare(source, Track(known["id"], known["title"], tuple(known["artists"]), known["duration"]))
                hit = {**hit, "level": level, "reason": reason} if level else None
            stale = hit and (time.time() - hit["time"] > RETRY_DAYS * 86400 if hit["level"] != SURE
                             else hit["track"]["id"] not in liked_ids[destination])
            if not hit or stale:
                try:
                    found, level, reason = best(source, backend.search(source))
                    other = video_reading(source)
                    if level != SURE and other:
                        retry = best(source, backend.search(other))
                        if retry[1] == SURE or (retry[0] and not found):
                            found, level, reason = retry
                except Exception as error:  # une recherche ratée n'arrête pas les autres
                    plan["missing"].append({**entry, "reason": f"recherche en échec : {str(error)[:120]}"})
                    continue
                hit = {"level": level, "reason": reason, "track": as_dict(found) if found else None, "time": time.time()}
                cache[key] = hit
                if number % 20 == 0:
                    save(state / "searches.json", cache)
                    progress(f"  {destination} : {number}/{len(todo)}")
            if not hit["track"]:
                plan["missing"].append({**entry, "reason": "introuvable"})
                continue
            target = hit["track"]["id"]
            if target in liked_ids[destination]:
                links.append([f"{origin}|{source.id}", f"{destination}|{target}"])
            elif hit["level"] != SURE:
                plan["check"].append({**entry, "candidate": hit["track"], "reason": hit["reason"]})
            elif (destination, target) not in seen:
                seen.add((destination, target))
                plan["add"].append({**entry, "candidate": hit["track"]})
        save(state / "searches.json", cache)
        replace_unavailable(plan, destination, backend, libraries[destination], progress)
    save(state / "links.json", links)
    return plan


def line(track: dict) -> str:
    return f"{track['title']} — {', '.join(track['artists'])}"


def approved_rows() -> set[tuple[str, str]]:
    """Lignes de a_verifier.csv que l'utilisateur a marquées « oui »."""
    try:
        with CHECK_FILE.open(encoding="utf-8-sig", newline="") as handle:
            return {(r["destination"], r["id_candidat"]) for r in csv.DictReader(handle, delimiter=";")
                    if (r.get("ajouter") or "").strip().casefold() in ("oui", "o", "x", "yes")}
    except FileNotFoundError:
        return set()


def cell(value):
    """Un titre commençant par = + - @ serait exécuté comme une formule par un tableur."""
    return "'" + value if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")) else value


def write_reports(plan: dict, libraries: dict[str, list[Track]]) -> str:
    REPORTS.mkdir(exist_ok=True)
    kept = approved_rows()
    with CHECK_FILE.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, CHECK_FIELDS, delimiter=";")
        writer.writeheader()
        for e in plan["check"]:
            writer.writerow({key: cell(value) for key, value in {
                "ajouter": "oui" if (e["destination"], e["candidate"]["id"]) in kept else "",
                "destination": e["destination"], "origine": e["origin"],
                "titre_origine": e["source"]["title"], "artiste_origine": ", ".join(e["source"]["artists"]),
                "candidat": e["candidate"]["title"], "artiste_candidat": ", ".join(e["candidate"]["artists"]),
                "raison": e["reason"], "id_candidat": e["candidate"]["id"],
            }.items()})
    summary = ["# Aperçu du " + plan["created"], "", "| Service | Likés aujourd'hui | À ajouter | À vérifier | Introuvables |",
               "|---|---|---|---|---|"]
    for service, tracks in libraries.items():
        count = {k: sum(e["destination"] == service for e in plan[k]) for k in ("add", "check", "missing")}
        summary.append(f"| {service} | {len(tracks)} | {count['add']} | {count['check']} | {count['missing']} |")
    text = "\n".join(summary)
    for title, key in (("À ajouter", "add"), ("Introuvables", "missing")):
        details = [f"\n\n# {title}"]
        for service in libraries:
            rows = [e for e in plan[key] if e["destination"] == service]
            if rows:
                details.append(f"\n## {service} ({len(rows)})\n")
                details += [f"- {line(e.get('candidate') or e['source'])}  (depuis {e['origin']})" for e in rows]
        (REPORTS / ("a_ajouter.md" if key == "add" else "introuvables.md")).write_text("\n".join(details), encoding="utf-8")
    (REPORTS / "deja_presents.md").write_text("# Titres proches déjà likés (non ajoutés)\n\n" + "\n".join(
        f"- {e['destination']} : {line(e['source'])}  ≈  {line(e['candidate'])}" for e in plan["present"]), encoding="utf-8")
    (REPORTS / "indisponibles.md").write_text("# Titres likés indisponibles (rien n'est retiré)\n\n" + "\n".join(
        f"- {e['destination']} : {line(e['source'])} → {e['status']}"
        + (f" : {line(e['candidate'])}" if e.get("candidate") else "") for e in plan["unavailable"]), encoding="utf-8")
    (REPORTS / "resume.md").write_text(text + "\n", encoding="utf-8")
    return text


def apply_plan(plan: dict, backends: dict, libraries: dict, state: Path, limit: int | None, approved: set,
               progress=print) -> tuple[int, int]:
    entries = plan["add"] + [e for e in plan["check"] if (e["destination"], e["candidate"]["id"]) in approved]
    liked = {s: {t.id for t in tracks} for s, tracks in libraries.items()}
    entries = [e for e in entries if e["candidate"]["id"] not in liked[e["destination"]]]
    # Les listes vont du plus récent au plus ancien : on ajoute à l'envers pour garder cet ordre.
    entries = list(reversed(entries))
    if limit:  # essai : répartir les ajouts entre les services
        rank: dict[str, int] = {}
        order = []
        for e in entries:
            rank[e["destination"]] = rank.get(e["destination"], 0) + 1
            order.append((rank[e["destination"]], e))
        entries = [e for _, e in sorted(order, key=lambda pair: pair[0])][:limit]
    links = load(state / "links.json", [])
    done = failed = 0
    streak: dict[str, int] = {}
    for number, entry in enumerate(entries, 1):
        destination, track = entry["destination"], entry["candidate"]
        if streak.get(destination, 0) >= 5:
            continue
        try:
            backends[destination].like(track["id"])
        except Exception as error:
            failed += 1
            streak[destination] = streak.get(destination, 0) + 1
            progress(f"  ÉCHEC {destination} : {line(track)} ({str(error)[:120]})")
            if streak[destination] >= 5:
                progress(f"{destination} : 5 échecs de suite, arrêt des ajouts sur ce service.")
            continue
        done += 1
        streak[destination] = 0
        liked[destination].add(track["id"])
        links.append([f"{entry['origin']}|{entry['source']['id']}", f"{destination}|{track['id']}"])
        save(state / "links.json", links)
        with (state / "journal.csv").open("a", encoding="utf-8-sig", newline="") as handle:
            csv.writer(handle, delimiter=";").writerow(
                [datetime.now().isoformat(timespec="seconds"), destination, track["id"], cell(line(track))])
        progress(f"  [{number}/{len(entries)}] {destination} : {line(track)}")
    return done, failed


REPLACEABLE = ("remplacement à ajouter", "une version disponible est déjà likée")


def remove_replaced(plan: dict, backends: dict, state: Path, approved: set, progress=print) -> tuple[int, int]:
    """Retire un ancien titre inécoutable, seulement si son remplaçant est bien liké et écoutable."""
    done = failed = 0
    for service, backend in backends.items():
        wanted = [e for e in plan.get("unavailable", []) if e["destination"] == service and e.get("candidate")
                  and (e["status"] in REPLACEABLE or (service, e["candidate"]["id"]) in approved)]
        if not wanted:
            continue
        liked = {t.id for t in backend.liked()}  # relecture après les ajouts
        for entry in wanted:
            old, new = entry["source"], entry["candidate"]
            if old["id"] not in liked or old["id"] not in backend.unavailable:
                continue
            if new["id"] not in liked or new["id"] in backend.unavailable:
                progress(f"  Conservé ({service}), remplaçant absent ou inécoutable : {line(old)}")
                continue
            try:
                backend.unlike(old["id"])
            except Exception as error:
                failed += 1
                progress(f"  ÉCHEC du retrait {service} : {line(old)} ({str(error)[:120]})")
                continue
            done += 1
            with (state / "retraits.csv").open("a", encoding="utf-8-sig", newline="") as handle:
                csv.writer(handle, delimiter=";").writerow(
                    [datetime.now().isoformat(timespec="seconds"), service, old["id"], cell(line(old)), new["id"], cell(line(new))])
            progress(f"  Retiré de {service} : {line(old)} (remplacé par {line(new)})")
    return done, failed


def read_libraries(backends: dict, state: Path, accept_drop: bool) -> dict[str, list[Track]]:
    previous = load(state / "counts.json", {})
    libraries = {}
    for name, backend in backends.items():
        libraries[name] = backend.liked()
        print(f"{name} : {len(libraries[name])} titres likés", flush=True)
        # Une liste soudain vide ou amputée signale une lecture ratée, pas des « je n'aime plus ».
        if not accept_drop and len(libraries[name]) < 0.8 * previous.get(name, 0):
            raise RuntimeError(f"{name} : {len(libraries[name])} titres lus contre {previous[name]} la fois précédente. "
                               "Rien n'a été modifié. Relancez, ou ajoutez --accepter-baisse si c'est normal.")
    save(state / "counts.json", {n: len(t) for n, t in libraries.items()})
    return libraries


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["connexion", "verifier", "apercu", "ajouter", "auto"])
    parser.add_argument("--max", type=int, help="nombre maximal d'ajouts (essai)")
    parser.add_argument("--accepter-baisse", action="store_true")
    parser.add_argument("--limite-auto", type=int, default=100,
                        help="en mode auto, ne rien écrire au-delà de ce nombre d'ajouts (défaut : 100)")
    parser.add_argument("--retirer-indisponibles", action="store_true",
                        help="après les ajouts, retire les titres inécoutables qui ont un remplaçant liké")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

    from playwright.sync_api import sync_playwright


    state = services.HOME / "state"
    state.mkdir(parents=True, exist_ok=True)
    if args.command == "connexion":
        print("Connectez-vous aux trois sites dans la fenêtre Chrome qui s'ouvre, puis FERMEZ-LA.")
        services.open_login_window()
        args.command = "verifier"

    with sync_playwright() as playwright:
        context = services.open_browser(playwright)
        try:
            backends, missing = {}, []
            for factory in services.SERVICES:
                try:
                    backends[factory.name] = factory(context)
                    print(f"{factory.name} : connecté")
                except services.NotLoggedIn:
                    missing.append(factory.name)
                    print(f"{factory.name} : NON connecté")
            if missing:
                print("Lancez la commande « connexion » pour : " + ", ".join(missing))
                return 1
            if args.command == "verifier":
                return 0
            libraries = read_libraries(backends, state, args.accepter_baisse)
            if args.command == "ajouter":
                plan = load(state / "plan.json", None)
                if not plan:
                    print("Aucun aperçu : lancez d'abord « 2-Apercu ».")
                    return 1
            else:
                plan = make_plan(libraries, backends, state)
                save(state / "plan.json", plan)
                print("\n" + write_reports(plan, libraries) + f"\n\nDétails dans {REPORTS}")
                if args.command == "apercu":
                    return 0
                # Sans personne pour relire, un volume anormal signale plutôt un problème de lecture.
                if len(plan["add"]) > args.limite_auto and args.max is None:
                    print(f"{len(plan['add'])} ajouts prévus, plus que la limite de {args.limite_auto} : "
                          "rien n'est écrit. Vérifiez l'aperçu puis lancez « ajouter ».")
                    return 3
            done, failed = apply_plan(plan, backends, libraries, state, args.max, approved_rows())
            print(f"\nAjoutés : {done}. Échecs : {failed}.")
            if args.retirer_indisponibles:
                removed, errors = remove_replaced(plan, backends, state, approved_rows())
                print(f"Retirés : {removed}. Échecs : {errors}.")
                failed += errors
            return 1 if failed else 0
        finally:
            context.close()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RuntimeError as error:
        print(f"Erreur : {error}")
        sys.exit(2)
