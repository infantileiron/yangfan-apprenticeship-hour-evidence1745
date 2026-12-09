"""Issue evidence-tied handoff receipts and recheck before consumption."""
from hashlib import sha256
import hmac
import json
import secrets

from ..codec import encode
from ..errors import ServiceError
from . import portfolio_dialog, credited_intervals, shift_ledger


def configure(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS receipt_seed(
            singleton INTEGER PRIMARY KEY CHECK(singleton=1), secret TEXT NOT NULL
        )
    """)
    if not db.execute("SELECT 1 FROM receipt_seed WHERE singleton=1").fetchone():
        db.execute("INSERT INTO receipt_seed VALUES(1,?)", (secrets.token_hex(32),))
    db.execute("""
        CREATE TABLE IF NOT EXISTS review_receipt(
            receipt TEXT PRIMARY KEY, thread TEXT NOT NULL, turn INTEGER NOT NULL,
            actor TEXT NOT NULL, issued INTEGER NOT NULL, channel TEXT NOT NULL,
            proof TEXT NOT NULL, body TEXT NOT NULL, dispatched INTEGER, canceled INTEGER,
            FOREIGN KEY(thread,turn) REFERENCES conversation(thread,turn)
        )
    """)
    db.execute("CREATE INDEX IF NOT EXISTS receipt_owner ON review_receipt(actor,issued,receipt)")


def signature(db, body):
    seed = db.execute("SELECT secret FROM receipt_seed WHERE singleton=1").fetchone()[0]
    return hmac.new(bytes.fromhex(seed), encode(body).encode(), sha256).hexdigest()


def lookup(db, receipt, actor):
    row = db.execute(
        "SELECT * FROM review_receipt WHERE receipt=? AND actor=?",
        (shift_ledger.identifier(receipt), shift_ledger.identifier(actor)),
    ).fetchone()
    if row is None:
        raise ServiceError(404, "receipt_missing", "No such review receipt")
    return dict(row) | {"body": json.loads(row["body"])}


def summary(record):
    state = "pending"
    if record["canceled"] is not None:
        state = "canceled"
    elif record["dispatched"] is not None:
        state = "delivered"
    return {"receipt": record["receipt"], "thread": record["thread"], "turn": record["turn"],
            "issued": record["issued"], "channel": record["channel"],
            "state": state,
            "evidence_digest": record["body"]["evidence_digest"]}


def issue(db, data):
    receipt = shift_ledger.identifier(data["receipt"])
    actor = shift_ledger.identifier(data["actor"])
    turn = shift_ledger.integer(data["turn"], 1)
    conversation = portfolio_dialog.verify(db, data["thread"], turn, actor, data["at"])
    conclusion = conversation["response"]["conclusion"]
    channel = shift_ledger.identifier(data["channel"])
    if channel not in credited_intervals.CHANNELS.get(conclusion["status"], ()):
        raise ServiceError(409, "unsupported_delivery", "This evidence conclusion cannot be sent on that channel")
    body = {"receipt": receipt, "thread": conversation["thread"], "turn": turn,
            "actor": actor, "at": conversation["checked_at"], "channel": channel,
            "evidence_digest": conversation["response"]["evidence_digest"]}
    existing = db.execute("SELECT 1 FROM review_receipt WHERE receipt=?", (receipt,)).fetchone()
    if existing:
        record = lookup(db, receipt, actor)
        if body != record["body"]:
            raise ServiceError(409, "receipt_conflict", "Receipt identifier already binds another handoff")
    else:
        db.execute("INSERT INTO review_receipt VALUES(?,?,?,?,?,?,?,?,NULL,NULL)",
                   (receipt, conversation["thread"], turn, actor, conversation["checked_at"],
                    channel, signature(db, body), encode(body)))
        record = lookup(db, receipt, actor)
    return summary(record) | {"changed": not bool(existing)}


def validate_record(db, receipt, actor, at):
    record = lookup(db, receipt, actor)
    now = shift_ledger.integer(at, record["issued"])
    if record["canceled"] is not None:
        raise ServiceError(410, "receipt_canceled", "The receipt has been canceled")
    body = record["body"]
    stored_proof = signature(db, body)
    if not hmac.compare_digest(record["proof"], stored_proof) or any(
        body[key] != record[key] for key in ("receipt", "thread", "turn", "actor", "channel")
    ) or body["at"] != record["issued"]:
        raise ServiceError(409, "receipt_integrity", "The receipt failed its integrity check")
    checked = portfolio_dialog.verify(db, record["thread"], record["turn"], actor, now)
    if body["evidence_digest"] != checked["response"]["evidence_digest"]:
        raise ServiceError(410, "receipt_stale", "The originally approved evidence has changed")
    return record, checked["response"]


def preview(db, data):
    record, response = validate_record(db, data["receipt"], data["actor"], data["at"])
    return summary(record) | {"answer": response["conclusion"], "citations": response["citations"]}


def deliver(db, data):
    record, _ = validate_record(db, data["receipt"], data["actor"], data["at"])
    changed = record["dispatched"] is None
    if changed:
        db.execute("UPDATE review_receipt SET dispatched=? WHERE receipt=?", (data["at"], record["receipt"]))
    return summary(lookup(db, record["receipt"], record["actor"])) | {"changed": changed}


def pending(db, data):
    actor = shift_ledger.identifier(data["actor"])
    at = shift_ledger.integer(data["at"])
    limit = shift_ledger.integer(data.get("limit", 30), 1, 100)
    records = db.execute(
        """SELECT receipt FROM review_receipt WHERE actor=? AND dispatched IS NULL AND canceled IS NULL AND issued<=?
           ORDER BY issued DESC,receipt LIMIT ?""", (actor, at, limit),
    ).fetchall()
    ready, recheck = [], []
    for record in records:
        try:
            entry, _ = validate_record(db, record["receipt"], actor, at)
            ready.append(summary(entry))
        except ServiceError as error:
            if error.status not in {403, 409, 410}:
                raise
            recheck.append({"receipt": record["receipt"], "reason": error.code})
    return {"ready": ready, "recheck": recheck}


def cancel(db, data):
    record = lookup(db, data["receipt"], data["actor"])
    at = shift_ledger.integer(data["at"], record["issued"])
    if record["dispatched"] is not None:
        raise ServiceError(409, "already_delivered", "Withdraw the downstream disposition separately")
    changed = record["canceled"] is None
    if changed:
        db.execute("UPDATE review_receipt SET canceled=? WHERE receipt=?", (at, record["receipt"]))
    return summary(lookup(db, record["receipt"], record["actor"])) | {"changed": changed}


def status_counts(db, data):
    at = shift_ledger.integer(data["at"])
    actor = shift_ledger.identifier(data["actor"])
    since = shift_ledger.integer(data.get("since", 0), 0, at)
    rows = db.execute(
        """SELECT channel,dispatched,canceled FROM review_receipt
           WHERE actor=? AND issued>=? AND issued<=?""", (actor, since, at),
    )
    counts = {}
    for row in rows:
        tally = counts.setdefault(row["channel"], {"pending": 0, "delivered": 0, "canceled": 0})
        if row["canceled"] is not None and row["canceled"] <= at:
            tally["canceled"] += 1
        elif row["dispatched"] is not None and row["dispatched"] <= at:
            tally["delivered"] += 1
        else:
            tally["pending"] += 1
    return {"actor": actor, "channels": counts}
