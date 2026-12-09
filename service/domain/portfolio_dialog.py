"""Apply compare-and-set follow-up context and recheck evidence on every read."""
import json

from ..codec import encode
from ..errors import ServiceError
from . import mentor_epochs, credited_intervals, shift_ledger


def configure(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS conversation(
            thread TEXT NOT NULL, turn INTEGER NOT NULL, actor TEXT NOT NULL, topic TEXT NOT NULL,
            asked INTEGER NOT NULL, query TEXT NOT NULL, response TEXT NOT NULL,
            PRIMARY KEY(thread,turn)
        )
    """)
    db.execute("""
        CREATE INDEX IF NOT EXISTS conversation_owner
        ON conversation(actor,topic,asked,thread,turn)
    """)


def fetch(db, thread, turn=None):
    thread = shift_ledger.identifier(thread)
    if turn is None:
        row = db.execute(
            "SELECT * FROM conversation WHERE thread=? ORDER BY turn DESC LIMIT 1", (thread,),
        ).fetchone()
    else:
        row = db.execute(
            "SELECT * FROM conversation WHERE thread=? AND turn=?", (thread, shift_ledger.integer(turn, 1)),
        ).fetchone()
    if row is None:
        raise ServiceError(404, "thread_missing", "No such conversation turn")
    return dict(row) | {"query": json.loads(row["query"]), "response": json.loads(row["response"])}


def own(record, actor):
    if record["actor"] != shift_ledger.identifier(actor):
        raise ServiceError(404, "thread_missing", "No such conversation turn")
    return record


def insert(db, thread, turn, actor, topic, asked, query, response):
    db.execute("INSERT INTO conversation VALUES(?,?,?,?,?,?,?)",
               (thread, turn, actor, topic, asked, encode(query), encode(response)))
    return response | {"thread": thread, "turn": turn, "recorded": asked}


def open_thread(db, data):
    thread = shift_ledger.identifier(data["thread"])
    actor, topic = shift_ledger.identifier(data["actor"]), shift_ledger.identifier(data["topic"])
    asked = shift_ledger.integer(data["at"])
    query = credited_intervals.normalize(data["query"])
    checked = credited_intervals.run(db, actor, topic, asked, query)
    if db.execute("SELECT 1 FROM conversation WHERE thread=?", (thread,)).fetchone():
        current = own(fetch(db, thread, 1), actor)
        if (current["topic"], current["query"], current["asked"]) != (topic, query, asked):
            raise ServiceError(409, "thread_exists", "A conversation opening can only be repeated exactly")
        return read(db, data | {"turn": 1})
    return insert(db, thread, 1, actor, topic, asked, query, checked)


def follow(db, data):
    last = own(fetch(db, data["thread"]), data["actor"])
    asked = shift_ledger.integer(data["at"], last["asked"])
    mentor_epochs.require(db, last["actor"], last["topic"], asked)
    if shift_ledger.integer(data["expected_turn"], 1) != last["turn"]:
        raise ServiceError(409, "thread_changed", "Reload the latest turn before sending a follow-up")
    patch = data["changes"]
    if not isinstance(patch, dict) or not patch:
        raise ValueError("Provide a nonempty question update")
    query = credited_intervals.normalize(last["query"] | patch)
    checked = credited_intervals.run(db, last["actor"], last["topic"], asked, query)
    return insert(db, last["thread"], last["turn"]+1, last["actor"], last["topic"], asked, query, checked)


def verify(db, thread, turn, actor, at):
    record = own(fetch(db, thread, turn), actor)
    now = shift_ledger.integer(at, record["asked"])
    current = credited_intervals.run(db, actor, record["topic"], now, record["query"])
    if current["evidence_digest"] != record["response"]["evidence_digest"]:
        raise ServiceError(410, "citation_stale", "Evidence or access changed; continue the conversation to refresh")
    return record | {"checked_at": now}


def read(db, data):
    record = verify(db, data["thread"], data.get("turn"), data["actor"], data["at"])
    return record["response"] | {"thread": record["thread"], "turn": record["turn"],
                                 "recorded": record["asked"], "checked_at": record["checked_at"]}


def turn_history(db, data):
    actor = shift_ledger.identifier(data["actor"])
    current = own(fetch(db, data["thread"]), actor)
    mentor_epochs.require(db, actor, current["topic"], shift_ledger.integer(data["at"], current["asked"]))
    limit = shift_ledger.integer(data.get("limit", 20), 1, 100)
    rows = db.execute(
        """SELECT turn,asked FROM conversation WHERE thread=? ORDER BY turn DESC LIMIT ?""",
        (current["thread"], limit),
    )
    return {"thread": current["thread"], "turns": [dict(row) for row in rows]}


def compare_turns(db, data):
    left = verify(db, data["thread"], data["left"], data["actor"], data["at"])
    right = verify(db, data["thread"], data["right"], data["actor"], data["at"])
    a, b = left["response"], right["response"]
    from_ids = {(item["source"], item["revision"]) for item in a["citations"]}
    to_ids = {(item["source"], item["revision"]) for item in b["citations"]}
    return {"left": left["turn"], "right": right["turn"],
            "added": [list(ref) for ref in sorted(to_ids-from_ids)],
            "removed": [list(ref) for ref in sorted(from_ids-to_ids)],
            "decision_changed": a["conclusion"] != b["conclusion"]}


def assigned_cases(db, data):
    """List an actor's active handovers without exposing query bodies."""
    actor, topic = shift_ledger.identifier(data["actor"]), shift_ledger.identifier(data["topic"])
    now = shift_ledger.integer(data["at"])
    mentor_epochs.require(db, actor, topic, now)
    limit = shift_ledger.integer(data.get("limit", 20), 1, 100)
    records = db.execute(
        """SELECT c.* FROM conversation c
           JOIN (SELECT thread,max(turn) AS turn FROM conversation
                 WHERE actor=? AND topic=? GROUP BY thread) h
             ON h.thread=c.thread AND h.turn=c.turn
           WHERE c.asked<=? ORDER BY c.asked DESC,c.thread LIMIT ?""",
        (actor, topic, now, limit),
    ).fetchall()
    sessions = []
    for row in records:
        checked = credited_intervals.run(db, actor, topic, now, json.loads(row["query"]))
        previous = json.loads(row["response"])
        sessions.append({"thread": row["thread"], "latest_turn": row["turn"], "asked": row["asked"],
                         "needs_refresh": checked["evidence_digest"] != previous["evidence_digest"]})
    return {"topic": topic, "sessions": sessions}


def citation_index(db, data):
    record = verify(db, data["thread"], data.get("turn"), data["actor"], data["at"])
    seen = record["response"]["citations"]
    prefix = data.get("prefix", "")
    if not isinstance(prefix, str) or len(prefix) > 64:
        raise ValueError("Citation prefix must be text up to 64 characters")
    return {"thread": record["thread"], "turn": record["turn"],
            "citations": [item for item in seen if item["source"].startswith(prefix)]}
