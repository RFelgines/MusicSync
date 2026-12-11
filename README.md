# MusicSync

Synchronise les titres likés entre **Spotify, Deezer et YouTube Music** : tout titre liké sur l'un est liké sur les
autres. Gratuit, sans compte développeur, sans clé d'API, sans copier-coller de cookies, et sans IA : des règles fixes.

*Keeps liked songs in sync across Spotify, Deezer and YouTube Music. Documentation is in French.*

> **Avertissement.** L'outil utilise les interfaces web non officielles des trois services. Il peut cesser de
> fonctionner à tout moment et son usage peut être contraire à leurs conditions d'utilisation. À vos risques.

## Installation
Il faut Python 3.10+ et Google Chrome (Chromium sous Linux).

- Windows : double-cliquer sur `install.cmd`.
- Linux, macOS : `sh install.sh`. Pour un serveur, voir [linux/README.md](linux/README.md).

## Utilisation
| Windows | Linux, macOS | Rôle |
|---|---|---|
| `1-Connexion.cmd` | `sh musicsync.sh connexion` | Se connecter aux trois sites dans la fenêtre Chrome, puis la fermer |
| `2-Apercu.cmd` | `sh musicsync.sh apercu` | Calculer les changements **sans rien écrire** |
| `3-Ajouter.cmd` | `sh musicsync.sh ajouter` | Appliquer ce que le dernier aperçu a montré |
| `4-Synchro-automatique.cmd` | `sh musicsync.sh auto` | Aperçu puis ajout des correspondances sûres |

Options : `--max N` (essai sur N ajouts), `--retirer-indisponibles`, `--limite-auto N` (100 par défaut).

Les rapports sont écrits dans `rapports/` : résumé, ajouts prévus, introuvables, titres indisponibles, et
`a_verifier.csv` (séparateur `;`, UTF-8) : mettre `oui` dans la colonne `ajouter` pour les cas douteux à garder.

## Correspondances
Titre, artiste, durée et mentions de version (live, remix, acoustique…). Une correspondance sûre demande le même
titre, le même artiste, la même version et au plus 5 secondes d'écart. Le reste attend une validation.
Le premier passage sur une grande bibliothèque prend plusieurs dizaines de minutes ; les suivants sont plus courts.

## Retraits
Par défaut l'outil ne fait qu'ajouter. Avec `--retirer-indisponibles`, un titre liké devenu inécoutable est retiré
**seulement si** un remplaçant écoutable est bien liké ; chaque retrait est noté dans `state/retraits.csv`.

## Limites
- Un titre retiré à la main sur un seul service sera rajouté : le retirer des trois.
- Les « J'aime » de vidéos YouTube hors YouTube Music ne sont pas tous pris en compte.
- Les playlists ne sont pas encore synchronisées.

## Sécurité
`~/.musicsync` (Windows : `%USERPROFILE%\.musicsync`) contient le profil Chrome connecté : il donne accès aux
comptes. Ne pas le partager, ni le placer dans un dossier synchronisé dans le cloud.

## Développement
`python -m unittest test_musicsync` (tests hors ligne).

## Crédits et licence
MIT. Les techniques d'accès viennent de [music-liked-sync](https://github.com/rabilrbl/music-liked-sync) et
[SongMirror](https://github.com/ahnafnafee/songmirror), tous deux sous licence MIT (voir `LICENSES/`).
