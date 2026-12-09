from unittest import TestCase
from service.domain import portfolio_dialog

from .support import CaseFixture


class DossierQuestion(CaseFixture, TestCase):
    def test_display_proves_stored_turn_visible(self):
        created = self.opening()
        read = self.call("read-dossier-answer", self.thread | {"turn": 1})
        self.assertEqual(read["evidence_digest"], created["evidence_digest"])
        with self.app.storage.connection() as db:
            self.assertEqual(portfolio_dialog.fetch(db, self.thread["thread"])["turn"], 1)

    def test_follow_up_uses_compare_and_set(self):
        self.opening()
        request = self.thread | {"expected_turn": 1, "changes": self.intake["changes"], "at": 31}
        self.assertEqual(self.call("continue-dossier", request)["turn"], 2)
        self.reject(409, "continue-dossier", request)

    def test_unknown_field_is_rejected_without_allocating_turn(self):
        self.opening()
        request = self.thread | {"expected_turn": 1, "changes": {"unknown": False}, "at": 31}
        self.reject(422, "continue-dossier", request)
        self.assertEqual(self.call("read-turn-history", self.thread)["turns"], [{"asked": 30, "turn": 1}])

    def test_actor_mismatch_does_not_expose_saved_question(self):
        self.opening()
        self.reject(404, "read-dossier-answer", self.thread | {"actor": "visitor"})

    def test_refresh_report_reacts_to_correction(self):
        self.opening()
        self.call("publish-evidence", self.intake["amendment"])
        listing = self.call("list-dossier-sessions", self.request | {"at": 40})
        self.assertTrue(listing["sessions"][0]["needs_refresh"])
        self.reject(410, "read-dossier-answer", self.thread | {"at": 40})

    def test_read_requires_current_result_to_be_identical(self):
        self.opening()
        self.call("publish-evidence", self.intake["amendment"])
        self.assertEqual(self.reject(410, "read-dossier-answer", self.thread | {"at": 40}), "citation_stale")

    def test_repeating_exact_opening_returns_same_turn(self):
        self.opening()
        response = self.call(self.question, self.thread)
        self.assertEqual(response["turn"], 1)
        self.reject(409, self.question, self.thread | {"at": 39})
