from __future__ import annotations

from pathlib import Path

import pytest

from crawlerama.models import Run
from crawlerama.storage import RunNotFoundError, RunStore, new_run_id


def test_save_and_load_round_trip(tmp_path: Path) -> None:
    store = RunStore(tmp_path)
    run = Run(id=new_run_id(), url="https://app.test")

    store.save(run)

    assert store.load(run.id) == run
    assert [loaded.id for loaded in store.load_all()] == [run.id]


def test_delete_removes_the_run(tmp_path: Path) -> None:
    store = RunStore(tmp_path)
    run = Run(id=new_run_id(), url="https://app.test")
    store.save(run)

    store.delete(run.id)

    with pytest.raises(RunNotFoundError):
        store.load(run.id)


@pytest.mark.parametrize("run_id", ["../../etc", "abc", "ABCDEF123456", "a/b", ""])
def test_ids_that_are_not_ours_are_rejected(tmp_path: Path, run_id: str) -> None:
    with pytest.raises(RunNotFoundError):
        RunStore(tmp_path).run_dir(run_id)
