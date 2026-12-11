# Serveur Linux

> Pas encore essayé sur un vrai serveur : les étapes ci-dessous sont à valider.

Le code est installé en lecture seule dans `/opt/musicsync` ; un compte dédié garde le profil connecté, les
correspondances et les rapports dans `/var/lib/musicsync`.

1. Installer Python 3.10+, `python3-venv`, Google Chrome (ou Chromium hors snap), `xvfb` et `x11vnc`.
2. Installation :

```sh
sudo git clone https://github.com/RFelgines/MusicSync /opt/musicsync
sudo useradd --system --home-dir /var/lib/musicsync --shell /usr/sbin/nologin musicsync
sudo install -d -m 700 -o musicsync -g musicsync /var/lib/musicsync
sudo -u musicsync env MUSICSYNC_HOME=/var/lib/musicsync sh /opt/musicsync/install.sh
```

3. Première connexion, serveur sans écran. Sur le serveur, ouvrir un écran virtuel visible par VNC sur la seule
   boucle locale, avec un mot de passe, puis la fenêtre de connexion :

```sh
sudo -u musicsync env HOME=/var/lib/musicsync MUSICSYNC_HOME=/var/lib/musicsync \
  xvfb-run -a sh -c 'x11vnc -display "$DISPLAY" -localhost -rfbport 5900 -passwd CHOISIR -bg \
  && sh /opt/musicsync/musicsync.sh connexion'
```

   Depuis son ordinateur : `ssh -L 5900:localhost:5900 utilisateur@serveur`, puis un client VNC sur
   `localhost:5900`. Se connecter aux trois sites et fermer Chrome : `x11vnc` s'arrête avec l'écran virtuel.
4. Contrôle, sans rien écrire sur les comptes :

```sh
sudo -u musicsync env HOME=/var/lib/musicsync MUSICSYNC_HOME=/var/lib/musicsync \
  xvfb-run -a sh /opt/musicsync/musicsync.sh apercu
```

5. Une fois l'aperçu vérifié, planification chaque nuit :

```sh
sudo cp /opt/musicsync/linux/musicsync.service /opt/musicsync/linux/musicsync.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now musicsync.timer
```

Journal : `journalctl -u musicsync`. Codes de sortie : 1 = service déconnecté ou ajout en échec,
2 = lecture anormale, 3 = trop d'ajouts pour le mode automatique.

La session du PC ne se copie pas : il faut se reconnecter sur le serveur. Le dossier `~/.musicsync/state`
(correspondances et historique, sans identifiants) peut en revanche être copié pour éviter de tout rechercher.
