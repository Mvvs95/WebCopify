# Clone Studio — mise en ligne 24/7

## Le moins cher avec nom de domaine (2026)

Hetzner Cloud **CX23** (2 vCPU, 4 Go, 40 Go NVMe, 20 To trafic) : 5,49 €/mois + 0,50 € pour l'IPv4 = **5,99 €/mois HT**. Domaine `.com` chez Cloudflare Registrar au prix coûtant : ~11 $/an (~0,90 €/mois). Total ~**7 €/mois HT**, moins cher qu'un Render payant ($7 + disque) avec un vrai VPS et disque persistant.

1. Acheter le domaine chez Cloudflare Registrar, mettre l'enregistrement `A` du domaine vers l'IPv4 du VPS (proxy Cloudflare **désactivé** / gris, Caddy gère le HTTPS).
2. Hetzner Cloud → créer CX23, Ubuntu 24.04, cocher une Primary IPv4.
3. Sur le VPS :

```bash
sudo apt update && sudo apt install -y docker.io docker-compose-plugin caddy git
git clone <ton-repo> /opt/clone-studio && cd /opt/clone-studio
sudo nano docker-compose.yml   # PHISH_PUBLIC_BASE=https://ton-domaine.tld
sudo nano Caddyfile            # remplacer ton-domaine.tld
docker compose up -d --build
sudo cp Caddyfile /etc/caddy/Caddyfile
sudo systemctl restart caddy
```

Caddy obtient le certificat Let's Encrypt automatiquement et renvoie vers `127.0.0.1:5000`. Ouvre les ports 80 et 443 (et 22 pour SSH) dans le pare-feu Hetzner. Les clones générés pointent vers `https://ton-domaine.tld/capture/<slug>`.

## Le point physique

Un PC éteint n'exécute aucun processus. Pour que le site réponde quand ta machine est éteinte, il faut un hôte toujours allumé : VPS, serveur maison qui reste allumé, ou service cloud. Le seul moyen de garder *ta* machine comme hôte est de l'empêcher de s'éteindre (BIOS : Wake-on-LAN / alimentation sur secteur, réveil par LAN ou minuteur, IP fixe, redirection de port) — dans ce cas elle n'est pas éteinte, elle est en veille et se réveille.

## Option 1 — VPS avec Docker (recommandé, 24/7)

Sur un VPS Ubuntu (Hetzner, OVH, DigitalOcean, Oracle) :

```bash
sudo apt update && sudo apt install -y docker.io docker-compose-plugin git
git clone <ton-repo> /opt/clone-studio
cd /opt/clone-studio
```

Édite `docker-compose.yml` : remplace `PHISH_PUBLIC_BASE` par l'URL publique réelle (`http://IP_DU_VPS:5000` ou `https://ton-domaine.tld`). C'est cette URL qui est intégrée dans les clones pour que la capture fonctionne ailleurs que sur le VPS.

```bash
docker compose up -d --build
docker compose logs -f
```

Le volume `./data` conserve les clones et les captures ; `restart: unless-stopped` relance le service après un reboot du VPS. Ouvre le port 5000 dans le pare-feu du VPS (`sudo ufw allow 5000/tcp`). Pour HTTPS + domaine : Caddy devant le port 5000, puis `PHISH_PUBLIC_BASE=https://ton-domaine.tld`.

## Option 2 — VPS sans Docker (systemd)

```bash
sudo apt install -y python3-venv python3-pip
sudo mkdir -p /opt/clone-studio && sudo chown $USER /opt/clone-studio
# copier app.py, cloner.py, capture.py, requirements.txt, templates/, static/ dans /opt/clone-studio
cd /opt/clone-studio
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
sudo cp deploy/clone-studio.service /etc/systemd/system/
sudo nano /etc/systemd/system/clone-studio.service   # PHISH_PUBLIC_BASE = ton URL
sudo systemctl daemon-reload
sudo systemctl enable --now clone-studio
systemctl status clone-studio
```

## Option 3 — Cloud (Render / Railway / Fly.io)

`render.yaml` est prêt : connecte le dépôt à Render, « New > Blueprint ».
- Définis `PHISH_PUBLIC_BASE` sur l'URL `https://<ton-service>.onrender.com` générée par Render.
- Le disque `/app/data` persiste les clones et captures sur le plan starter (le plan free n'a pas de disque persistant).
- `PHISH_BEHIND_PROXY=1` est déjà activé pour que Flask reconstruise correctement l'URL publique derrière le reverse proxy HTTPS.

Sur Railway / Fly.io : même `Dockerfile`, variables `PHISH_HOST=0.0.0.0`, `PHISH_PORT=5000`, `PHISH_BEHIND_PROXY=1`, `PHISH_PUBLIC_BASE=https://...`, et un volume monté sur `/app/data`.

## Option 4 — Windows, démarrage automatique (uniquement quand le PC est allumé)

Double-clic sur `install-service.bat` : crée une tâche planifiée `CloneStudio` au logon, sans fenêtre console.
Accès local : `http://127.0.0.1:5000`. Accès depuis le réseau : `PHISH_HOST=0.0.0.0`, puis ouverture du port 5000 dans le pare-feu Windows.

Commandes utiles :

```bat
schtasks /Run /TN "CloneStudio"
schtasks /End /TN "CloneStudio"
schtasks /Delete /TN "CloneStudio" /F
```

## Variables d'environnement

| Variable | Rôle | Défaut |
|---|---|---|
| `PHISH_HOST` | Interface d'écoute | `127.0.0.1` |
| `PHISH_PORT` / `PORT` | Port d'écoute | `5000` |
| `PHISH_PUBLIC_BASE` | Base publique écrite dans les clones pour `/capture/<slug>` | `request.host_url` |
| `PHISH_BEHIND_PROXY` | Fait confiance à `X-Forwarded-Proto/Host` (Nginx, Caddy, Render) | désactivé |
| `REDTIGER_DIR` | Chemin vers `RedTiger-Tools-main` pour le moteur `redtiger` | `C:\Users\skutt\Desktop\RedTiger-Tools-main` |

## Choix de l'emplacement de sauvegarde

Le bouton **Choose save location…** ouvre le dialogue natif de Windows via l'API `showSaveFilePicker` (Chrome / Edge, sur `localhost` ou HTTPS) et écrit le fichier exactement là où tu le choisis. Sur Firefox/Safari ou en HTTP sur une IP LAN, le bouton **Download HTML** prend le relais avec le téléchargement classique du navigateur.
