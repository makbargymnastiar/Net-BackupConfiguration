"""
Activity Log service - persists UI backup outcomes to a plain-text file.

The boss requires the Activity Log to survive in a real file on the server
(not just browser localStorage). We keep it dead simple: one line per event,
pipe-delimited, no database schema. Location defaults to the same directory as
nodes.csv / nodes.db so it shares the writable config volume.

Line format (newest appended at the bottom):
    2026-11-04T14:23:05 | core-rtr-01 | 10.10.1.5 | SUCCESS | +12 -23
    2026-11-04T14:30:11 | edge-sw-02  | 10.10.2.7 | FAILED  | -

Only final outcomes (SUCCESS / FAILED) are written; the browser shows a
pending entry first and only POSTs once the backup result is known.
"""

import os
from datetime import datetime, timedelta

# Configurable via env, same style as CONFIG_FILE / DATABASE_PATH.
ACTIVITY_LOG_FILE = os.getenv("ACTIVITY_LOG_FILE", "/oxidized_config/activity_log.txt")

# Simple size guard so the file can't grow without bound. When exceeded we
# trim from the top (oldest lines) down to MAX_LINES.
MAX_LINES = int(os.getenv("ACTIVITY_LOG_MAX_LINES", "5000"))

# Entries older than this many days are dropped from the file (and never
# returned). 0 or a negative value disables age-based cleanup.
RETENTION_DAYS = int(os.getenv("ACTIVITY_LOG_RETENTION_DAYS", "7"))


def set_config(activity_log_file):
    """Set configuration from app.py."""
    global ACTIVITY_LOG_FILE
    ACTIVITY_LOG_FILE = activity_log_file


def _format_diff(status, insert, delete, changed):
    """Render the trailing diff field for a log line."""
    if status != "SUCCESS":
        # Failed backups have no meaningful diff.
        return "-"
    ins = insert or 0
    dele = delete or 0
    modified = changed or 0
    if insert is None and delete is None and changed is None:
        return "-"
    if ins == 0 and dele == 0 and modified == 0:
        return "no change"
    tokens = [f"+{ins}", f"-{dele}"]
    if modified:
        tokens.append(f"~{modified}")
    return " ".join(tokens)


def _parse_diff(diff_field):
    """Parse both legacy +/- and current +/-/~ activity-log diff fields."""
    field = (diff_field or "").strip()
    if field in ("", "-", "no change"):
        if field == "no change":
            return 0, 0, 0
        return None, None, None
    insert = None
    delete = None
    changed = None
    for token in field.split():
        if token.startswith("+"):
            try:
                insert = int(token[1:])
            except ValueError:
                pass
        elif token.startswith("-"):
            try:
                delete = int(token[1:])
            except ValueError:
                pass
        elif token.startswith("~"):
            try:
                changed = int(token[1:])
            except ValueError:
                pass
    return insert, delete, changed


def append_entry(
    name,
    ip="",
    status="SUCCESS",
    insert=None,
    delete=None,
    changed=None,
    timestamp=None,
    message=None,
):
    """Append one activity-log line to the text file. Returns the parsed entry.

    `message` is an optional human-readable label (e.g. "Node updated
    successfully") stored as a trailing 6th field so non-backup events can
    reuse the same log/panel. When absent the line keeps the original 5-field
    backup format.
    """
    status = (status or "").upper()
    if status not in ("SUCCESS", "FAILED"):
        raise ValueError("status must be SUCCESS or FAILED")

    ts = timestamp or datetime.now().isoformat(timespec="seconds")
    # Normalise the timestamp to a single line and strip the pipe separator so
    # a crafted value can't inject fake log rows.
    ts = str(ts).replace("\n", " ").replace("\r", " ")
    safe_name = str(name or "").replace("|", "/").replace("\n", " ").strip()
    safe_ip = str(ip or "").replace("|", "/").replace("\n", " ").strip()
    safe_message = (
        str(message or "").replace("|", "/").replace("\n", " ").replace("\r", " ").strip()
    )

    diff = _format_diff(status, insert, delete, changed)
    if safe_message:
        line = f"{ts} | {safe_name} | {safe_ip} | {status} | {diff} | {safe_message}"
    else:
        line = f"{ts} | {safe_name} | {safe_ip} | {status} | {diff}"

    directory = os.path.dirname(ACTIVITY_LOG_FILE)
    if directory:
        os.makedirs(directory, exist_ok=True)
    with open(ACTIVITY_LOG_FILE, "a", encoding="utf-8") as f:
        f.write(line + "\n")

    _trim_if_needed()

    ins, dele, modified = _parse_diff(diff)
    return {
        "timestamp": ts,
        "name": safe_name,
        "ip": safe_ip,
        "status": status,
        "insert": ins,
        "delete": dele,
        "added": ins,
        "removed": dele,
        "changed": modified,
        "message": safe_message or None,
    }


