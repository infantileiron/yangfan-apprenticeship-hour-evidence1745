import json
from pathlib import Path
from tempfile import TemporaryDirectory

from service.application import Application
from service.domain.workflow import ACTIONS, configure
from service.errors import ServiceError


class CaseFixture:
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.app = Application(Path(temporary.name) / "desk.sqlite3", configure, ACTIONS)
        root = Path(__file__).resolve().parent.parent
        self.intake = json.loads((root / "fixtures/intake.json").read_text())
        self.request = self.intake["request"]
        self.evidence = self.intake["evidence"]
        self.grant = self.intake["grant"]
        self.search = self.intake["search"]
        self.question = self.intake["open"]
        self.thread = self.request | {"thread": "first-review"}
        self.channel = self.intake["primary"]

    def call(self, action, data):
        value, _ = self.app.dispatch(action, data)
        return value

    def reject(self, status, action, data):
        with self.assertRaises(ServiceError) as error:
            self.call(action, data)
        self.assertEqual(error.exception.status, status)
        return error.exception.code

    def publish(self, rows=None):
        rows = self.evidence if rows is None else rows
        for row in rows:
            self.call("publish-evidence", row)

    def opening(self):
        self.call("grant-dossier", self.grant)
        self.publish()
        return self.call(self.question, self.thread)

    def make_receipt(self):
        self.opening()
        record = {**self.thread, "turn": 1, "receipt": "next-desk", "channel": self.channel}
        self.call("issue-review-receipt", record)
        return record
