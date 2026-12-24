# Hmb_Dowloader_Bot
# tg-extract

Extraction de publications Telegram (texte, image, vidéo, fichier) depuis un compte membre.

Le bot n'a aucun droit admin et n'est membre d'aucun canal. Il pilote une session de compte
qui lit les publications avec les droits normaux de l'utilisateur.

## Termux

```bash
pkg update -y && pkg upgrade -y
pkg install -y python git
pip install --upgrade pip
pip install telethon
```

API_ID / API_HASH sur https://my.telegram.org → *API development tools*.

```bash
git clone https://github.com/<toi>/tg-extract.git
cd tg-extract
python gen_session.py
```

## Render

New Web Service, runtime Python 3, plan Free, Frankfurt. Build `pip install -r requirements.txt`,
start `python main.py`. Variables : `API_ID`, `API_HASH`, `SESSION_STRING`, `BOT_TOKEN`,
`ALLOWED_USER_IDS`, `PYTHON_VERSION=3.11.9`.

## UptimeRobot

Moniteur HTTP(s) sur `https://<service>.onrender.com/health`, 5 minutes.

## Usage

Copier le lien d'une publication, l'envoyer au bot.

```
https://t.me/nomducanal/123
https://t.me/c/1234567890/123
https://t.me/c/1234567890/100-110
```
