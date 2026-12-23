"""AniList: linking series to AniList entries and sending reading progress.

AniList's terms do not allow its API in competing trackers. TempestRead therefore contacts AniList
only after the user connected an account there, as a companion to that account.

Rules for progress:
- Manga: finishing a chapter sets the chapter count; finishing a volume without chapter numbers sets
  the volume count. Light novels: finishing a volume sets the volume count.
- Progress on AniList is never lowered.
- The status becomes Reading, and Completed when the last chapter or volume of a finished work is done.
- If AniList cannot be reached, the progress waits in a queue and is sent later.
"""

from __future__ import annotations

import json
import logging
import math
import threading
from collections.abc import Callable
from datetime import date
from typing import Any

from tempestread.anilist.http import Client, ServiceError
from tempestread.core.errors import AppError, OfflineError, RateLimited
from tempestread.formats.names import group_key
from tempestread.storage.database import Database
from tempestread.system.secrets import Secrets

log = logging.getLogger(__name__)
URL = "https://graphql.anilist.co"
FORMATS = {"lightnovel": ["NOVEL"], "manga": ["MANGA", "ONE_SHOT"], "comic": ["MANGA", "ONE_SHOT"]}
TRACKED = tuple(FORMATS)
RETRY_EVERY = 600
_MEDIA = "id format status chapters volumes siteUrl title { romaji english native } synonyms coverImage { large } startDate { year }"
_ENTRY = "id status progress progressVolumes startedAt { year month day } completedAt { year month day }"


class AniListApi:
    """Requests with or without the access of a user. AniList allows about 30 per minute."""

    def __init__(self) -> None:
        self._client = Client("AniList", 2.1)

    def ask(self, query: str, variables: dict[str, Any], token: str | None = None, patience: float = 8) -> dict[str, Any]:
        headers = {"Accept": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})}
        try:
            reply = self._client.json(URL, body={"query": query, "variables": variables}, headers=headers, patience=patience)
        except ServiceError as problem:
            if problem.status == 401 or "invalid token" in str(problem).lower():
                raise AppError("AniList does not accept the access any more. Please connect the account again.") from None
            raise
        if not isinstance(reply, dict) or reply.get("errors") or not reply.get("data"):
            problems = reply.get("errors") if isinstance(reply, dict) else None
            raise AppError(f"AniList: {problems[0].get('message', 'unknown problem') if problems else 'no answer'}")
        return reply["data"]


def _candidate(media: dict[str, Any]) -> dict[str, Any]:
    title = media.get("title") or {}
    return {"id": media["id"], "title": title.get("english") or title.get("romaji") or title.get("native") or "?",
            "romaji": title.get("romaji"), "native": title.get("native"), "format": media.get("format"),
            "status": media.get("status"), "chapters": media.get("chapters"), "volumes": media.get("volumes"),
            "year": (media.get("startDate") or {}).get("year"), "cover": (media.get("coverImage") or {}).get("large"),
            "url": media.get("siteUrl"), "names": [n for n in [title.get("english"), title.get("romaji"), title.get("native"),
                                                               *(media.get("synonyms") or [])] if n]}


