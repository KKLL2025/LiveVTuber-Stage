"""MiMo TTS request configuration regression tests."""

from action.tts_client import TTSClient


def test_v25_model_and_style_tag_defaults():
    client = TTSClient(api_key="test-key", voice="mimo_default")

    style_desc, prefix = client._build_style_prefix("happy")

    assert client.model == "mimo-v2.5-tts"
    assert client.voice == "mimo_default"
    assert style_desc == "happy bright lively"
    assert prefix == "(happy bright lively)"


def test_model_and_voice_can_be_overridden_without_code_changes(monkeypatch):
    monkeypatch.setenv("MIMO_TTS_MODEL", "future-model")
    monkeypatch.setenv("MIMO_VOICE", "future-voice")

    client = TTSClient(api_key="test-key")

    assert client.model == "future-model"
    assert client.voice == "future-voice"
