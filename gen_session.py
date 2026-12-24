"""Genere une StringSession Telethon. A lancer sur Termux, une seule fois."""
import os
import sys

try:
    from telethon import TelegramClient
    from telethon.sessions import StringSession
except ImportError:
    sys.exit("Telethon manquant : pip install telethon")


def main() -> None:
    print("=== Generateur de StringSession ===")
    print("API_ID / API_HASH : https://my.telegram.org -> API development tools\n")

    try:
        api_id = int(input("API_ID : ").strip())
    except ValueError:
        sys.exit("API_ID doit etre un nombre.")

    api_hash = input("API_HASH : ").strip()
    if not api_hash:
        sys.exit("API_HASH vide.")

    print("\nConnexion. Le code arrive dans Telegram, et le mot de passe 2FA si actif.\n")

    with TelegramClient(StringSession(), api_id, api_hash) as client:
        me = client.get_me()
        session = client.session.save()

        print("\n" + "=" * 60)
        print(f"Compte  : {me.first_name} — id {me.id}")
        print(f"Session :\n\n{session}\n")
        print("=" * 60)

        path = os.path.join(os.getcwd(), "session.txt")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(session + "\n")
        print(f"\nSauvegarde : {path}")
        print("Ne commit jamais cette chaine : acces complet au compte.")


if __name__ == "__main__":
    main()
