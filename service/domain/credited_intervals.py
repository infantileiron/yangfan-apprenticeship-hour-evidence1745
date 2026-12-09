"""Join authorized evidence to the case evaluator and its reproducible citation digest."""
from ..codec import payload_hash
from . import mentor_epochs, shift_ledger


def body_fields(body, expected):
    if not isinstance(body, dict) or set(body) != set(expected):
        raise ValueError("Evidence payload has missing or unsupported fields")
    return body


def query_fields(query, expected, required=()):
    if not isinstance(query, dict) or set(query) - set(expected) or set(required) - set(query):
        raise ValueError("Question has missing or unsupported fields")
    return query


def yes(value):
    if type(value) is not bool:
        raise ValueError("Use a boolean flag")
    return value


def interval(start, end, minimum=0, maximum=2**31 - 1):
    return shift_ledger.integer(start, minimum, maximum-1), shift_ledger.integer(end, start+1, maximum)


def overlap(left, right):
    return max(0, min(left[1], right[1]) - max(left[0], right[0]))


def access_context(db, actor, topic, at):
    grant = mentor_epochs.require(db, actor, topic, at)
    visible, blocked = mentor_epochs.partition(grant, shift_ledger.available(db, topic, at))
    return grant, visible, blocked


def run(db, actor, topic, at, query):
    query = normalize(query)
    grant, visible, blocked = access_context(db, actor, topic, at)
    conclusion, matched = evaluate(visible, query)
    if blocked and hidden_can_change(blocked, query):
        conclusion, matched = {"status": "unverified", "reason": "insufficient_verifiable_coverage"}, []
    quoted = shift_ledger.citations(matched)
    evidence_version = payload_hash({"epoch": grant["epoch"], "query": query,
                                     "conclusion": conclusion, "citations": quoted})
    return {"conclusion": conclusion, "citations": quoted, "epoch": grant["epoch"],
            "evidence_digest": evidence_version, "query": query}


def search(db, data):
    answer = run(db, data["actor"], data["topic"], data["at"], data["query"])
    return answer | {"topic": data["topic"]}


def distinct_names(values, maximum=20):
    if not isinstance(values, list) or not 1 <= len(values) <= maximum:
        raise ValueError(f"Expected between one and {maximum} identifiers")
    names = [shift_ledger.identifier(value) for value in values]
    if len(set(names)) != len(names):
        raise ValueError("Duplicate identifier in request")
    return sorted(names)



CHANNELS = {"verified": ("training-office",), "missing": ("mentor-review",),
            "unverified": ("mentor-review",)}


def validate(body):
    body_fields(body, ("kind", "mentor", "skill", "start", "end", "signed"))
    start, end = interval(body["start"], body["end"])
    kind = body["kind"]
    if kind not in {"shift", "correction-gap"} or end - start > 720:
        raise ValueError("Supply a shift or correction gap of at most 12 hours")
    return {"kind": kind, "mentor": shift_ledger.identifier(body["mentor"]),
            "skill": shift_ledger.identifier(body["skill"]), "start": start, "end": end,
            "signed": yes(body["signed"])}


def normalize(query):
    fields = ("skill", "start", "end", "required_minutes", "mentors")
    query_fields(query, fields, fields[:-1])
    start, end = interval(query["start"], query["end"])
    raw_mentors = query.get("mentors", [])
    if not isinstance(raw_mentors, list):
        raise ValueError("Mentor filter must be a list")
    return {"skill": shift_ledger.identifier(query["skill"]), "start": start, "end": end,
            "required_minutes": shift_ledger.integer(query["required_minutes"], 1, end-start),
            "mentors": distinct_names(raw_mentors) if raw_mentors else []}


def relevant(entries, query):
    return [entry for entry in entries if entry["body"]["skill"] == query["skill"]
            and (not query["mentors"] or entry["body"]["mentor"] in query["mentors"])
            and overlap((entry["body"]["start"], entry["body"]["end"]), (query["start"], query["end"]))]


def hidden_can_change(blocked, query):
    return bool(relevant(blocked, query))


def covered_segments(events, start, end):
    changes = {start: [0, 0], end: [0, 0]}
    for event in events:
        info = event["body"]
        if not info["signed"] and info["kind"] == "shift":
            continue
        left, right = max(start, info["start"]), min(end, info["end"])
        which = int(info["kind"] == "correction-gap")
        changes.setdefault(left, [0, 0])[which] += 1
        changes.setdefault(right, [0, 0])[which] -= 1
    counts = [0, 0]
    times = sorted(changes)
    segments = []
    for left, right in zip(times, times[1:]):
        for index, delta in enumerate(changes[left]):
            counts[index] += delta
        if counts[0] > 0 and counts[1] == 0:
            if segments and segments[-1][1] == left:
                segments[-1][1] = right
            else:
                segments.append([left, right])
    return segments


def evaluate(entries, query):
    found = relevant(entries, query)
    segments = covered_segments(found, query["start"], query["end"])
    earned = sum(end-start for start, end in segments)
    state = "verified" if earned >= query["required_minutes"] else "missing"
    withheld = sum(not row["body"]["signed"] and row["body"]["kind"] == "shift" for row in found)
    return {"status": state, "minutes": earned, "shortfall": max(0, query["required_minutes"]-earned),
            "skill": query["skill"], "intervals": segments, "unsigned_sources": withheld}, found


def mentor_breakdown(db, data):
    query = normalize(data["query"])
    grant, visible, blocked = access_context(db, data["actor"], data["topic"], data["at"])
    if hidden_can_change(blocked, query):
        return {"status": "unverified", "epoch": grant["epoch"], "mentors": []}
    eligible = relevant(visible, query)
    results = []
    for mentor in sorted({row["body"]["mentor"] for row in eligible}):
        result, _ = evaluate(eligible, query | {"mentors": [mentor]})
        results.append({"mentor": mentor, "minutes": result["minutes"]})
    return {"status": "covered", "epoch": grant["epoch"], "mentors": results}


EXTRA_ACTIONS = {"review-mentor-minutes": mentor_breakdown}


def missing_spans(db, data):
    state = search(db, data)
    result = state["conclusion"]
    if result["status"] == "unverified":
        return {"status": "unverified", "gaps": []}
    cursor = state["query"]["start"]
    gaps = []
    for left, right in result["intervals"]:
        if cursor < left:
            gaps.append([cursor, left])
        cursor = right
    if cursor < state["query"]["end"]:
        gaps.append([cursor, state["query"]["end"]])
    return {"status": result["status"], "gaps": gaps, "epoch": state["epoch"],
            "uncovered_minutes": sum(end-start for start, end in gaps)}


EXTRA_ACTIONS["find-apprentice-evidence-gaps"] = missing_spans
