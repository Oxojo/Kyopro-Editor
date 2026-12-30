from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

import pytest

from kyopro_editor.receiver import ProblemReceiver


def wait_until(predicate, qapp, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        qapp.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    qapp.processEvents()
    return predicate()


def post_json(url: str, payload: dict):
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "X-Kyopro-Editor": "1"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=5) as response:
        return response.status, json.loads(response.read().decode("utf-8"))


def test_receiver_pings_and_emits_canonical_url(qapp):
    receiver = ProblemReceiver(0)
    received: list[str] = []
    receiver.problem_received.connect(received.append)
    assert receiver.start() is True
    try:
        port = receiver.port
        assert port > 0
        with urllib.request.urlopen(
            f"http://127.0.0.1:{port}/ping", timeout=5
        ) as response:
            assert response.status == 200
            payload = json.loads(response.read().decode("utf-8"))
            assert payload["ok"] is True

        status, body = post_json(
            f"http://127.0.0.1:{port}/problem",
            {"url": "https://codeforces.com/contest/1234/problem/A"},
        )
        assert status == 200
        assert body["ok"] is True
        assert body["url"] == "https://codeforces.com/problemset/problem/1234/A"
        assert wait_until(lambda: received == [body["url"]], qapp)

        with pytest.raises(urllib.error.HTTPError) as excinfo:
            post_json(
                f"http://127.0.0.1:{port}/problem",
                {"url": "https://example.com/problem/1"},
            )
        assert excinfo.value.code == 422
        assert received == ["https://codeforces.com/problemset/problem/1234/A"]
    finally:
        receiver.stop()
    assert receiver.running is False


def test_receiver_recovers_after_stop(qapp):
    first = ProblemReceiver(0)
    assert first.start() is True
    port = first.port
    first.stop()
    assert first.running is False

    second = ProblemReceiver(port)
    assert second.start() is True
    try:
        assert second.port == port
    finally:
        second.stop()
