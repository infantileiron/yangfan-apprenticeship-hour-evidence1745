"""Register the searchable dossier, follow-up and handoff workflows."""
from . import mentor_epochs, portfolio_dialog, credited_intervals, shift_ledger, training_review


def configure(db):
    shift_ledger.configure(db)
    mentor_epochs.configure(db)
    portfolio_dialog.configure(db)
    training_review.configure(db)


def publish(db, data):
    return shift_ledger.publish(db, data, credited_intervals.validate)


ACTIONS = {
    "publish-evidence": publish,
    "withdraw-evidence": shift_ledger.withdraw,
    "evidence-history": shift_ledger.history,
    "dossier-inventory": shift_ledger.inventory,
    "grant-dossier": mentor_epochs.grant,
    "close-access-epoch": mentor_epochs.close,
    "explain-access": mentor_epochs.explain,
    "access-history": mentor_epochs.review_history,
    "check-handoff-access": mentor_epochs.transfer_readiness,
    "calculate-apprentice-credit": credited_intervals.search,
    "question-hour-portfolio": portfolio_dialog.open_thread,
    "continue-dossier": portfolio_dialog.follow,
    "read-dossier-answer": portfolio_dialog.read,
    "read-turn-history": portfolio_dialog.turn_history,
    "list-dossier-sessions": portfolio_dialog.assigned_cases,
    "find-citation": portfolio_dialog.citation_index,
    "compare-turn-citations": portfolio_dialog.compare_turns,
    "issue-review-receipt": training_review.issue,
    "preview-review-receipt": training_review.preview,
    "deliver-review-receipt": training_review.deliver,
    "cancel-review-receipt": training_review.cancel,
    "review-status-counts": training_review.status_counts,
    "inspect-pending-reviews": training_review.pending,
}

# Both channels keep receipts according to domain rules and recheck current evidence on reads.
ACTIONS.update(credited_intervals.EXTRA_ACTIONS)
REPLAY_ACTIONS = set()
