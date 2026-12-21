"""Temporäres Meta-Engagement-Polling bis zum VPS/Webhook.

Liest ausschließlich öffentliche Kommentare über die vorhandenen Meta-Zugänge,
übergibt neue Events an Agent 17/18 und informiert Bülent per Telegram.
Keine Antworten, Likes, Follows oder Publisher-Aufrufe.
"""
from __future__ import annotations

import os
from pathlib import Path
import requests

import instagram_engagement
import facebook_engagement
from telegram_bot import send_message

IG_API = "https://graph.instagram.com/v23.0"
FB_API = "https://graph.facebook.com/v26.0"
INIT_FILE = Path("memory/META_ENGAGEMENT_POLL_INITIALIZED")


def _is_meta_auth_error(exc: Exception) -> bool:
    """Erkennt Meta OAuth-Fehler, insbesondere abgelaufene/ungültige Tokens."""
    message = str(exc).lower()
    return '"code":190' in message or '"code": 190' in message or "error validating access token" in message


def _get(url: str, token: str, **params):
    params["access_token"] = token
    r = requests.get(url, params=params, timeout=45)
    if r.status_code != 200:
        raise RuntimeError(f"Meta API {r.status_code}: {r.text[:500]}")
    return r.json()


def poll_instagram(notify: bool = True) -> tuple[int, list[str]]:
    user_id = os.environ.get("INSTAGRAM_USER_ID", "").strip()
    token = os.environ.get("INSTAGRAM_ACCESS_TOKEN", "").strip()
    if not user_id or not token:
        return 0, ["Instagram: Secrets fehlen – übersprungen."]

    created = 0
    notes: list[str] = []
    media = _get(f"{IG_API}/{user_id}/media", token, fields="id,timestamp", limit=50).get("data", [])
    for item in media:
        media_id = str(item.get("id") or "")
        if not media_id:
            continue
        try:
            comments = _get(
                f"{IG_API}/{media_id}/comments",
                token,
                fields="id,text,username,timestamp",
                limit=100,
            ).get("data", [])
        except RuntimeError as exc:
            notes.append(f"Instagram Media {media_id}: {exc}")
            if _is_meta_auth_error(exc):
                break
            continue
        for c in comments:
            event = instagram_engagement.ingest({
                "event_id": c.get("id"),
                "event_type": "comment",
                "username": c.get("username"),
                "media_id": media_id,
                "text": c.get("text"),
                "timestamp": c.get("timestamp"),
            })
            if event.get("status") == "DUPLICATE":
                continue
            created += 1
            if not notify:
                continue
            send_message(
                f"📩 Instagram {event['ticket_id']} | {event['category']}\n"
                f"@{event.get('username') or 'unbekannt'}: {event.get('text','')[:500]}\n\n"
                f"Kommandos: info {event['ticket_id']} · ändern {event['ticket_id']} <Text> · ignorieren {event['ticket_id']}"
            )
    return created, notes


def poll_facebook(notify: bool = True) -> tuple[int, list[str]]:
    page_id = os.environ.get("FACEBOOK_PAGE_ID", "").strip()
    token = os.environ.get("FACEBOOK_PAGE_TOKEN", "").strip()
    if not page_id or not token:
        return 0, ["Facebook: Secrets fehlen – übersprungen."]

    created = 0
    notes: list[str] = []
    posts = _get(f"{FB_API}/{page_id}/feed", token, fields="id,created_time", limit=50).get("data", [])
    for post in posts:
        post_id = str(post.get("id") or "")
        if not post_id:
            continue
        try:
            comments = _get(
                f"{FB_API}/{post_id}/comments",
                token,
                fields="id,message,from,created_time",
                limit=100,
            ).get("data", [])
        except RuntimeError as exc:
            notes.append(f"Facebook Post {post_id}: {exc}")
            if _is_meta_auth_error(exc):
                break
            continue
        for c in comments:
            actor = c.get("from") or {}
            event = facebook_engagement.ingest({
                "event_id": c.get("id"),
                "event_type": "comment",
                "actor_name": actor.get("name"),
                "post_id": post_id,
                "text": c.get("message"),
                "timestamp": c.get("created_time"),
            })
            if event.get("status") == "DUPLICATE":
                continue
            created += 1
            if not notify:
                continue
            send_message(
                f"📩 Facebook {event['ticket_id']} | {event['category']}\n"
                f"{event.get('actor_name') or 'unbekannt'}: {event.get('text','')[:500]}\n\n"
                f"Kommandos: info {event['ticket_id']} · ändern {event['ticket_id']} <Text> · ignorieren {event['ticket_id']}"
            )
    return created, notes


def main() -> int:
    failures = []
    total = 0
    auth_warnings = False
    first_run = not INIT_FILE.exists()
    if first_run:
        print("FIRST RUN: vorhandene Kommentare werden nur als gesehen initialisiert; keine Telegram-Tickets.")

    pollers = [("Instagram", poll_instagram)]
    if os.environ.get("ENABLE_FACEBOOK_ENGAGEMENT", "false").strip().lower() in {"1", "true", "yes", "on"}:
        pollers.append(("Facebook", poll_facebook))
    else:
        print("Facebook Engagement: pausiert.")

    for name, fn in pollers:
        try:
            count, notes = fn(notify=not first_run)
            total += count
            print(f"{name}: {count} neue Interaktionen.")
            for note in notes:
                print("WARNUNG:", note)
                if _is_meta_auth_error(RuntimeError(note)):
                    auth_warnings = True
                    try:
                        send_message(
                            f"⚠️ {name}: Meta-Zugangstoken ungültig oder abgelaufen (OAuth code 190). "
                            "Polling übersprungen; GitHub Secret erneuern."
                        )
                    except Exception as notify_exc:
                        print(f"WARNUNG: Telegram-Benachrichtigung fehlgeschlagen: {notify_exc}")
        except Exception as exc:
            if _is_meta_auth_error(exc):
                auth_warnings = True
                warning = (
                    f"{name}: Meta-Zugangstoken ungültig oder abgelaufen (OAuth code 190). "
                    "Polling übersprungen; GitHub Secret erneuern, damit der Abruf wieder funktioniert."
                )
                print("WARNUNG:", warning)
                try:
                    send_message("⚠️ " + warning)
                except Exception as notify_exc:
                    print(f"WARNUNG: Telegram-Benachrichtigung fehlgeschlagen: {notify_exc}")
                continue
            failures.append(f"{name}: {exc}")
            print("FEHLER:", failures[-1])

    if first_run and not failures and not auth_warnings:
        INIT_FILE.parent.mkdir(parents=True, exist_ok=True)
        INIT_FILE.write_text("initialized\n", encoding="utf-8")
        print(f"FIRST RUN abgeschlossen: {total} vorhandene Interaktionen initialisiert, 0 Telegram-Tickets.")
    else:
        if first_run and auth_warnings:
            print("FIRST RUN nicht abgeschlossen: Meta-Zugangstoken ungültig; Initialisierungsmarker bleibt unverändert.")
        print(f"Engagement-Polling abgeschlossen: {total} neue Interaktionen.")
    if failures:
        send_message("⚠️ Engagement-Polling teilweise fehlgeschlagen:\n" + "\n".join(failures))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
