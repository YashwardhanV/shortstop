"""Plays back a recording. It has no database, no model and no way to pay."""

from pathlib import Path

from shortstop.app.views import ApprovalView, CaseView, DisputeView, RunView, Snapshot

DEMO_FILE = Path(__file__).with_name("demo.json")


class DemoStore:
    def __init__(self, path: Path = DEMO_FILE) -> None:
        self.snapshot = Snapshot.model_validate_json(path.read_text())
        self.note: str | None = self.snapshot.note

    def cases(self) -> list[CaseView]:
        return self.snapshot.cases

    def runs(self, case_id: str) -> list[RunView]:
        return [run for run in self.snapshot.runs if run.case_id == case_id]

    def waiting(self) -> list[ApprovalView]:
        return self.snapshot.waiting

    def disputes(self) -> list[DisputeView]:
        return self.snapshot.disputes

    def approve(self, view: ApprovalView) -> str:
        return (
            "You approved it in this recording. Nothing was sent. In the real app the "
            "approval lasts 30 minutes, and a separate program sends it."
        )

    def reject(self, view: ApprovalView, reason: str) -> str:
        return "You rejected it in this recording. Nothing was sent."
