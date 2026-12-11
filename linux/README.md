# Serveur Linux

> Pas encore essayé sur un vrai serveur : les étapes ci-dessous sont à valider.

1. Installer Python 3.10+, `python3-venv`, Google Chrome (ou Chromium hors snap) et `xvfb`.
2. Copier le dépôt dans `~/musicsync`, puis `sh ~/musicsync/install.sh`.
3. Première connexion, avec un écran (bureau à distance, VNC ou `ssh -X`) :
   `sh ~/musicsync/musicsync.sh connexion`, se connecter aux trois sites, fermer Chrome.
4. Contrôle : `xvfb-run -a sh ~/musicsync/musicsync.sh apercu`
5. Planification :

```sh
mkdir -p ~/.config/systemd/user
cp ~/musicsync/linux/musicsync.* ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now musicsync.timer
loginctl enable-linger "$USER"   # pour tourner sans session ouverte
```

Journal : `journalctl --user -u musicsync`. Codes de sortie : 1 = service déconnecté ou ajout en échec,
2 = lecture anormale, 3 = trop d'ajouts pour le mode automatique.

La session du PC ne se copie pas : il faut se reconnecter sur le serveur. Le dossier `~/.musicsync/state`
(correspondances et historique, sans identifiants) peut en revanche être copié pour éviter de tout rechercher.
