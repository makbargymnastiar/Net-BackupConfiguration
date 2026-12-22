"""
Notification service - sends backup outcomes to Slack, Telegram and Email.

Settings live as one JSON document in the config_settings table (key
"notification_settings"). Secrets (Slack webhook, Telegram bot token, SMTP
password) are never returned to the browser: the API exposes only whether
one is stored, and an empty value on save keeps the stored secret.

Backup notifications are sent from a background thread so a slow channel
never delays the backup request or status polling.
"""

import copy
import json
import re
import smtplib
import ssl
import threading
from email.message import EmailMessage

import requests

from database import get_config_setting, set_config_setting

SETTINGS_KEY = "notification_settings"
SECRET_FIELDS = {
    "slack": ("webhook_url",),
    "telegram": ("bot_token",),
    "email": ("password",),
}
REQUEST_TIMEOUT = 10

# Placeholders usable in every message template, e.g. "{device} {result}".
TEMPLATE_FIELDS = (
    "title", "device", "ip", "result", "changes", "added", "removed",
    "modified", "type", "time",
)
DEFAULT_TEMPLATE = (
    "{title}\n"
    "Device: {device} ({ip})\n"
    "Result: {result}\n"
    "Changes: {changes}\n"
    "Type: {type} backup\n"
    "Time: {time}"
)
DEFAULT_EMAIL_SUBJECT = "{title}"
MAX_TEMPLATE_LENGTH = 2000

DEFAULT_SETTINGS = {
    "events": {
        "on_failure": True,
        "on_change": True,
        "on_success_no_change": False,
    },
    "slack": {"enabled": False, "webhook_url": "", "template": DEFAULT_TEMPLATE},
    "telegram": {
        "enabled": False,
        "bot_token": "",
        "chat_id": "",
        "template": DEFAULT_TEMPLATE,
    },
    "email": {
        "enabled": False,
        "host": "",
        "port": 587,
        "security": "starttls",  # starttls | ssl | none
        "username": "",
        "password": "",
        "from_addr": "",
        "to_addrs": "",
        "subject_template": DEFAULT_EMAIL_SUBJECT,
        "template": DEFAULT_TEMPLATE,
    },
}


class NotificationError(Exception):
    """A channel rejected the message or is misconfigured."""


# ---------------------------------------------------------------- settings


def _merge(base, override):
    result = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(result.get(key), dict) and isinstance(value, dict):
            result[key] = _merge(result[key], value)
        elif key in result:
            result[key] = value
    return result


def get_settings():
    """Full settings including secrets (server-side use only)."""
    raw = get_config_setting(SETTINGS_KEY, "")
    try:
        stored = json.loads(raw) if raw else {}
    except ValueError:
        stored = {}
    return _merge(DEFAULT_SETTINGS, stored if isinstance(stored, dict) else {})


def get_public_settings():
    """Settings safe to send to the browser: secrets replaced by has_* flags."""
    settings = get_settings()
    for channel, fields in SECRET_FIELDS.items():
        for field in fields:
            settings[channel][f"has_{field}"] = bool(settings[channel].get(field))
            settings[channel][field] = ""
    return settings


def _clean_bool(value):
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


