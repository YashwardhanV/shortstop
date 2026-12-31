"""Scores a list of cases one by one, and can go on later where it stopped.

A free key has a daily limit, and a scoring run may need more than one day.
"""

import re
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event, Lock

from pydantic import BaseModel, TypeAdapter

from shortstop.investigator import OutOfQuotaError

PROGRESS = Path("reports/progress")
# So many cases in a row without reaching the model mean that it is down.
GIVE_UP_AFTER = 3


class UnfinishedError(Exception):
    """Some cases are still to do. What was done is saved."""


class Line[R](BaseModel):
    name: str
    row: R


class Progress[R]:
    """Finished rows in a file, one a line, until the whole run is done."""

    def __init__(self, path: Path, row_type: type[R]) -> None:
        self.path = path
        self.line = TypeAdapter(Line[row_type])  # type: ignore[valid-type]
        self.lock = Lock()

    def rows(self) -> dict[str, R]:
        if not self.path.exists():
            return {}
        lines = map(self.line.validate_json, self.path.read_text().splitlines())
        return {line.name: line.row for line in lines}

    def add(self, name: str, row: R) -> None:
        written = self.line.dump_json(Line(name=name, row=row)).decode()
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a") as file:
                file.write(written + "\n")

    def clear(self) -> None:
        self.path.unlink(missing_ok=True)


def progress_file(*parts: str) -> Path:
    """Anything that changes a score belongs in the name, so that runs don't mix."""
    name = re.sub(r"[^\w.]+", "-", "-".join(parts))
    return PROGRESS / f"{name}.jsonl"


def score_all[R](
    names: Sequence[str],
    score: Callable[[str], R],
    reached_the_model: Callable[[R], bool],
    progress: Progress[R] | None,
    workers: int,
) -> list[R]:
    """Score every case that isn't done yet. Returns all rows, in the order of `names`.

    Without `progress` nothing is saved, and cases that never reached the model are
    returned like any other.
    """
    done = progress.rows() if progress else {}
    lost = 0
    lock, stop = Lock(), Event()

    def one(name: str) -> None:
        nonlocal lost
        if stop.is_set():
            return
        try:
            row = score(name)
        except Exception:
            stop.set()  # The next case would start before the pool is shut down.
            raise
        reached = reached_the_model(row)
        with lock:
            lost = 0 if reached else lost + 1
            if progress is None or reached:
                done[name] = row
        if progress is None:
            return
        if reached:
            progress.add(name, row)
        elif lost >= GIVE_UP_AFTER:
            stop.set()
            raise UnfinishedError("The model can't be reached.")

    pool = ThreadPoolExecutor(workers)
    try:
        for _ in pool.map(one, [name for name in names if name not in done]):
            pass
    except (OutOfQuotaError, UnfinishedError) as error:
        raise UnfinishedError(so_far(str(error), len(done), len(names))) from None
    finally:
        # After a bug, don't pay for the cases that haven't started.
        pool.shutdown(cancel_futures=True)
    if len(done) < len(names):
        why = "The model couldn't be reached for the others."
        raise UnfinishedError(so_far(why, len(done), len(names)))
    return [done[name] for name in names]


def so_far(why: str, done: int, total: int) -> str:
    return (
        f"{why} {done} of {total} are done and saved. "
        "Run the same command again later to do the rest."
    )
