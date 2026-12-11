"""Tests for which checkpoint the app picks up.

The rule that matters: a smoke checkpoint (one epoch on fake images) must never
outrank a real training run, and a best.pt dropped into weights/ must be found
without editing any code.
"""

from pathlib import Path

from app import config, inference


def test_an_explicit_path_that_does_not_exist_is_not_silently_replaced(tmp_path):
    assert inference.find_weights(tmp_path / "missing.pt") is None


def test_the_smoke_checkpoint_is_not_in_the_priority_list():
    assert config.SMOKE_WEIGHTS not in config.WEIGHTS_SEARCH_PATHS
    assert config.WEIGHTS_SEARCH_PATHS[0] == config.DEFAULT_WEIGHTS
    assert config.WEIGHTS_SEARCH_PATHS[1] == config.REPO_ROOT / "weights" / "best.pt"


def test_a_dropped_in_checkpoint_wins_over_the_smoke_run(tmp_path, monkeypatch):
    trained = tmp_path / "weights" / "best.pt"
    smoke = tmp_path / "runs" / "smoke" / "smoke_run" / "weights" / "best.pt"
    for path in (trained, smoke):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"placeholder")

    monkeypatch.setattr(inference, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(inference, "WEIGHTS_SEARCH_PATHS", [tmp_path / "runs" / "train" / "x" / "best.pt", trained])
    monkeypatch.setattr(inference, "SMOKE_WEIGHTS", smoke)

    assert inference.find_weights(None) == trained


def test_the_smoke_checkpoint_is_used_only_as_the_last_resort(tmp_path, monkeypatch):
    smoke = tmp_path / "runs" / "smoke" / "smoke_run" / "weights" / "best.pt"
    smoke.parent.mkdir(parents=True, exist_ok=True)
    smoke.write_bytes(b"placeholder")

    monkeypatch.setattr(inference, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(inference, "WEIGHTS_SEARCH_PATHS", [tmp_path / "nothing" / "best.pt"])
    monkeypatch.setattr(inference, "SMOKE_WEIGHTS", smoke)

    assert inference.find_weights(None) == smoke