def save_settings(data):
    """Validate and store settings. Empty secret fields keep the stored value."""
    if not isinstance(data, dict):
        raise ValueError("Invalid settings payload")
    current = get_settings()
    updated = _merge(current, data)

    for key in DEFAULT_SETTINGS["events"]:
        updated["events"][key] = _clean_bool(updated["events"].get(key))
    for channel in ("slack", "telegram", "email"):
        updated[channel]["enabled"] = _clean_bool(updated[channel].get("enabled"))
        for field, value in list(updated[channel].items()):
            if isinstance(value, str):
                updated[channel][field] = value.strip()
        for field in SECRET_FIELDS[channel]:
            if not updated[channel].get(field):
                updated[channel][field] = current[channel].get(field, "")

    for channel in ("slack", "telegram", "email"):
        for field in ("template", "subject_template"):
            if field not in updated[channel]:
                continue
            value = str(updated[channel].get(field) or "")
            if not value.strip():
                value = DEFAULT_EMAIL_SUBJECT if field == "subject_template" else DEFAULT_TEMPLATE
            if len(value) > MAX_TEMPLATE_LENGTH:
                raise ValueError(f"Message template is longer than {MAX_TEMPLATE_LENGTH} characters")
            updated[channel][field] = value.replace("\r\n", "\n")

    email = updated["email"]
    try:
        email["port"] = int(email.get("port") or 0)
    except (TypeError, ValueError):
        raise ValueError("SMTP port must be a number")
    if email["security"] not in {"starttls", "ssl", "none"}:
        raise ValueError("SMTP security must be starttls, ssl or none")

    slack = updated["slack"]
    if slack["enabled"] and not slack["webhook_url"].startswith("https://"):
        raise ValueError("Slack webhook URL must start with https://")
    telegram = updated["telegram"]
    if telegram["enabled"] and not (telegram["bot_token"] and telegram["chat_id"]):
        raise ValueError("Telegram needs both a bot token and a chat ID")
    if email["enabled"] and not (
        email["host"] and email["port"] and email["from_addr"] and _recipients(email)
    ):
        raise ValueError("Email needs SMTP host, port, sender and recipients")

    set_config_setting(SETTINGS_KEY, json.dumps(updated), category="notifications")
    return get_public_settings()


def clear_secret(channel, field):
    settings = get_settings()
    if field not in SECRET_FIELDS.get(channel, ()):
        raise ValueError("Unknown secret field")
    settings[channel][field] = ""
    settings[channel]["enabled"] = False
    set_config_setting(SETTINGS_KEY, json.dumps(settings), category="notifications")
    return get_public_settings()


# ---------------------------------------------------------------- channels


def _recipients(email_settings):
    raw = email_settings.get("to_addrs") or ""
    return [addr.strip() for addr in raw.replace(";", ",").split(",") if addr.strip()]


def render_template(template, values):
    """Fill {placeholders}; unknown ones are left as typed."""
    return re.sub(
        r"\{(\w+)\}",
        lambda m: str(values.get(m.group(1), m.group(0))),
        template or "",
    )


def _chat_ids(raw):
    return [c.strip() for c in str(raw or "").replace(";", ",").split(",") if c.strip()]


def _send_slack(settings, values):
    url = settings["slack"].get("webhook_url")
    if not url:
        raise NotificationError("Slack webhook URL is not set")
    text = render_template(settings["slack"].get("template") or DEFAULT_TEMPLATE, values)
    response = requests.post(url, json={"text": text}, timeout=REQUEST_TIMEOUT)
    if response.status_code >= 300:
        raise NotificationError(f"Slack returned HTTP {response.status_code}")


def _send_telegram(settings, values):
    token = settings["telegram"].get("bot_token")
    chat_ids = _chat_ids(settings["telegram"].get("chat_id"))
    if not token or not chat_ids:
        raise NotificationError("Telegram bot token or chat ID is not set")
    text = render_template(settings["telegram"].get("template") or DEFAULT_TEMPLATE, values)
    errors = []
    for chat_id in chat_ids:
        response = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": text},
            timeout=REQUEST_TIMEOUT,
        )
        try:
            ok = response.json().get("ok", False)
            description = response.json().get("description", "")
        except ValueError:
            ok, description = False, ""
        if response.status_code >= 300 or not ok:
            # Never echo the URL: it contains the bot token.
            errors.append(
                f"chat {chat_id}: HTTP {response.status_code}"
                + (f" {description}" if description else "")
            )
    if errors:
        raise NotificationError("Telegram rejected the message (" + "; ".join(errors) + ")")


