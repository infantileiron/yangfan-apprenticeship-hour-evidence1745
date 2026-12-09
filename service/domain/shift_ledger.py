"""Effective-date evidence history and indexed topic lookup."""
import json
import re
import unicodedata

from ..codec import encode, payload_hash
from ..errors import ServiceError


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,63}", value):
        raise ValueError("Identifiers use 1–64 letters, digits, dots, underscores or dashes")
    return value


def integer(value, minimum=0, maximum=2**31 - 1):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"Expected integer between {minimum} and {maximum}")
    return value


def label(value, size=180):
    if not isinstance(value, str) or not value.strip() or len(value) > size:
        raise ValueError(f"Expected nonempty evidence text up to {size} characters")
    return unicodedata.normalize("NFKC", value).strip()


def configure(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS evidence_version(
            source TEXT NOT NULL, revision INTEGER NOT NULL, topic TEXT NOT NULL,
            scope TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL,
            received INTEGER NOT NULL, starts INTEGER NOT NULL, expires INTEGER NOT NULL,
            withdrawal INTEGER NOT NULL CHECK(withdrawal IN (0,1)), digest TEXT NOT NULL,
            PRIMARY KEY(source,revision)
        )
    """)
    db.execute("""
        CREATE INDEX IF NOT EXISTS evidence_lookup
        ON evidence_version(topic,received,source,revision)
    """)


def as_dict(row):
    return {"source": row["source"], "revision": row["revision"], "topic": row["topic"],
            "scope": row["scope"], "title": row["title"], "body": json.loads(row["body"]),
            "received": row["received"], "starts": row["starts"], "expires": row["expires"],
            "withdrawal": bool(row["withdrawal"]), "digest": row["digest"]}


def current(db, source):
    row = db.execute(
        """SELECT * FROM evidence_version WHERE source=? ORDER BY revision DESC LIMIT 1""",
        (identifier(source),),
    ).fetchone()
    return as_dict(row) if row else None


def publish(db, data, validate):
    source = identifier(data["source"])
    topic = identifier(data["topic"])
    scope = identifier(data["scope"])
    revision = integer(data["revision"], 1)
    received = integer(data["received"])
    starts = integer(data["starts"])
    expires = integer(data["expires"], starts + 1)
    title = label(data["title"])
    body = validate(data["body"])
    return insert(db, source, revision, topic, scope, title, body, received, starts, expires, False)


def insert(db, source, revision, topic, scope, title, body, received, starts, expires, withdrawal):
    payload = {"topic": topic, "scope": scope, "title": title, "body": body, "received": received,
               "starts": starts, "expires": expires, "withdrawal": withdrawal}
    digest = payload_hash(payload)
    known = db.execute(
        "SELECT digest FROM evidence_version WHERE source=? AND revision=?", (source, revision),
    ).fetchone()
    if known:
        if known["digest"] != digest:
            raise ServiceError(409, "evidence_conflict", "This evidence revision has different content")
        return {"source": source, "revision": revision, "changed": False}
    previous = current(db, source)
    if previous:
        if previous["topic"] != topic:
            raise ServiceError(409, "topic_changed", "Create a new source to move evidence across dossiers")
        if revision != previous["revision"] + 1 or received < previous["received"]:
            raise ServiceError(409, "revision_sequence", "Evidence revision or receipt time is out of order")
    elif revision != 1:
        raise ServiceError(409, "missing_history", "A new source starts at revision one")
    db.execute(
        "INSERT INTO evidence_version VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (source, revision, topic, scope, title, encode(body), received, starts, expires, int(withdrawal), digest),
    )
    return {"source": source, "revision": revision, "changed": True}


def withdraw(db, data):
    previous = current(db, data["source"])
    if not previous:
        raise ServiceError(404, "evidence_missing", "No such source")
    revision = integer(data["revision"], 2)
    received = integer(data["received"])
    if previous["withdrawal"] and previous["revision"] != revision:
        raise ServiceError(409, "already_withdrawn", "The source is already withdrawn")
    return insert(db, previous["source"], revision, previous["topic"], previous["scope"],
                  previous["title"], previous["body"], received, received, received, True)


def available(db, topic, at):
    topic = identifier(topic)
    at = integer(at)
    rows = db.execute(
        """SELECT e.* FROM evidence_version e
           JOIN (SELECT source,max(revision) AS revision FROM evidence_version
                 WHERE topic=? AND received<=? GROUP BY source) h
             ON h.source=e.source AND h.revision=e.revision
           WHERE e.withdrawal=0 AND e.starts<=? AND e.expires>?
           ORDER BY e.source LIMIT 201""",
        (topic, at, at, at),
    ).fetchall()
    if len(rows) > 200:
        raise ServiceError(409, "dossier_too_large", "Narrow the dossier before reviewing more than 200 live sources")
    return [as_dict(row) for row in rows]


def citations(rows):
    refs = []
    for record in sorted(rows, key=lambda item: item["source"]):
        refs.append({field: record[field] for field in ("source", "revision", "title", "digest")})
    return refs


def history(db, data):
    source = identifier(data["source"])
    before = integer(data.get("before", 2**31 - 1), 1)
    limit = integer(data.get("limit", 20), 1, 100)
    rows = db.execute(
        """SELECT revision,topic,scope,title,received,starts,expires,withdrawal,digest
           FROM evidence_version WHERE source=? AND revision<? ORDER BY revision DESC LIMIT ?""",
        (source, before, limit),
    )
    return {"source": source, "versions": [dict(row) for row in rows]}


def inventory(db, data):
    topic = identifier(data["topic"])
    at = integer(data["at"])
    rows = available(db, topic, at)
    scopes = {}
    for row in rows:
        scopes[row["scope"]] = scopes.get(row["scope"], 0) + 1
    highest_revision = max((row["revision"] for row in rows), default=0)
    return {"topic": topic, "active_sources": len(rows), "scope_counts": scopes,
            "highest_revision": highest_revision}