def _line_time(line):
    """Parse a log line's timestamp as an aware datetime, or None if invalid.

    Lines are written both with an offset (Oxidized times, "+00:00") and
    without one (server local time), so naive values are read as local time.
    """
    raw = line.split("|", 1)[0].strip()
    if not raw:
        return None
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.astimezone()


def _is_expired(line, cutoff):
    parsed = _line_time(line)
    # Keep lines we cannot date rather than silently deleting them.
    return parsed is not None and parsed < cutoff


def _trim_if_needed():
    """Drop rows past the retention window and keep at most MAX_LINES."""
    try:
        with open(ACTIVITY_LOG_FILE, "r", encoding="utf-8") as f:
            lines = f.read().splitlines()
    except FileNotFoundError:
        return
    kept = lines
    if RETENTION_DAYS > 0:
        cutoff = datetime.now().astimezone() - timedelta(days=RETENTION_DAYS)
        kept = [line for line in kept if not _is_expired(line, cutoff)]
    if len(kept) > MAX_LINES:
        kept = kept[-MAX_LINES:]
    if len(kept) != len(lines):
        with open(ACTIVITY_LOG_FILE, "w", encoding="utf-8") as f:
            f.write("\n".join(kept) + ("\n" if kept else ""))


def read_entries(limit=200):
    """Return the most recent entries, newest first, as parsed dicts."""
    # Prune on read too, so old rows disappear even when nothing new is logged.
    _trim_if_needed()
    try:
        with open(ACTIVITY_LOG_FILE, "r", encoding="utf-8") as f:
            lines = f.read().splitlines()
    except FileNotFoundError:
        return []

    try:
        limit = int(limit)
    except (TypeError, ValueError):
        limit = 200
    if limit <= 0:
        limit = 200

    recent = lines[-limit:] if lines else []
    recent.reverse()  # newest first for the panel

    entries = []
    for line in recent:
        parts = [p.strip() for p in line.split("|")]
        if len(parts) < 4:
            continue
        ts = parts[0]
        name = parts[1]
        ip = parts[2] if len(parts) > 2 else ""
        status = (parts[3] if len(parts) > 3 else "").upper()
        diff_field = parts[4] if len(parts) > 4 else ""
        message = parts[5] if len(parts) > 5 else ""
        ins, dele, modified = _parse_diff(diff_field)
        entries.append(
            {
                "timestamp": ts,
                "name": name,
                "ip": ip,
                "status": status,
                "insert": ins,
                "delete": dele,
                "added": ins,
                "removed": dele,
                "changed": modified,
                "message": message or None,
            }
        )
    return entries


def update_entry_diff(name, timestamp, insert=None, delete=None, changed=None):
    """Replace the diff field of an existing SUCCESS backup row.

    Used when a backup's change counts are only known a little after the row
    was written (Oxidized commits the new version to Git after it reports the
    run as finished). Returns True when a row was updated.
    """
    try:
        with open(ACTIVITY_LOG_FILE, "r", encoding="utf-8") as f:
            lines = f.read().splitlines()
    except FileNotFoundError:
        return False
    target_ts = str(timestamp or "").strip()
    target_name = str(name or "").replace("|", "/").strip()
    new_diff = _format_diff("SUCCESS", insert, delete, changed)
    for index in range(len(lines) - 1, -1, -1):
        parts = [p.strip() for p in lines[index].split("|")]
        if len(parts) < 5 or len(parts) > 5:
            # Rows with a 6th field are custom events (no diff to update).
            continue
        if parts[0] == target_ts and parts[1] == target_name and parts[3] == "SUCCESS":
            parts[4] = new_diff
            lines[index] = " | ".join(parts)
            with open(ACTIVITY_LOG_FILE, "w", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
            return True
    return False
