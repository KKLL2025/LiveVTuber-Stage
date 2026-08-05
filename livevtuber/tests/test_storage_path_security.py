"""Filesystem path-boundary regression tests for persistent user memory."""

import pytest

from memory.user_memory import UserEpisode, UserMemoryManager, _safe_storage_id


@pytest.mark.parametrize("value", ["123456", "personal_user", "studio_guard_123"])
def test_storage_ids_accept_runtime_identifiers(value):
    assert _safe_storage_id(value, "test") == value


@pytest.mark.parametrize(
    "value",
    ["", "../outside", "..\\outside", "C:\\outside", "/absolute", "user/name"],
)
def test_storage_ids_reject_path_injection(value):
    with pytest.raises(ValueError):
        _safe_storage_id(value, "test")


def test_user_directory_cannot_escape_data_root(tmp_path):
    manager = UserMemoryManager(data_dir=str(tmp_path / "paid"))

    with pytest.raises(ValueError):
        manager._get_user_dir("../../escaped")

    assert not (tmp_path / "escaped").exists()


def test_episode_filename_is_validated_before_write(tmp_path):
    manager = UserMemoryManager(data_dir=str(tmp_path / "paid"))
    episode = UserEpisode(episode_id="../../escaped")

    with pytest.raises(ValueError):
        manager._save_episode("123456", episode)

    assert not (tmp_path / "escaped.json").exists()
