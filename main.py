"""Extraction de publications Telegram via une session de compte.

Aucun droit admin n'est necessaire : le client utilisateur est membre du canal
et lit les publications avec les droits normaux du compte.
Le bot ne sert que d'interface : tu lui envoies un lien, il te renvoie le contenu.
"""

import asyncio
import logging
import os
import re
import tempfile
from pathlib import Path

from aiohttp import web
from telethon import TelegramClient, events
from telethon.errors import FloodWaitError
from telethon.sessions import StringSession
from telethon.tl.types import PeerChannel

logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    level=logging.INFO,
)
logging.getLogger("telethon").setLevel(logging.WARNING)
log = logging.getLogger("extract")

API_ID = int(os.environ["API_ID"])
API_HASH = os.environ["API_HASH"]
SESSION_STRING = os.environ["SESSION_STRING"]
BOT_TOKEN = os.environ["BOT_TOKEN"]
PORT = int(os.environ.get("PORT", "10000"))

ALLOWED = {
    int(x) for x in os.environ.get("ALLOWED_USER_IDS", "").replace(" ", "").split(",") if x
}
MAX_MB = int(os.environ.get("MAX_MB", "1900"))
PAUSE = max(0.4, float(os.environ.get("PAUSE", "1.5")))
ALBUM_SPAN = 10

user = TelegramClient(
    StringSession(SESSION_STRING),
    API_ID,
    API_HASH,
    device_model="Render extractor",
    system_version="Linux",
)
bot = TelegramClient(StringSession(), API_ID, API_HASH)

ENTITIES: dict[str, object] = {}
SAVE_TO_ME: dict[int, bool] = {}
STOP_FLAGS: dict[int, bool] = {}
JOB_LOCK = asyncio.Lock()

LINK_RE = re.compile(
    r"(?:https?://)?(?:t\.me|telegram\.me)/"
    r"(?:(?P<invite>\+[\w-]+)"
    r"|c/(?P<pid>\d+)"
    r"|(?P<public>[A-Za-z][\w]{3,}))"
    r"(?:/(?P<start>\d+)(?:-(?P<end>\d+))?)?"
)

HELP = (
    "Envoie un lien de publication, je te renvoie le contenu.\n\n"
    "Formats acceptes :\n"
    "  https://t.me/nomducanal/123\n"
    "  https://t.me/c/1234567890/123  (canal prive)\n"
    "  https://t.me/c/1234567890/100-110  (plage)\n"
    "  plusieurs liens d'un coup, un par ligne\n\n"
    "/save — basculer la copie aussi vers tes Messages enregistres\n"
    "/dump <lien du canal> <n> — extraire les n derniers messages\n"
    "/stop — arreter\n/status — etat\n/id — tes ids"
)


def allowed(uid: int) -> bool:
    return not ALLOWED or uid in ALLOWED


async def safe(factory, tries: int = 6):
    for attempt in range(tries):
        try:
            return await factory()
        except FloodWaitError as exc:
            log.warning("FloodWait %ss (%s)", exc.seconds, attempt + 1)
            await asyncio.sleep(exc.seconds + 3)
    raise RuntimeError("FloodWait persistant")


# --------------------------------------------------------------------------- liens


def parse_links(text: str) -> list[re.Match]:
    return [
        m
        for m in LINK_RE.finditer(text)
        if m.group("start") or m.group("invite") or m.group("public")
    ]


async def resolve(match: re.Match):
    if match.group("invite"):
        key = match.group("invite")
        if key not in ENTITIES:
            from telethon import functions

            invite = await user(
                functions.messages.CheckChatInviteRequest(hash=key.lstrip("+"))
            )
            if not getattr(invite, "chat", None):
                raise ValueError("invitation non membre")
            ENTITIES[key] = invite.chat
        return ENTITIES[key]

    if match.group("pid"):
        key = match.group("pid")
        if key not in ENTITIES:
            ENTITIES[key] = PeerChannel(int("-100" + key))
        return ENTITIES[key]

    key = match.group("public").lower()
    if key not in ENTITIES:
        ENTITIES[key] = await user.get_entity(key)
    return ENTITIES[key]


