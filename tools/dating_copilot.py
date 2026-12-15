"""Local, opt-in adult dating matching prototype. No Telegram connection."""
from dataclasses import dataclass
from hashlib import sha256
import secrets
import sqlite3
import json


@dataclass(frozen=True)
class Profile:
    name: str
    age: int
    gender: str
    seeking: tuple[str, ...]
    min_age: int = 18
    max_age: int = 49
    languages: tuple[str, ...] = ()
    country: str = ""
    interests: tuple[str, ...] = ()
    noncommercial: bool = True


GENDERS = {"woman", "man", "nonbinary", "other"}


def validated(p):
    if (type(p.age) is not int or not 18 <= p.age <= 120 or
            type(p.min_age) is not int or type(p.max_age) is not int or
            not 18 <= p.min_age <= p.max_age <= 120):
        raise ValueError("Adult ages and valid preferences required")
    if p.gender not in GENDERS or not p.seeking or not set(p.seeking) <= GENDERS:
        raise ValueError("Self-declared gender and preferences required")
    if not isinstance(p.name, str) or not 1 <= len(p.name.strip()) <= 60:
        raise ValueError("Display name required")
    if p.noncommercial is not True:
        raise ValueError("Noncommercial participation required")
    for values in (p.languages, p.interests):
        if len(values) > 20 or any(not isinstance(v, str) or not 1 <= len(v.strip()) <= 40 for v in values):
            raise ValueError("Invalid tags")
    if not isinstance(p.country, str) or len(p.country) > 60:
        raise ValueError("Invalid country")
    return p


def _hash(token):
    return sha256(token.encode()).hexdigest()


def _tags(values):
    return {v.strip().casefold() for v in values}


class DatingStore:
    def __init__(self, path=":memory:"):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS profiles (
                id TEXT PRIMARY KEY, token_hash TEXT UNIQUE NOT NULL,
                data TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS likes (
                src TEXT REFERENCES profiles(id) ON DELETE CASCADE,
                dst TEXT REFERENCES profiles(id) ON DELETE CASCADE,
                PRIMARY KEY(src,dst), CHECK(src<>dst)
            );
            CREATE TABLE IF NOT EXISTS blocks (
                src TEXT REFERENCES profiles(id) ON DELETE CASCADE,
                dst TEXT REFERENCES profiles(id) ON DELETE CASCADE,
                PRIMARY KEY(src,dst), CHECK(src<>dst)
            );
        """)

    def register(self, profile, *, opt_in, adult_confirmed, server_token=None):
        if opt_in is not True or adult_confirmed is not True:
            raise ValueError("Explicit adult confirmation and opt-in required")
        validated(profile)
        public_id = secrets.token_hex(16)
        token = secrets.token_urlsafe(32) if server_token is None else server_token
        with self.db:
            self.db.execute("INSERT INTO profiles VALUES (?, ?, ?)",
                            (public_id, _hash(token), json.dumps(profile.__dict__, ensure_ascii=False)))
        return public_id, token

    def _actor(self, token):
        if not isinstance(token, str):
            raise PermissionError("Invalid credentials")
        row = self.db.execute("SELECT id, data FROM profiles WHERE token_hash=?", (_hash(token),)).fetchone()
        if row is None:
            raise PermissionError("Invalid credentials")
        return row[0], Profile(**json.loads(row[1]))

    def _eligible(self, aid, a, bid, b):
        if aid == bid:
            return False
        blocked = self.db.execute(
            "SELECT 1 FROM blocks WHERE (src=? AND dst=?) OR (src=? AND dst=?)",
            (aid, bid, bid, aid)).fetchone()
        return (not blocked and a.min_age <= b.age <= a.max_age
                and b.min_age <= a.age <= b.max_age
                and b.gender in a.seeking and a.gender in b.seeking)

    def discover(self, token, limit=20, visible_token_hashes=None):
        if type(limit) is not int or not 1 <= limit <= 50:
            raise ValueError("Limit must be 1–50")
        aid, a = self._actor(token)
        matches = []
        for bid, data, token_hash in self.db.execute("SELECT id, data, token_hash FROM profiles"):
            if visible_token_hashes is not None and token_hash not in visible_token_hashes:
                continue
            b = Profile(**json.loads(data))
            if not self._eligible(aid, a, bid, b):
                continue
            interests = sorted(_tags(a.interests) & _tags(b.interests))
            languages = sorted(_tags(a.languages) & _tags(b.languages))
            same_country = bool(a.country.strip() and a.country.strip().casefold() == b.country.strip().casefold())
            # All countries and languages remain eligible; shared tags only affect ordering.
            score = 2 * len(interests) + len(languages) + int(same_country)
            matches.append(dict(id=bid, name=b.name, age=b.age, country=b.country,
                                languages=list(b.languages), shared_interests=interests,
                                score=score))
        return sorted(matches, key=lambda m: (-m["score"], m["id"]))[:limit]

    def like(self, token, target_id):
        aid, a = self._actor(token)
        with self.db:
            target = self.db.execute("SELECT data FROM profiles WHERE id=?", (target_id,)).fetchone()
            if target is None or not self._eligible(aid, a, target_id, Profile(**json.loads(target[0]))):
                raise ValueError("Profile unavailable or preferences incompatible")
            self.db.execute("INSERT OR IGNORE INTO likes VALUES (?,?)", (aid,target_id))
        return self.is_match(token, target_id)

    def is_match(self, token, target_id):
        aid, a = self._actor(token)
        row = self.db.execute("SELECT data FROM profiles WHERE id=?", (target_id,)).fetchone()
        if row is None or not self._eligible(aid, a, target_id, Profile(**json.loads(row[0]))):
            return False
        return self.db.execute(
            "SELECT count(*) FROM likes WHERE (src=? AND dst=?) OR (src=? AND dst=?)",
            (aid,target_id,target_id,aid)).fetchone()[0] == 2

    def block(self, token, target_id):
        aid, _ = self._actor(token)
        if aid == target_id:
            raise ValueError("Cannot block self")
        with self.db:
            if not self.db.execute("SELECT 1 FROM profiles WHERE id=?", (target_id,)).fetchone():
                raise ValueError("Unknown profile")
            self.db.execute("INSERT OR IGNORE INTO blocks VALUES (?,?)", (aid,target_id))
            self.db.execute("DELETE FROM likes WHERE (src=? AND dst=?) OR (src=? AND dst=?)",
                            (aid,target_id,target_id,aid))

    def withdraw(self, token):
        aid, _ = self._actor(token)
        with self.db:
            self.db.execute("DELETE FROM profiles WHERE id=?", (aid,))

    def close(self):
        self.db.close()
