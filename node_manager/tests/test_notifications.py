"""Tests for Slack / Telegram / Email backup notifications."""
from models.node import Node
from services import notification_service


def _enable_slack(client, **events):
    payload = {
        "slack": {"enabled": True, "webhook_url": "https://hooks.slack.com/services/T/B/X"},
    }
    if events:
        payload["events"] = events
    response = client.put("/api/notifications/settings", json=payload)
    assert response.status_code == 200, response.json
    return response


def test_settings_hide_secrets_and_keep_them_when_blank(test_client_with_auth):
    _enable_slack(test_client_with_auth)

    response = test_client_with_auth.get("/api/notifications/settings")
    slack = response.json["settings"]["slack"]
    assert slack["webhook_url"] == ""
    assert slack["has_webhook_url"] is True

    # Saving again with a blank secret keeps the stored webhook.
    test_client_with_auth.put(
        "/api/notifications/settings", json={"slack": {"enabled": True, "webhook_url": ""}}
    )
    assert (
        notification_service.get_settings()["slack"]["webhook_url"]
        == "https://hooks.slack.com/services/T/B/X"
    )


def test_settings_validation_rejects_incomplete_channels(test_client_with_auth):
    response = test_client_with_auth.put(
        "/api/notifications/settings",
        json={"telegram": {"enabled": True, "bot_token": "abc", "chat_id": ""}},
    )
    assert response.status_code == 400
    response = test_client_with_auth.put(
        "/api/notifications/settings",
        json={"slack": {"enabled": True, "webhook_url": "http://insecure"}},
    )
    assert response.status_code == 400


def test_settings_require_admin(client):
    response = client.get("/api/notifications/settings")
    assert response.status_code in (302, 401)


def test_test_endpoint_reports_channel_error(test_client_with_auth, monkeypatch):
    def fail(*_args):
        raise notification_service.NotificationError("Slack returned HTTP 404")

    monkeypatch.setitem(notification_service.SENDERS, "slack", fail)
    response = test_client_with_auth.post("/api/notifications/test/slack")
    assert response.status_code == 400
    assert "404" in response.json["error"]


def test_event_filter_and_message(test_client_with_auth, monkeypatch):
    sent = []
    monkeypatch.setitem(
        notification_service.SENDERS, "slack",
        lambda _settings, values: sent.append((values["title"], notification_service.render_template(notification_service.DEFAULT_TEMPLATE, values))),
    )
    _enable_slack(
        test_client_with_auth, on_failure=True, on_change=True, on_success_no_change=False
    )

    assert not notification_service.notify_backup_result(
        "sw1", "192.0.2.1", "SUCCESS", 0, 0, 0, background=False
    )
    assert notification_service.notify_backup_result(
        "sw1", "192.0.2.1", "SUCCESS", 2, 1, 0, source="manual", background=False
    )
    assert notification_service.notify_backup_result(
        "sw1", "192.0.2.1", "FAILED", background=False
    )

    assert sent[0][0] == "[Config changed] sw1"
    assert "+2 added, -1 removed, ~0 modified" in sent[0][1]
    assert "Manual backup" in sent[0][1]
    assert sent[1][0] == "[Backup FAILED] sw1"


def test_nothing_is_sent_when_no_channel_enabled(monkeypatch):
    def boom(*_args):
        raise AssertionError("must not send")

    monkeypatch.setitem(notification_service.SENDERS, "slack", boom)
    assert not notification_service.notify_backup_result("sw1", status="FAILED", background=False)