def wanted_ids(match: re.Match) -> list[int]:
    start = match.group("start")
    end = match.group("end")
    if not start:
        return []
    first = int(start)
    last = int(end) if end else first
    if last < first:
        first, last = last, first
    return list(range(first, last + 1))


# --------------------------------------------------------------------------- collecte


async def fetch(entity, ids: list[int]) -> list:
    if not ids:
        return []
    messages = await user.get_messages(entity, ids=ids)
    if not isinstance(messages, list):
        messages = [messages]
    return [m for m in messages if m is not None]


async def expand_album(entity, message) -> list:
    if not getattr(message, "grouped_id", None):
        return [message]
    span = range(max(1, message.id - ALBUM_SPAN), message.id + ALBUM_SPAN + 1)
    around = await fetch(entity, list(span))
    group = [m for m in around if getattr(m, "grouped_id", None) == message.grouped_id]
    return sorted(group, key=lambda m: m.id) or [message]


# --------------------------------------------------------------------------- envoi


def filename_for(message) -> str:
    file = message.file
    if file and file.name:
        return file.name
    ext = (file.ext if file and file.ext else ".bin").lstrip(".")
    return f"{message.id}.{ext}"


async def deliver(uid: int, message) -> None:
    targets = [uid]
    if SAVE_TO_ME.get(uid):
        targets.append("me")

    for target in targets:
        if message.media and message.file:
            size_mb = (message.file.size or 0) / 1_048_576
            if size_mb > MAX_MB:
                await bot.send_message(
                    uid, f"Media {message.id} trop lourd ({size_mb:.0f} Mo), ignore."
                )
                continue
            with tempfile.TemporaryDirectory() as folder:
                path = os.path.join(folder, filename_for(message))
                await safe(lambda: message.download_media(file=path))
                if not os.path.exists(path):
                    await bot.send_message(
                        uid, f"Echec du telechargement du media {message.id}."
                    )
                    continue
                caption = (message.text or "")[:1024]
                await safe(
                    lambda: user.send_file(
                        target, path, caption=caption, force_document=True
                    )
                )
        elif message.text:
            await safe(lambda: user.send_message(target, message.text))
        elif message.media:
            await safe(
                lambda: user.forward_messages(
                    target, message.id, from_peer=message.peer_id
                )
            )
        else:
            await bot.send_message(uid, f"Message {message.id} sans contenu exploitable.")

    await asyncio.sleep(PAUSE)


async def handle_link(uid: int, match: re.Match) -> int:
    entity = await resolve(match)
    ids = wanted_ids(match)

    if ids:
        messages = await fetch(entity, ids)
    else:
        messages = [m async for m in user.iter_messages(entity, limit=50)][::-1]

    if not messages:
        await bot.send_message(uid, "Rien trouve : lien invalide ou message supprime.")
        return 0

    seen: set[int] = set()
    count = 0
    for message in messages:
        if STOP_FLAGS.get(uid):
            break
        for item in await expand_album(entity, message):
            if item.id in seen:
                continue
            seen.add(item.id)
            await deliver(uid, item)
            count += 1
    return count


# --------------------------------------------------------------------------- commandes


@bot.on(events.NewMessage(pattern=r"^/(start|help)$"))
async def cmd_start(event: events.NewMessage.Event) -> None:
    if not allowed(event.sender_id):
        await event.reply(f"Non autorise.\nTon id : {event.sender_id}")
        return
    await event.reply(HELP)


@bot.on(events.NewMessage(pattern=r"^/id$"))
async def cmd_id(event: events.NewMessage.Event) -> None:
    await event.reply(f"chat_id : {event.chat_id}\nsender_id : {event.sender_id}")


@bot.on(events.NewMessage(pattern=r"^/save$"))
async def cmd_save(event: events.NewMessage.Event) -> None:
    if not allowed(event.sender_id):
        return
    SAVE_TO_ME[event.sender_id] = not SAVE_TO_ME.get(event.sender_id, False)
    await event.reply(
        "Copie vers tes Messages enregistres : "
        + ("activee" if SAVE_TO_ME[event.sender_id] else "desactivee")
    )


