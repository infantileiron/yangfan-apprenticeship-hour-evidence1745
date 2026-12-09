from unittest import TestCase
from service.domain import training_review

from .support import CaseFixture


class SignedHandoff(CaseFixture, TestCase):
    def test_pending_receipt_rechecks_citations(self):
        data = self.make_receipt()
        preview = self.call("preview-review-receipt", data)
        self.assertEqual(preview["state"], "pending")
        self.assertEqual(preview["answer"]["status"], self.intake["state"])
        self.assertTrue(preview["citations"])

    def test_deliver_is_idempotent_at_same_state(self):
        data = self.make_receipt()
        self.assertTrue(self.call("deliver-review-receipt", data)["changed"])
        self.assertFalse(self.call("deliver-review-receipt", data)["changed"])

    def test_cancel_closes_only_pending_receipt(self):
        data = self.make_receipt()
        self.assertTrue(self.call("cancel-review-receipt", data)["changed"])
        self.assertEqual(self.reject(410, "preview-review-receipt", data), "receipt_canceled")

    def test_channel_checks_conclusion(self):
        self.opening()
        data = self.thread | {"turn": 1, "receipt": "next-desk", "channel": "wrong-team"}
        self.reject(409, "issue-review-receipt", data)

    def test_modified_proof_is_rejected_without_delivery(self):
        data = self.make_receipt()
        with self.app.storage.connection() as db:
            original = training_review.lookup(db, data["receipt"], data["actor"])
            db.execute("UPDATE review_receipt SET proof=? WHERE receipt=?", ("0"*64, data["receipt"]))
            self.assertEqual(len(original["proof"]), 64)
        self.assertEqual(self.reject(409, "deliver-review-receipt", data), "receipt_integrity")

    def test_amendment_moves_pending_receipt_out_of_ready_view(self):
        data = self.make_receipt()
        self.call("publish-evidence", self.intake["amendment"])
        index = self.call("inspect-pending-reviews", data | {"at": 40})
        self.assertEqual(index["ready"], [])
        self.assertEqual(index["recheck"], [{"receipt": data["receipt"], "reason": "citation_stale"}])
        self.reject(410, "deliver-review-receipt", data | {"at": 40})
