"""Project-scoped runtime event store. Python standard library only."""
import hashlib
import json
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

STATES = ("queued", "running", "waiting", "succeeded", "failed", "unknown")
ACTORS = ("agent", "model", "tool", "human", "workflow", "system")
IDENTIFIER = re.compile(r"^[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,95}$")
TRIAL_RUNS, TRIAL_EVENTS = 5, 60
EVENT_PAGE = 200


class Problem(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def stamp(epoch=None):
    return datetime.fromtimestamp(time.time() if epoch is None else epoch, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def identifier(value):
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise Problem(422, "Invalid identifier")
    return value


def short_text(value, field, limit=160):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or any(ord(c) < 32 for c in value):
        raise Problem(422, "Invalid " + field)
    return value.strip()


def positive(value, field):
    if type(value) is not int or not 1 <= value <= 2**31 - 1:
        raise Problem(422, "Invalid " + field)
    return value


def allow_fields(body, names):
    if type(body) is not dict or set(body) - set(names.split()):
        raise Problem(422, "Unexpected fields")


SCHEMA = """
CREATE TABLE IF NOT EXISTS projects(
 id TEXT PRIMARY KEY, key_hash TEXT UNIQUE NOT NULL,
 expires INTEGER, created INTEGER NOT NULL, source_hash TEXT
);
CREATE INDEX IF NOT EXISTS trial_creation ON projects(source_hash,created);
CREATE TABLE IF NOT EXISTS runs(
 id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
 external_id TEXT NOT NULL, creation_hash TEXT NOT NULL, title TEXT NOT NULL, public_title TEXT,
 public INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'queued',
 updated TEXT NOT NULL, event_count INTEGER NOT NULL DEFAULT 0, UNIQUE(project,external_id)
);
CREATE INDEX IF NOT EXISTS public_runs ON runs(public,updated,id);
CREATE TABLE IF NOT EXISTS events(
 seq INTEGER NOT NULL, run TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
 eid TEXT NOT NULL, step TEXT NOT NULL, attempt INTEGER NOT NULL, source_seq INTEGER NOT NULL,
 payload TEXT NOT NULL, PRIMARY KEY(run,seq), UNIQUE(run,eid), UNIQUE(run,step,attempt,source_seq)
);
CREATE TABLE IF NOT EXISTS steps(
 run TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE, id TEXT NOT NULL, parent TEXT,
 attempt INTEGER NOT NULL, source_seq INTEGER NOT NULL, state TEXT NOT NULL, PRIMARY KEY(run,id)
);
CREATE TABLE IF NOT EXISTS tickets(
 token_hash TEXT PRIMARY KEY, run TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE, expires INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS ticket_runs ON tickets(run,expires);
"""


class Store:
    def __init__(self, folder):
        folder = Path(folder)
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = str(folder / "dispatch.sqlite3")
        db = sqlite3.connect(self.path, timeout=8)
        try:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)
        finally:
            db.close()

    @contextmanager
    def connection(self, write=False):
        db = sqlite3.connect(self.path, timeout=8, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def purge(self):
        with self.connection(True) as db:
            now = int(time.time())
            db.execute("DELETE FROM projects WHERE expires<=?", (now,))
            db.execute("DELETE FROM tickets WHERE expires<=?", (now,))

    def create_project(self, project=None, source=None, token=None):
        if source is None:
            identifier(project)
        elif project is not None or token is not None:
            raise ValueError("Trial IDs are assigned by the server")
        token = token or "adp_" + secrets.token_urlsafe(32)
        now = int(time.time())
        expiry = None
        with self.connection(True) as db:
            if source is not None:
                project = "trial-" + secrets.token_hex(8)
                expiry = now + 86400
                source = digest(source)
                db.execute("DELETE FROM projects WHERE expires<=?", (now,))
                active, recent, per_source = db.execute("""
                    SELECT COUNT(*), COALESCE(SUM(created>?),0), COALESCE(SUM(created>? AND source_hash=?),0)
                    FROM projects WHERE expires IS NOT NULL""", (now-3600, now-3600, source)).fetchone()
                if active >= 200 or recent >= 60 or per_source >= 6:
                    raise Problem(429, "Trial capacity reached. Please try later.")
            try:
                db.execute("INSERT INTO projects VALUES (?,?,?,?,?)", (project, digest(token), expiry, now, source))
            except sqlite3.IntegrityError:
                raise Problem(409, "Project already exists")
        result = {"projectId": project, "token": token}
        if expiry:
            result.update(expiresAt=stamp(expiry), limits={"runs": TRIAL_RUNS, "eventsPerRun": TRIAL_EVENTS})
        return result

    @staticmethod
    def writer(db, token):
        actor = db.execute("SELECT * FROM projects WHERE key_hash=? AND (expires IS NULL OR expires>?)",
                           (digest(token), int(time.time()))).fetchone()
        if not actor:
            raise Problem(401, "Active project token required")
        return actor

    @staticmethod
    def owned(db, actor, rid):
        row = db.execute("SELECT * FROM runs WHERE id=? AND project=?", (rid, actor["id"])).fetchone()
        if not row:
            raise Problem(404, "Run unavailable")
        return row

    @staticmethod
    def summary(row, public=False):
        return {"id": row["id"], "title": row["public_title"] if public else row["title"], "status": row["status"],
                "updatedAt": row["updated"], "eventCount": row["event_count"], "public": bool(row["public"])}

    def create_run(self, token, body):
        allow_fields(body, "externalId title publicTitle")
        external = identifier(body.get("externalId"))
        title = short_text(body.get("title"), "title")
        public_title = short_text(body["publicTitle"], "publicTitle") if "publicTitle" in body else None
        signature = digest(canonical([title, public_title]))
        with self.connection(True) as db:
            actor = self.writer(db, token)
            row = db.execute("SELECT * FROM runs WHERE project=? AND external_id=?", (actor["id"], external)).fetchone()
            if row:
                if row["creation_hash"] != signature:
                    raise Problem(409, "Same externalId has different creation data")
                return self.summary(row)
            count = db.execute("SELECT COUNT(*) FROM runs WHERE project=?", (actor["id"],)).fetchone()[0]
            if count >= (TRIAL_RUNS if actor["expires"] else 100000):
                raise Problem(429, "Project run quota reached")
            rid = "run_" + secrets.token_hex(16)
            db.execute("INSERT INTO runs (id,project,external_id,creation_hash,title,public_title,updated) VALUES (?,?,?,?,?,?,?)",
                       (rid, actor["id"], external, signature, title, public_title, stamp()))
            return self.summary(self.owned(db, actor, rid))

    @staticmethod
    def validate_event(body):
        allow_fields(body, "eventId stepId parentStepId attempt sourceSequence occurredAt state actorKind label publicLabel")
        eid, step = identifier(body.get("eventId")), identifier(body.get("stepId"))
        parent = body.get("parentStepId")
        if parent is not None:
            parent = identifier(parent)
        if parent == step or (step == "run" and parent):
            raise Problem(422, "Invalid parent step")
        attempt = positive(body.get("attempt", 1), "attempt")
        sequence = positive(body.get("sourceSequence"), "sourceSequence")
        state, actor = body.get("state"), body.get("actorKind")
        if state not in STATES or actor not in ACTORS:
            raise Problem(422, "Invalid state or actorKind")
        try:
            ts = short_text(body.get("occurredAt"), "occurredAt", 45)
            date = datetime.fromisoformat(ts.replace("Z", "+00:00"))
            if date.tzinfo is None:
                raise ValueError
            ts = stamp(date.timestamp())
        except (ValueError, OverflowError, OSError):
            raise Problem(422, "occurredAt requires a timezone-aware timestamp")
        return {"eventId": eid, "stepId": step, "parentStepId": parent, "attempt": attempt, "sourceSequence": sequence,
                "occurredAt": ts, "state": state, "actorKind": actor, "label": short_text(body.get("label"), "label"),
                "publicLabel": short_text(body["publicLabel"], "publicLabel") if "publicLabel" in body else None}

    def append(self, rid, token, body):
        event = self.validate_event(body)
        serialized = canonical(event)
        step, parent, attempt, seq = (event[k] for k in ("stepId", "parentStepId", "attempt", "sourceSequence"))
        with self.connection(True) as db:
            actor = self.writer(db, token)
            run = self.owned(db, actor, rid)
            duplicate = db.execute("SELECT seq,payload FROM events WHERE run=? AND eid=?", (rid, event["eventId"])).fetchone()
            if duplicate:
                if duplicate["payload"] != serialized:
                    raise Problem(409, "Event ID already has a different payload")
                return {"cursor": duplicate["seq"], "duplicate": True}
            if run["event_count"] >= (TRIAL_EVENTS if actor["expires"] else 50000):
                raise Problem(429, "Run event quota reached")
            prev = db.execute("SELECT * FROM steps WHERE run=? AND id=?", (rid, step)).fetchone()
            if prev and prev["parent"] != parent:
                raise Problem(409, "Parent relationship changed")
            if not prev and parent:
                cycle = db.execute("""
                    WITH RECURSIVE chain(id) AS (
                        VALUES (?) UNION SELECT s.parent FROM steps s JOIN chain c ON s.id=c.id
                        WHERE s.run=? AND s.parent IS NOT NULL
                    ) SELECT 1 FROM chain WHERE id=? LIMIT 1""", (parent, rid, step)).fetchone()
                if cycle:
                    raise Problem(422, "Cycle in step relationships")
            cursor = run["event_count"] + 1
            try:
                db.execute("INSERT INTO events VALUES (?,?,?,?,?,?,?)",
                           (cursor, rid, event["eventId"], step, attempt, seq, serialized))
            except sqlite3.IntegrityError:
                raise Problem(409, "Source sequence already used")
            newer = not prev or (attempt, seq) > (prev["attempt"], prev["source_seq"])
            if newer:
                db.execute("INSERT OR REPLACE INTO steps VALUES (?,?,?,?,?,?)", (rid, step, parent, attempt, seq, event["state"]))
            status = event["state"] if newer and step == "run" else run["status"]
            db.execute("UPDATE runs SET status=?,event_count=?,updated=? WHERE id=?", (status, cursor, stamp(), rid))
            return {"cursor": cursor, "duplicate": False}

    def visibility(self, rid, token, body):
        allow_fields(body, "public")
        public = body.get("public")
        if type(public) is not bool:
            raise Problem(422, "public must be boolean")
        with self.connection(True) as db:
            actor = self.writer(db, token)
            row = self.owned(db, actor, rid)
            if public and actor["expires"]:
                raise Problem(403, "Trial projects support private runs only")
            if public and not row["public_title"]:
                raise Problem(422, "A publicTitle is required to share a run")
            db.execute("UPDATE runs SET public=? WHERE id=?", (public, rid))
        return {"id": rid, "public": public}

    def ticket(self, rid, token, body):
        allow_fields(body, "")
        now = int(time.time())
        with self.connection(True) as db:
            actor = self.writer(db, token)
            self.owned(db, actor, rid)
            expires = min(now + 600, actor["expires"] or now + 600)
            db.execute("DELETE FROM tickets WHERE expires<=?", (now,))
            if db.execute("SELECT COUNT(*) FROM tickets WHERE run=?", (rid,)).fetchone()[0] >= 120:
                raise Problem(429, "Too many active read tickets")
            ticket = "adv_" + secrets.token_urlsafe(32)
            db.execute("INSERT INTO tickets VALUES (?,?,?)", (digest(ticket), rid, expires))
        return {"token": ticket, "expiresAt": stamp(expires)}

    def list_runs(self, offset=0, limit=20, token=None):
        with self.connection() as db:
            where, values = ("public=1", ()) if token is None else ("project=?", (self.writer(db, token)["id"],))
            count = db.execute("SELECT COUNT(*) FROM runs WHERE "+where, values).fetchone()[0]
            records = db.execute("SELECT * FROM runs WHERE "+where+" ORDER BY updated DESC,id DESC LIMIT ? OFFSET ?",
                                 (*values, limit, offset))
            return {"items": [self.summary(r, token is None) for r in records], "count": count, "offset": offset, "limit": limit}

    def snapshot(self, rid, token, after=0):
        now = int(time.time())
        with self.connection() as db:
            row = db.execute("""SELECT r.*, p.key_hash FROM runs r JOIN projects p ON p.id=r.project
                WHERE r.id=? AND (p.expires IS NULL OR p.expires>?)""", (rid, now)).fetchone()
            if row is None:
                raise Problem(404, "Run unavailable")
            private = bool(token and (secrets.compare_digest(digest(token), row["key_hash"]) or
                db.execute("SELECT 1 FROM tickets WHERE run=? AND token_hash=? AND expires>?",
                           (rid, digest(token), now)).fetchone()))
            if not private and (token or not row["public"]):
                raise Problem(404, "Run unavailable")
            if after > row["event_count"]:
                raise Problem(409, "Cursor is beyond end of run")
            events = []
            for record in db.execute("SELECT seq,payload FROM events WHERE run=? AND seq>? ORDER BY seq LIMIT ?",
                                     (rid, after, EVENT_PAGE)):
                e = json.loads(record["payload"])
                if not private:
                    for key in ("eventId", "stepId", "parentStepId"):
                        if e[key] is not None and not (key != "eventId" and e[key] == "run"):
                            e[key] = digest(rid + "|" + key.replace("parentStepId", "stepId") + "|" + e[key])[:24]
                    e["label"] = e["publicLabel"] or e["actorKind"] + " · " + e["state"]
                del e["publicLabel"]
                events.append(dict(e, cursor=record["seq"]))
            cursor = events[-1]["cursor"] if events else after
            return {"run": self.summary(row, not private), "events": events, "cursor": cursor, "hasMore": cursor < row["event_count"]}