@bot.on(events.NewMessage(pattern=r"^/status$"))
async def cmd_status(event: events.NewMessage.Event) -> None:
    if not allowed(event.sender_id):
        return
    await event.reply(
        f"occupation : {JOB_LOCK.locked()}\n"
        f"sauvegarde : {SAVE_TO_ME.get(event.sender_id, False)}\n"
        f"userbot connecte : {user.is_connected()}"
    )


@bot.on(events.NewMessage(pattern=r"^/stop$"))
async def cmd_stop(event: events.NewMessage.Event) -> None:
    STOP_FLAGS[event.sender_id] = True
    await event.reply("Arret demande.")


@bot.on(events.NewMessage(pattern=r"^/dump(?:\s+(\S+))?(?:\s+(\d+))?$"))
async def cmd_dump(event: events.NewMessage.Event) -> None:
    if not allowed(event.sender_id):
        return
    raw = (event.pattern_match.group(1) or "").strip()
    count = int(event.pattern_match.group(2) or 100)

    match = LINK_RE.search(raw) if raw else None
    if match is None:
        await event.reply("Usage : /dump https://t.me/c/1234567890 200")
        return

    uid = event.sender_id
    STOP_FLAGS[uid] = False
    await event.reply(f"Extraction des {count} derniers messages...")

    async def job():
        async with JOB_LOCK:
            try:
                entity = await resolve(match)
                batch = [m async for m in user.iter_messages(entity, limit=count)][::-1]
                for message in batch:
                    if STOP_FLAGS.get(uid):
                        break
                    await deliver(uid, message)
                await bot.send_message(uid, "Termine.")
            except Exception as exc:
                log.exception("dump")
                await bot.send_message(uid, f"Erreur : {exc}")

    if JOB_LOCK.locked():
        await event.reply("Un travail est deja en cours.")
        return
    asyncio.create_task(job())


@bot.on(events.NewMessage())
async def cmd_links(event: events.NewMessage.Event) -> None:
    if event.text.startswith("/"):
        return
    if not allowed(event.sender_id):
        await event.reply(f"Non autorise.\nTon id : {event.sender_id}")
        return

    matches = parse_links(event.text)
    if not matches:
        return

    uid = event.sender_id
    if JOB_LOCK.locked():
        await event.reply("Traitement deja en cours, patiente ou /stop.")
        return

    STOP_FLAGS[uid] = False

    async def job():
        async with JOB_LOCK:
            total = 0
            failures = 0
            for match in matches:
                if STOP_FLAGS.get(uid):
                    break
                try:
                    total += await handle_link(uid, match)
                except Exception as exc:
                    failures += 1
                    log.exception("lien %s", match.group(0))
                    await bot.send_message(uid, f"Lien echoue ({match.group(0)}) : {exc}")
            summary = f"{total} publication(s) extraite(s)."
            if failures:
                summary += f" {failures} lien(s) en echec."
            if STOP_FLAGS.get(uid):
                summary += " Arrete."
            await bot.send_message(uid, summary)

    asyncio.create_task(job())


# --------------------------------------------------------------------------- web


async def health(_request: web.Request) -> web.Response:
    return web.json_response(
        {"ok": True, "userbot": user.is_connected(), "bot": bot.is_connected()}
    )


async def start_web() -> None:
    app = web.Application()
    app.router.add_get("/", health)
    app.router.add_get("/health", health)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", PORT).start()
    log.info("HTTP sur %s", PORT)


# --------------------------------------------------------------------------- demarrage


async def main() -> None:
    await start_web()

    await user.connect()
    if not await user.is_user_authorized():
        raise SystemExit("SESSION_STRING invalide ou revoquee.")
    me = await user.get_me()
    log.info("Compte : %s (id %s)", me.first_name, me.id)

    await bot.start(bot_token=BOT_TOKEN)
    log.info("Bot pret.")

    await bot.run_until_disconnected()


if __name__ == "__main__":
    asyncio.run(main())
