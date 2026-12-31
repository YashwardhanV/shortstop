"""The payment key stays away from everything that has a model in it."""

import re
import subprocess
import sys
from pathlib import Path

import pytest

SOURCE = Path(__file__).parents[1] / "src"

# Programs that a person starts and that have no model. `record` uses the fake only.
MAY_HOLD_THE_KEY = {
    "shortstop/razorpay.py",
    "shortstop/executor.py",
    "shortstop/app/record.py",
    "shortstop/app/record_disputes.py",
    "oppslab/importer.py",
    "oppslab/submit.py",
}


def test_only_these_programs_use_the_razorpay_code() -> None:
    wanted = re.compile(r"^\s*(from|import) .*\brazorpay\b", re.MULTILINE)
    users = {
        str(path.relative_to(SOURCE))
        for path in SOURCE.rglob("*.py")
        if wanted.search(path.read_text().replace("fake_razorpay", ""))
    }

    assert users <= MAY_HOLD_THE_KEY


@pytest.mark.parametrize(
    "program",
    [
        "shortstop.pipeline",
        "shortstop.score_run",
        "shortstop.attacks.run",
        "shortstop.app.live",
        "oppslab.pipeline",
        "oppslab.score_run",
        "oppslab.attacks",
    ],
)
def test_no_program_with_a_model_or_a_screen_loads_it(program: str) -> None:
    code = (
        f"import sys, {program};"
        "print([m for m in ('shortstop.razorpay', 'shortstop.executor',"
        " 'oppslab.submit') if m in sys.modules])"
    )

    found = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)

    assert found.stdout.strip() == "[]", found.stderr[-500:]


@pytest.mark.parametrize("program", ["shortstop.executor", "oppslab.submit"])
def test_no_program_with_the_key_loads_a_model(program: str) -> None:
    code = (
        f"import sys, {program};"
        "print([m for m in ('anthropic', 'shortstop.claude') if m in sys.modules])"
    )

    found = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)

    assert found.stdout.strip() == "[]", found.stderr[-500:]