def _send_email(settings, values):
    cfg = settings["email"]
    subject = render_template(
        cfg.get("subject_template") or DEFAULT_EMAIL_SUBJECT, values
    ).replace("\n", " ").strip()
    body = render_template(cfg.get("template") or DEFAULT_TEMPLATE, values)
    recipients = _recipients(cfg)
    if not cfg.get("host") or not cfg.get("from_addr") or not recipients:
        raise NotificationError("SMTP host, sender or recipients are not set")
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = cfg["from_addr"]
    message["To"] = ", ".join(recipients)
    message.set_content(body)

    port = int(cfg.get("port") or (465 if cfg["security"] == "ssl" else 587))
    try:
        if cfg["security"] == "ssl":
            server = smtplib.SMTP_SSL(
                cfg["host"], port, timeout=REQUEST_TIMEOUT,
                context=ssl.create_default_context(),
            )
        else:
            server = smtplib.SMTP(cfg["host"], port, timeout=REQUEST_TIMEOUT)
        with server:
            if cfg["security"] == "starttls":
                server.starttls(context=ssl.create_default_context())
            if cfg.get("username"):
                server.login(cfg["username"], cfg.get("password") or "")
            server.send_message(message)
    except (smtplib.SMTPException, OSError) as exc:
        raise NotificationError(f"SMTP error: {exc}") from exc


SENDERS = {
    "slack": _send_slack,
    "telegram": _send_telegram,
    "email": _send_email,
}


def send_test(channel):
    """Send a test message through one channel; raises NotificationError."""
    if channel not in SENDERS:
        raise NotificationError("Unknown channel")
    SENDERS[channel](get_settings(), sample_values())


# ---------------------------------------------------------------- backups


def build_values(name, ip, status, added, removed, changed, timestamp, source):
    """Placeholder values for one backup outcome."""
    has_change = any((added or 0, removed or 0, changed or 0))
    if status == "SUCCESS":
        title = f"[Config changed] {name}" if has_change else f"[Backup OK] {name}"
        result = "Backup completed"
        changes = (
            f"+{added or 0} added, -{removed or 0} removed, ~{changed or 0} modified"
            if has_change
            else "No configuration change"
        )
    else:
        title = f"[Backup FAILED] {name}"
        result = "Backup failed / not connected"
        changes = "-"
    return {
        "title": title,
        "device": name,
        "ip": ip or "-",
        "result": result,
        "changes": changes,
        "added": added or 0,
        "removed": removed or 0,
        "modified": changed or 0,
        "type": "Manual" if source == "manual" else "Scheduled",
        "time": timestamp or "-",
    }


def sample_values():
    """Example values used by test messages and the UI preview."""
    values = build_values(
        "SW-CORE-01", "10.0.0.1", "SUCCESS", 3, 1, 2,
        "2026-12-22T09:00:00+07:00", "scheduled",
    )
    values["title"] = "[TEST] " + values["title"]
    return values


def _should_notify(events, status, added, removed, changed):
    if status != "SUCCESS":
        return events.get("on_failure", False)
    if any((added or 0, removed or 0, changed or 0)):
        return events.get("on_change", False)
    return events.get("on_success_no_change", False)


def _deliver(settings, values):
    for channel, sender in SENDERS.items():
        if not settings[channel].get("enabled"):
            continue
        try:
            sender(settings, values)
        except Exception as exc:  # one failing channel must not stop the others
            print(f"Notification via {channel} failed: {exc}")


def notify_backup_result(
    name, ip="", status="SUCCESS", added=None, removed=None, changed=None,
    timestamp=None, source="scheduled", background=True,
):
    """Send a backup outcome to every enabled channel, if the event is wanted."""
    try:
        settings = get_settings()
    except Exception as exc:
        print(f"Notification settings unavailable: {exc}")
        return False
    status = (status or "").upper()
    if not any(settings[c].get("enabled") for c in SENDERS):
        return False
    if not _should_notify(settings["events"], status, added, removed, changed):
        return False
    values = build_values(name, ip, status, added, removed, changed, timestamp, source)
    if background:
        threading.Thread(
            target=_deliver, args=(settings, values), daemon=True
        ).start()
    else:
        _deliver(settings, values)
    return True
