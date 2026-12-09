from unittest import TestCase
from service.domain import mentor_epochs

from .support import CaseFixture


class EpochPolicy(CaseFixture, TestCase):
    def test_grant_scope_set_has_stable_order(self):
        self.assertEqual(mentor_epochs.parse_scopes(["write", "read", "read"]), ["read", "write"])

    def test_scope_cannot_switch_without_epoch(self):
        self.call("grant-dossier", self.grant)
        self.reject(409, "grant-dossier", self.grant | {"scopes": ["other"]})

    def test_expiry_boundary_fails_closed(self):
        self.call("grant-dossier", self.grant)
        self.reject(403, "explain-access", self.request | {"at": self.grant["expires"]})

    def test_close_epoch_removes_ability_to_query(self):
        self.opening()
        self.call("close-access-epoch", self.request | {"epoch": 2, "at": 31})
        self.reject(403, self.search, self.request | {"at": 31})

    def test_scheduled_grant_does_not_run_early(self):
        self.call("grant-dossier", self.grant | {"at": 25})
        self.reject(403, "explain-access", self.request | {"at": 24})
        self.assertEqual(self.call("explain-access", self.request | {"at": 25})["epoch"], 1)

    def test_transfer_only_confirms_covered_scopes(self):
        self.call("grant-dossier", self.grant)
        self.call("grant-dossier", self.grant | {"actor": "replacement", "scopes": ["different"]})
        plan = self.request | {"replacement": "replacement"}
        self.assertEqual(self.call("check-handoff-access", plan)["missing_scopes"], self.grant["scopes"])
        self.reject(403, "check-handoff-access", plan | {"needed": ["different"]})

    def test_later_scope_epoch_invalidates_existing_dialog(self):
        self.opening()
        self.call("grant-dossier", self.grant | {"epoch": 2, "at": 31})
        self.reject(410, "read-dossier-answer", self.thread | {"at": 31})
