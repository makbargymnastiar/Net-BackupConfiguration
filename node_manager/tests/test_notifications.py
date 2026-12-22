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
        lambda _settings, subject, body: sent.append((subject, body)),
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
        lambda _n: {"added": 1, "removed": 0, "changed": 0},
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