def test_scheduled_backup_result_triggers_notification(test_client_with_auth, monkeypatch):
    calls = []
    monkeypatch.setattr(
        notification_service, "notify_backup_result",
        lambda *args, **kwargs: calls.append((args, kwargs)),
    )
    Node(name="edge-router", ip="192.0.2.10", model="ios", username="u", password="p").save()
    monkeypatch.setattr(
        "routes.oxidized_api.get_oxidized_config", lambda _n: "hostname edge-router\n"
    )
    monkeypatch.setattr(
        "routes.oxidized_api._latest_backup_diff_stats",
        lambda _n, **_kw: {"added": 1, "removed": 0, "changed": 0},
    )
    from routes.oxidized_api import _record_scheduled_backup_results

    _record_scheduled_backup_results(
        [{"name": "edge-router", "status": "success",
          "last": {"end": "2026-12-20 01:00:00 UTC", "status": "success"}}]
    )
    # Same run seen again (e.g. dashboard poll + background watcher): no repeat.
    _record_scheduled_backup_results(
        [{"name": "edge-router", "status": "success",
          "last": {"end": "2026-12-20 01:00:00 UTC", "status": "success"}}]
    )

    assert len(calls) == 1
    args, kwargs = calls[0]
    assert args[:3] == ("edge-router", "192.0.2.10", "SUCCESS")
    assert kwargs["added"] == 1
    assert kwargs["source"] == "scheduled"


class _FakeResponse:
    status_code = 200

    def json(self):
        return {"ok": True}


def test_telegram_uses_its_own_template_and_every_chat_id(test_client_with_auth, monkeypatch):
    calls = []
    monkeypatch.setattr(
        notification_service.requests, "post",
        lambda url, json, timeout: calls.append((url, json)) or _FakeResponse(),
    )
    test_client_with_auth.put(
        "/api/notifications/settings",
        json={
            "telegram": {
                "enabled": True,
                "bot_token": "123:abc",
                "chat_id": "-1001, 555",
                "template": "NOC alert {device} -> {result} {unknown}",
            }
        },
    )

    notification_service.notify_backup_result("sw1", "192.0.2.1", "FAILED", background=False)

    assert [c[1]["chat_id"] for c in calls] == ["-1001", "555"]
    assert calls[0][1]["text"] == "NOC alert sw1 -> Backup failed / not connected {unknown}"


def test_email_subject_and_body_templates(test_client_with_auth, monkeypatch):
    sent = {}

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            sent["server"] = (host, port)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def starttls(self, context=None):
            pass

        def login(self, user, password):
            sent["login"] = user

        def send_message(self, message):
            sent["subject"] = message["Subject"]
            sent["to"] = message["To"]
            sent["body"] = message.get_content()

    monkeypatch.setattr(notification_service.smtplib, "SMTP", FakeSMTP)
    response = test_client_with_auth.put(
        "/api/notifications/settings",
        json={
            "email": {
                "enabled": True, "host": "smtp.example.com", "port": 587,
                "security": "starttls", "username": "bot", "password": "pw",
                "from_addr": "bot@example.com", "to_addrs": "a@example.com; b@example.com",
                "subject_template": "Backup {device}: {changes}",
                "template": "Hello team,\n{device} changed ({changes}).",
            }
        },
    )
    assert response.status_code == 200

    notification_service.notify_backup_result(
        "sw1", "192.0.2.1", "SUCCESS", 1, 0, 0, background=False
    )

    assert sent["subject"] == "Backup sw1: +1 added, -0 removed, ~0 modified"
    assert sent["to"] == "a@example.com, b@example.com"
    assert sent["body"].startswith("Hello team,\nsw1 changed")


def test_blank_template_falls_back_to_default(test_client_with_auth):
    test_client_with_auth.put(
        "/api/notifications/settings", json={"slack": {"template": "   "}}
    )
    assert (
        notification_service.get_settings()["slack"]["template"]
        == notification_service.DEFAULT_TEMPLATE
    )


def test_settings_response_lists_placeholders(test_client_with_auth):
    help_data = test_client_with_auth.get("/api/notifications/settings").json["template_help"]
    assert "device" in help_data["fields"]
    assert help_data["sample"]["device"] == "SW-CORE-01"


def test_interval_update_requires_admin_and_saves(test_client_with_auth, monkeypatch):
    saved = {}
    monkeypatch.setattr(
        "routes.oxidized_api.write_oxidized_interval",
        lambda seconds: saved.setdefault("seconds", seconds) or True,
    )
    monkeypatch.setattr("routes.oxidized_api.restart_oxidized_container", lambda: True)

    response = test_client_with_auth.put("/api/oxidized/interval", json={"minutes": 120})

    assert response.status_code == 200
    assert response.json["interval_minutes"] == 120
    assert saved["seconds"] == 7200
