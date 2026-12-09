"""Time-bounded access epochs and conservative handling of hidden evidence."""
import json

from ..codec import encode
from ..errors import ServiceError
from .shift_ledger import identifier, integer


def configure(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS access_epoch(
            actor TEXT NOT NULL, topic TEXT NOT NULL, epoch INTEGER NOT NULL,
            made_at INTEGER NOT NULL, expires INTEGER NOT NULL,
            scopes TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('active','closed')),
            PRIMARY KEY(actor,topic,epoch)
        )
    """)
    db.execute("""
        CREATE INDEX IF NOT EXISTS access_epoch_lookup
        ON access_epoch(actor,topic,made_at,epoch)
    """)


def status(row):
    return {"actor": row["actor"], "topic": row["topic"], "epoch": row["epoch"],
            "made_at": row["made_at"], "expires": row["expires"],
            "scopes": json.loads(row["scopes"])["items"], "status": row["status"]}


def get_latest(db, actor, topic, at=None):
    actor, topic = identifier(actor), identifier(topic)
    if at is None:
        row = db.execute(
            "SELECT * FROM access_epoch WHERE actor=? AND topic=? ORDER BY epoch DESC LIMIT 1",
            (actor, topic),
        ).fetchone()
    else:
        row = db.execute(
            """SELECT * FROM access_epoch WHERE actor=? AND topic=? AND made_at<=?
               ORDER BY epoch DESC LIMIT 1""",
            (actor, topic, integer(at)),
        ).fetchone()
    return status(row) if row else None


def parse_scopes(raw):
    if not isinstance(raw, list) or not 1 <= len(raw) <= 12:
        raise ValueError("Grant between one and twelve source scopes")
    scopes = {identifier(scope) for scope in raw}
    return sorted(scopes)


def apply_epoch(db, record):
    actor, topic, requested = record["actor"], record["topic"], record["epoch"]
    existing = db.execute(
        "SELECT * FROM access_epoch WHERE actor=? AND topic=? AND epoch=?", (actor, topic, requested),
    ).fetchone()
    if existing:
        if status(existing) != record:
            raise ServiceError(409, "epoch_conflict", "Access epoch already binds another policy")
        return record | {"changed": False}
    previous = get_latest(db, actor, topic)
    if previous:
        if requested != previous["epoch"] + 1 or record["made_at"] < previous["made_at"]:
            raise ServiceError(409, "epoch_sequence", "Refresh the current access epoch and its timestamp")
    elif requested != 1:
        raise ServiceError(409, "epoch_sequence", "Access history begins at epoch one")
    db.execute(
        "INSERT INTO access_epoch VALUES(?,?,?,?,?,?,?)",
        (actor, topic, requested, record["made_at"], record["expires"],
         encode({"items": record["scopes"]}), record["status"]),
    )
    return record | {"changed": True}


def grant(db, data):
    made_at = integer(data["at"])
    return apply_epoch(db, {"actor": identifier(data["actor"]), "topic": identifier(data["topic"]),
                            "epoch": integer(data["epoch"], 1), "made_at": made_at,
                            "expires": integer(data["expires"], made_at+1),
                            "scopes": parse_scopes(data["scopes"]), "status": "active"})


def close(db, data):
    actor, topic = identifier(data["actor"]), identifier(data["topic"])
    current = get_latest(db, actor, topic)
    if current is None:
        raise ServiceError(404, "access_missing", "No access policy exists for this actor and dossier")
    made_at = integer(data["at"])
    return apply_epoch(db, {"actor": actor, "topic": topic, "epoch": integer(data["epoch"], 2),
                            "made_at": made_at, "expires": made_at,
                            "scopes": [], "status": "closed"})


def require(db, actor, topic, at):
    record = get_latest(db, actor, topic, integer(at))
    if not record or record["status"] != "active" or record["expires"] <= at:
        raise ServiceError(403, "dossier_denied", "There is no active grant for the dossier")
    return record


def partition(grant_record, records):
    allowed = set(grant_record["scopes"])
    visible, blocked = [], []
    for record in records:
        if record["scope"] in allowed:
            visible.append(record)
        else:
            blocked.append(record)
    return visible, blocked


def explain(db, data):
    active = require(db, data["actor"], data["topic"], data["at"])
    return {name: active[name] for name in ("actor", "topic", "epoch", "scopes", "expires")}


def review_history(db, data):
    actor, topic = identifier(data["actor"]), identifier(data["topic"])
    newest_first = db.execute(
        """SELECT * FROM access_epoch WHERE actor=? AND topic=?
           ORDER BY epoch DESC LIMIT ?""",
        (actor, topic, integer(data.get("limit", 20), 1, 100)),
    )
    return {"actor": actor, "topic": topic, "epochs": [status(row) for row in newest_first]}


def transfer_readiness(db, data):
    """Compare scope coverage for a supervisor's planned handoff."""
    actor = identifier(data["actor"])
    replacement = identifier(data["replacement"])
    topic = identifier(data["topic"])
    at = integer(data["at"])
    current = require(db, actor, topic, at)
    target = get_latest(db, replacement, topic, at)
    optional = data.get("needed", current["scopes"])
    needed = set(parse_scopes(optional))
    if not needed.issubset(current["scopes"]):
        raise ServiceError(403, "scope_escalation", "A handoff cannot exceed the sender's grants")
    if target and target["status"] == "active" and target["expires"] > at:
        allowed = needed.intersection(target["scopes"])
        epoch = target["epoch"]
    else:
        allowed = set()
        epoch = None
    missing = sorted(needed - allowed)
    return {"replacement": replacement, "topic": topic, "from_epoch": current["epoch"],
            "to_epoch": epoch, "missing_scopes": missing, "ready": not missing}