def best_match(series_title: str, found: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The one result whose name is the series' name. None if there is no such result or more than one."""
    key = group_key(series_title)
    exact = [c for c in found if any(group_key(name) == key for name in c["names"])]
    return exact[0] if len(exact) == 1 else None


def _fuzzy_today() -> dict[str, int]:
    today = date.today()
    return {"year": today.year, "month": today.month, "day": today.day}


def plan(entry: dict[str, Any] | None, media: dict[str, Any], chapters: int | None, volumes: int | None,
         ) -> dict[str, Any]:
    """The changes for SaveMediaListEntry; empty if AniList is already as far."""
    entry = entry or {}
    status = entry.get("status")
    changes: dict[str, Any] = {}
    if chapters and chapters > (entry.get("progress") or 0):
        changes["progress"] = chapters
    if volumes and volumes > (entry.get("progressVolumes") or 0):
        changes["progressVolumes"] = volumes
    if not changes:
        return {}
    if status == "COMPLETED":
        return {}  # AniList says it is done; reading again does not count down or change it
    total_chapters, total_volumes = media.get("chapters"), media.get("volumes")
    done = media.get("status") == "FINISHED" and (
        (total_chapters and changes.get("progress", entry.get("progress") or 0) >= total_chapters)
        or (total_volumes and changes.get("progressVolumes", entry.get("progressVolumes") or 0) >= total_volumes))
    if done:
        changes["status"] = "COMPLETED"
        changes["completedAt"] = _fuzzy_today()
        if total_chapters and media.get("format") != "NOVEL":
            changes["progress"] = max(changes.get("progress", 0), total_chapters)
    elif status not in ("CURRENT", "REPEATING"):
        changes["status"] = "CURRENT"
    if not (entry.get("startedAt") or {}).get("year") and status != "REPEATING":
        changes["startedAt"] = _fuzzy_today()
    return changes


_KINDS = {"status": "MediaListStatus", "progress": "Int", "progressVolumes": "Int", "startedAt": "FuzzyDateInput",
          "completedAt": "FuzzyDateInput"}


class AniList:
    def __init__(self, db: Database, secrets: Secrets, api: AniListApi | None = None,
                 changed: Callable[[], None] | None = None, follow_missing: Callable[[str], None] | None = None) -> None:
        """follow_missing: called with a followed title that AniList turned out not to know."""
        self._db = db
        self._follow_missing = follow_missing or (lambda follow_id: None)
        self._secrets = secrets
        self._api = api or AniListApi()
        self._changed = changed or (lambda: None)
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._worker: threading.Thread | None = None
        self._busy = threading.Lock()
        self.last_problem: str | None = None

    # Account

    def user(self) -> str | None:
        return self._secrets.get("anilist.user") if self._secrets.get("anilist.token") else None

    def connect(self, token: str) -> str:
        token = token.strip()
        if "access_token=" in token:
            token = token.split("access_token=", 1)[1].split("&", 1)[0]
        if token.count(".") != 2 or not token.isascii() or any(c.isspace() for c in token):
            raise AppError("This is not an access token of AniList")
        user = self._api.ask("query { Viewer { id name } }", {}, token)["Viewer"]
        self._secrets.set("anilist.token", token)
        self._secrets.set("anilist.user", user["name"])
        self.wake()
        return user["name"]

    def disconnect(self) -> None:
        self._secrets.set("anilist.token", None)
        self._secrets.set("anilist.user", None)

    def _token(self) -> str:
        token = self._secrets.get("anilist.token")
        if not token:
            raise AppError("AniList is not connected")
        return token

    # Linking

    def search(self, kind: str, text: str) -> list[dict[str, Any]]:
        if not text.strip():
            return []
        reply = self._api.ask(f"""query ($q: String, $formats: [MediaFormat]) {{ Page(perPage: 10) {{
            media(search: $q, type: MANGA, format_in: $formats, sort: SEARCH_MATCH) {{ {_MEDIA} }} }} }}""",
                              {"q": text.strip()[:200], "formats": FORMATS.get(kind, FORMATS["manga"])}, self._token())
        return [_candidate(m) for m in reply["Page"]["media"]]

    def match(self, series_id: str) -> str:
        """Find the entry of a series. Links it when the match is clear, otherwise keeps the choices."""
        row = self._db.row("SELECT * FROM series WHERE id = ?", series_id)
        if not row or row["kind"] not in TRACKED or row["anilist_state"] in ("linked", "off"):
            return row["anilist_state"] if row else "none"
        found = self.search(row["kind"], row["title"])
        best = best_match(row["title"], found)
        if best:
            self._link(series_id, best)
            return "linked"
        self._db.update("series", "id", series_id, {"anilist_state": "unsure", "anilist_candidates": json.dumps(found[:8])})
        return "unsure"

    def link(self, series_id: str, media_id: int) -> dict[str, Any]:
        reply = self._api.ask(f"query ($id: Int) {{ Media(id: $id, type: MANGA) {{ {_MEDIA} }} }}", {"id": int(media_id)}, self._token())
        candidate = _candidate(reply["Media"])
        self._link(series_id, candidate)
        return candidate

    def _link(self, series_id: str, candidate: dict[str, Any]) -> None:
        units = {k: candidate[k] for k in ("chapters", "volumes", "status", "format", "url", "cover")}
        self._db.update("series", "id", series_id, {"anilist_id": candidate["id"], "anilist_state": "linked",
                                                     "anilist_title": candidate["title"], "anilist_units": json.dumps(units),
                                                     "anilist_candidates": None})
        self._changed()

    def unlink(self, series_id: str, never: bool = False) -> None:
        """Remove the link. never: do not look for a match again."""
        self._db.update("series", "id", series_id, {"anilist_id": None, "anilist_title": None, "anilist_units": None,
                                                     "anilist_candidates": None, "anilist_state": "off" if never else "none"})
        self._db.run("DELETE FROM anilist_queue WHERE series_id = ?", series_id)

    def match_all(self) -> int:
        """Look for every series that has no link yet. Returns how many were linked."""
        linked = 0
        for row in self._db.rows("SELECT id FROM series WHERE anilist_state = 'none' AND kind IN (?, ?, ?)", *TRACKED):
            if self._stop.is_set():
                break
            try:
                linked += self.match(row["id"]) == "linked"
            except (OfflineError, RateLimited):
                break
            except AppError as problem:
                log.info("No AniList match for %s: %s", row["id"], problem)
        for row in self._db.rows("SELECT id FROM follows WHERE anilist_state = 'none'"):
            if self._stop.is_set():
                break
            try:
                state = self.match_follow(row["id"])
            except (OfflineError, RateLimited):
                break
            except AppError as problem:
                log.info("No AniList match for followed %s: %s", row["id"], problem)
                continue
            linked += state == "linked"
            if state == "missing":
                self._follow_missing(row["id"])
        if linked:
            self._changed()
        return linked

    # Followed online titles

    def match_follow(self, follow_id: str) -> str:
        """Find the AniList entry of a followed title: linked, unsure (choices kept) or missing (AniList has none)."""
        row = self._db.row("SELECT * FROM follows WHERE id = ?", follow_id)
        if not row or row["anilist_state"] in ("linked", "off"):
            return row["anilist_state"] if row else "none"
        found = self.search("lightnovel" if row["kind"] == "novel" else "manga", row["name"])
        best = best_match(row["name"], found)
        if best:
            self._link_follow(follow_id, best)
            return "linked"
        state = "unsure" if found else "missing"
        self._db.update("follows", "id", follow_id, {"anilist_state": state, "anilist_candidates": json.dumps(found[:8]) if found else None})
        return state

    def link_follow(self, follow_id: str, media_id: int) -> dict[str, Any]:
        reply = self._api.ask(f"query ($id: Int) {{ Media(id: $id, type: MANGA) {{ {_MEDIA} }} }}", {"id": int(media_id)}, self._token())
        candidate = _candidate(reply["Media"])
        self._link_follow(follow_id, candidate)
        return candidate

    def _link_follow(self, follow_id: str, candidate: dict[str, Any]) -> None:
        self._db.update("follows", "id", follow_id, {"anilist_id": candidate["id"], "anilist_state": "linked",
                                                      "anilist_title": candidate["title"], "anilist_candidates": None})
        row = self._db.row("SELECT last_number FROM follows WHERE id = ?", follow_id)
        if row and row["last_number"]:
            self.record_follow(follow_id, math.floor(row["last_number"]))  # what was read before the link
        self._changed()

    def unlink_follow(self, follow_id: str, never: bool = False) -> None:
        """never: AniList is not used for this title (it goes to TempestWatch instead)."""
        self._db.update("follows", "id", follow_id, {"anilist_id": None, "anilist_title": None, "anilist_candidates": None,
                                                      "anilist_state": "off" if never else "none"})
        self._db.run("DELETE FROM anilist_follow_queue WHERE follow_id = ?", follow_id)

    def record_follow(self, follow_id: str, chapters: int | None) -> bool:
        """Remember the furthest chapter read of a followed title. False if it is not linked."""
        row = self._db.row("SELECT anilist_state FROM follows WHERE id = ?", follow_id)
        if not row or row["anilist_state"] != "linked" or not chapters:
            return False
        self._db.run("""INSERT INTO anilist_follow_queue (follow_id, chapters, day) VALUES (?, ?, ?)
            ON CONFLICT (follow_id) DO UPDATE SET chapters = max(coalesce(chapters, 0), excluded.chapters), attempts = 0, problem = NULL""",
                     follow_id, int(chapters), date.today().isoformat())
        self.wake()
        return True

    # Progress

    def record(self, item: dict[str, Any], kind: str) -> bool:
        """Remember a finished chapter or volume for AniList. False if there is nothing to send."""
        row = self._db.row("SELECT anilist_state FROM series WHERE id = ?", item["series_id"])
        if not row or row["anilist_state"] != "linked" or kind not in TRACKED:
            return False
        chapters = volumes = None
        if kind in ("manga", "comic") and item.get("chapter") is not None:
            chapters = math.floor(item["chapter"])
        elif item.get("volume") is not None:
            volumes = math.floor(item["volume"])
        if not chapters and not volumes:
            return False
        self._db.run("""INSERT INTO anilist_queue (series_id, chapters, volumes, day) VALUES (?, ?, ?, ?)
            ON CONFLICT (series_id) DO UPDATE SET chapters = max(coalesce(chapters, 0), coalesce(excluded.chapters, 0)),
            volumes = max(coalesce(volumes, 0), coalesce(excluded.volumes, 0)), attempts = 0, problem = NULL""",
                     item["series_id"], chapters, volumes, date.today().isoformat())
        self.wake()
        return True

    def push_series(self, series_id: str) -> dict[str, Any]:
        """Send the furthest finished chapter or volume of a series now."""
        row = self._db.row("SELECT * FROM series WHERE id = ?", series_id)
        if not row or row["anilist_state"] != "linked":
            raise AppError("This series is not linked to AniList")
        done = self._db.rows("SELECT chapter, volume FROM items WHERE series_id = ? AND status = 'finished'", series_id)
        chapters = max((math.floor(i["chapter"]) for i in done if i["chapter"] is not None), default=None) \
            if row["kind"] in ("manga", "comic") else None
        volumes = max((math.floor(i["volume"]) for i in done if i["volume"] is not None and
                       (row["kind"] == "lightnovel" or i["chapter"] is None)), default=None)
        if not chapters and not volumes:
            raise AppError("No finished chapter or volume with a number yet")
        return self._send(row["anilist_id"], chapters, volumes)

    def _send(self, media_id: int, chapters: int | None, volumes: int | None) -> dict[str, Any]:
        token = self._token()
        reply = self._api.ask(f"query ($id: Int) {{ Media(id: $id) {{ {_MEDIA} mediaListEntry {{ {_ENTRY} }} }} }}",
                              {"id": media_id}, token, patience=60)
        media = reply["Media"]
        changes = plan(media.get("mediaListEntry"), media, chapters, volumes)
        if not changes:
            return {"sent": False, "entry": media.get("mediaListEntry")}
        values = {"mediaId": media_id, **changes}
        declared = ", ".join(f"${name}: {_KINDS.get(name, 'Int')}" for name in values)
        passed = ", ".join(f"{name}: ${name}" for name in values)
        saved = self._api.ask(f"mutation ({declared}) {{ SaveMediaListEntry({passed}) {{ {_ENTRY} }} }}", values, token,
                              patience=60)["SaveMediaListEntry"]
        return {"sent": True, "entry": saved}

    def flush(self) -> int:
        """Send what waits in the queue. Returns how many were sent."""
        if not self.user():
            return 0
        sent = 0
        with self._busy:
            for row in self._db.rows("SELECT q.*, s.anilist_id FROM anilist_queue q JOIN series s ON s.id = q.series_id "
                                     "WHERE s.anilist_state = 'linked' AND q.attempts < 20"):
                try:
                    self._send(row["anilist_id"], row["chapters"], row["volumes"])
                except (OfflineError, RateLimited) as problem:
                    self.last_problem = str(problem)
                    break  # try again later
                except AppError as problem:
                    self.last_problem = str(problem)
                    self._db.run("UPDATE anilist_queue SET attempts = attempts + 1, problem = ? WHERE series_id = ?",
                                 str(problem), row["series_id"])
                    continue
                self._db.run("DELETE FROM anilist_queue WHERE series_id = ? AND coalesce(chapters, 0) <= ? AND coalesce(volumes, 0) <= ?",
                             row["series_id"], row["chapters"] or 0, row["volumes"] or 0)
                sent += 1
                self.last_problem = None
            for row in self._db.rows("SELECT q.*, f.anilist_id FROM anilist_follow_queue q JOIN follows f ON f.id = q.follow_id "
                                     "WHERE f.anilist_state = 'linked' AND q.attempts < 20"):
                try:
                    self._send(row["anilist_id"], row["chapters"], None)
                except (OfflineError, RateLimited) as problem:
                    self.last_problem = str(problem)
                    break
                except AppError as problem:
                    self.last_problem = str(problem)
                    self._db.run("UPDATE anilist_follow_queue SET attempts = attempts + 1, problem = ? WHERE follow_id = ?",
                                 str(problem), row["follow_id"])
                    continue
                self._db.run("DELETE FROM anilist_follow_queue WHERE follow_id = ? AND coalesce(chapters, 0) <= ?",
                             row["follow_id"], row["chapters"] or 0)
                sent += 1
                self.last_problem = None
        if sent:
            self._changed()
        return sent

    def waiting(self) -> list[dict[str, Any]]:
        return self._db.rows("SELECT q.series_id, q.chapters, q.volumes, q.day, q.attempts, q.problem, s.title "
                             "FROM anilist_queue q JOIN series s ON s.id = q.series_id "
                             "UNION ALL SELECT NULL, q.chapters, NULL, q.day, q.attempts, q.problem, f.name "
                             "FROM anilist_follow_queue q JOIN follows f ON f.id = q.follow_id ORDER BY day")

    # Background work

    def wake(self) -> None:
        self._wake.set()

    def start(self, match_new: Callable[[], bool]) -> None:
        def run() -> None:
            while not self._stop.is_set():
                try:
                    if self.user():
                        self.flush()
                        if match_new():
                            self.match_all()
                except Exception:
                    log.exception("AniList work failed")
                self._wake.wait(RETRY_EVERY)
                self._wake.clear()
        self._worker = threading.Thread(target=run, daemon=True, name="anilist")
        self._worker.start()

    def close(self) -> None:
        self._stop.set()
        self._wake.set()
