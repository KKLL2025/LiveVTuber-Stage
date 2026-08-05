"""Audio ownership and queue acknowledgement regression tests."""

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from server import (
    LOCAL_BIND_HOSTS,
    LOCAL_WEB_ORIGINS,
    MAX_WS_MESSAGE_SIZE,
    LiveVTuberServer,
)


class FakeQueue:
    def __init__(self):
        self.is_speaking = True
        self.done_count = 0

    def on_speech_done(self):
        self.is_speaking = False
        self.done_count += 1


class FakeConsciousness:
    def __init__(self):
        self.resume_count = 0

    def resume(self):
        self.resume_count += 1


class FakeTimer:
    def __init__(self):
        self.cancelled = False

    def cancel(self):
        self.cancelled = True


def make_server():
    server = object.__new__(LiveVTuberServer)
    server.clients = set()
    server._client_roles = {}
    server._audio_owner = None
    server._active_audio_item_id = None
    server._speech_safety_timer = None
    server.response_queue = FakeQueue()
    server.consciousness_engine = FakeConsciousness()
    server._send = AsyncMock()
    return server


def test_only_stage_can_become_audio_owner():
    server = make_server()
    studio = object()
    stage = object()
    second_stage = object()
    server.clients.update({studio, stage, second_stage})

    asyncio.run(server._handle_message(
        {"type": "client_hello", "role": "studio"}, studio
    ))
    assert server._audio_owner is None

    asyncio.run(server._handle_message(
        {"type": "client_hello", "role": "stage"}, stage
    ))
    asyncio.run(server._handle_message(
        {"type": "client_hello", "role": "stage"}, second_stage
    ))

    assert server._audio_owner is stage
    assert server._client_roles[studio] == "studio"
    assert server._client_roles[stage] == "stage"


def test_audio_is_sent_only_to_registered_stage_owner():
    server = make_server()
    stage = object()
    studio = object()
    server.clients.update({stage, studio})
    server._client_roles = {stage: "stage", studio: "studio"}
    server._audio_owner = stage
    payload = {"type": "audio_play", "queue_item_id": "item-1"}

    dispatched = asyncio.run(server._send_audio_to_owner(payload))

    assert dispatched is True
    server._send.assert_awaited_once_with(stage, payload)


def test_audio_ended_requires_owner_and_current_queue_item():
    server = make_server()
    stage = object()
    studio = object()
    server.clients.update({stage, studio})
    server._client_roles = {stage: "stage", studio: "studio"}
    server._audio_owner = stage
    server._active_audio_item_id = "item-current"
    timer = FakeTimer()
    server._speech_safety_timer = timer

    asyncio.run(server._handle_message(
        {"type": "audio_ended", "queue_item_id": "item-current"}, studio
    ))
    asyncio.run(server._handle_message(
        {"type": "audio_ended", "queue_item_id": "item-old"}, stage
    ))

    assert server.response_queue.done_count == 0
    assert server._active_audio_item_id == "item-current"

    asyncio.run(server._handle_message(
        {"type": "audio_ended", "queue_item_id": "item-current"}, stage
    ))

    assert timer.cancelled is True
    assert server.response_queue.done_count == 1
    assert server.consciousness_engine.resume_count == 1
    assert server._active_audio_item_id is None


def test_audio_started_uses_reported_duration_for_timeout():
    server = make_server()
    stage = object()
    server.clients.add(stage)
    server._client_roles = {stage: "stage"}
    server._audio_owner = stage
    server._active_audio_item_id = "item-1"
    server._arm_speech_safety_timer = MagicMock()

    asyncio.run(server._handle_message({
        "type": "audio_started",
        "queue_item_id": "item-1",
        "duration": 22.5,
    }, stage))

    server._arm_speech_safety_timer.assert_called_once_with(
        "item-1",
        timeout=27.5,
        phase="audio_ended",
    )


def test_stale_safety_timer_cannot_release_new_audio():
    server = make_server()
    server._active_audio_item_id = "item-new"

    server._force_speech_done("item-old", "audio_ended")
    assert server.response_queue.done_count == 0

    server._force_speech_done("item-new", "audio_ended")
    assert server.response_queue.done_count == 1
    assert server.consciousness_engine.resume_count == 1


def test_websocket_boundary_is_local_and_bounded():
    assert LOCAL_BIND_HOSTS == {"127.0.0.1", "localhost", "::1"}
    assert LOCAL_WEB_ORIGINS == (
        "http://127.0.0.1:3000",
        "http://localhost:3000",
        None,
    )
    assert MAX_WS_MESSAGE_SIZE == 64 * 1024

    with pytest.raises(ValueError, match="Only loopback"):
        LiveVTuberServer(host="0.0.0.0")
