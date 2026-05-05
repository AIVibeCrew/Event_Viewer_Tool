"""runtime_analyzer.py – parse event-bus debug logs into a runtime report.

Reads the EventBus DEBUG log produced by client/event/event_bus.py, extracts
per-topic publish events, and correlates them against the resolved_topic_index
loaded from the scan store caches.  All results are returned in memory.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[4]
LOG_DIR = REPO_ROOT / "client" / "test" / "logging"

EVENT_LOG_RE = re.compile(
    r"^(?P<time>\d{2}:\d{2}:\d{2}) - client\.event\.event_bus - DEBUG - "
    r"Pub-event (?P<topic>.+?) \| sub:(?P<sub>\d+), notify:(?P<notify>\d+), "
    r"Calling handler: (?P<handlers>.*?) / (?P<status>.*?) / (?P<qt>.*)$"
)

ISSUE_DEFINITIONS: dict[str, dict[str, str]] = {
    "NO_SUBSCRIBERS": {
        "severity": "high",
        "description": "Runtime publish happened with no matching subscribers.",
        "note": "Boot ordering can create false positives.",
    },
    "NO_DELIVERED_HANDLER": {
        "severity": "medium",
        "description": "The event bus recorded no delivered handler.",
        "note": "Usually overlaps with no-subscriber or filtered delivery states.",
    },
    "FILTERED_OUT": {
        "severity": "low",
        "description": "A subscribed handler existed but filtering prevented delivery.",
        "note": "Review handler filters before treating this as a defect.",
    },
}


@dataclass(frozen=True)
class RuntimeEvent:
    time: str
    topic: str
    sub: int
    notify: int
    handlers: str
    status: str
    qt: str
    raw_line: str


def _dedupe_dicts(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    import json
    seen: set[str] = set()
    result: list[dict[str, Any]] = []
    for item in items:
        key = json.dumps(item, ensure_ascii=False, sort_keys=True)
        if key not in seen:
            seen.add(key)
            result.append(item)
    return result


class RuntimeLogAnalyzer:
    """Parses EventBus DEBUG logs and produces a runtime report dict."""

    def __init__(self, log_dir: Path = LOG_DIR) -> None:
        self._log_dir = log_dir

    # ------------------------------------------------------------------
    # Log discovery
    # ------------------------------------------------------------------

    def find_latest_log(self) -> Path:
        logs = sorted(
            self._log_dir.glob("*.log"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if not logs:
            raise FileNotFoundError(f"No .log files in {self._log_dir}")
        return logs[0]

    # ------------------------------------------------------------------
    # Parsing
    # ------------------------------------------------------------------

    def parse_events(self, log_path: Path) -> list[RuntimeEvent]:
        events: list[RuntimeEvent] = []
        for line in log_path.read_text(encoding="utf-8", errors="replace").splitlines():
            m = EVENT_LOG_RE.match(line.strip())
            if not m:
                continue
            events.append(
                RuntimeEvent(
                    time=m.group("time"),
                    topic=m.group("topic"),
                    sub=int(m.group("sub")),
                    notify=int(m.group("notify")),
                    handlers=m.group("handlers").strip(),
                    status=m.group("status").strip(),
                    qt=m.group("qt").strip(),
                    raw_line=line.rstrip(),
                )
            )
        return events

    # ------------------------------------------------------------------
    # Issue classification
    # ------------------------------------------------------------------

    @staticmethod
    def _classify_issue(event: dict[str, Any]) -> list[str]:
        issues: list[str] = []
        status = str(event.get("status", "")).lower()
        handlers = str(event.get("handlers", "")).lower()
        if event.get("sub", 0) == 0 and event.get("notify", 0) == 0:
            issues.append("NO_SUBSCRIBERS")
        if status.startswith("filtered:"):
            issues.append("FILTERED_OUT")
        if handlers == "none" and "no handler" in status:
            issues.append("NO_DELIVERED_HANDLER")
        return issues

    def _issue_entries_for_events(self, events: list[dict[str, Any]]) -> list[dict[str, Any]]:
        counts = Counter()
        for event in events:
            counts.update(self._classify_issue(event))
        return [
            {
                "code": code,
                "severity": ISSUE_DEFINITIONS[code]["severity"],
                "count": count,
                "description": ISSUE_DEFINITIONS[code]["description"],
                "note": ISSUE_DEFINITIONS[code]["note"],
            }
            for code, count in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
        ]

    # ------------------------------------------------------------------
    # Wildcard matching
    # ------------------------------------------------------------------

    @staticmethod
    def _topic_matches_pattern(topic: str, pattern: str) -> bool:
        regex = "^" + re.escape(pattern).replace("\\*", "[^.]+") + "$"
        return re.match(regex, topic) is not None

    # ------------------------------------------------------------------
    # Handler resolution
    # ------------------------------------------------------------------

    @staticmethod
    def _build_handler_resolution(
        events: list[dict[str, Any]],
        exact_subs: list[dict[str, Any]],
        wildcard_subs: list[dict[str, Any]],
    ) -> dict[str, Any]:
        merged = exact_subs + wildcard_subs
        static_handlers = sorted({site["handler"] for site in merged if site.get("handler")})
        filtered_handlers = sorted({site["handler"] for site in merged if site.get("has_filter")})
        runtime_handlers = sorted(
            {ev["handlers"] for ev in events if ev.get("handlers") and ev["handlers"] != "none"}
        )
        return {
            "static_handlers": static_handlers,
            "runtime_handlers_seen": runtime_handlers,
            "filtered_handlers": filtered_handlers,
        }

    # ------------------------------------------------------------------
    # Report
    # ------------------------------------------------------------------

    def build_report(
        self,
        resolved_topic_index: dict[str, dict[str, Any]],
        log_path: Path | None = None,
    ) -> dict[str, Any]:
        """Build and return a runtime report dict.

        Parameters
        ----------
        resolved_topic_index:
            Cached resolved_topic_index loaded from eda_scan_store.sqlite3.
        log_path:
            Path to a specific .log file.  If None the latest log in LOG_DIR
            is used.  If no log exists an empty report is returned.
        """
        if log_path is None:
            try:
                log_path = self.find_latest_log()
            except FileNotFoundError:
                return self._empty_report()

        raw_events = [asdict(e) for e in self.parse_events(log_path)]
        all_subscribers = [
            site
            for bucket in resolved_topic_index.values()
            for site in bucket.get("subscribers", [])
            if site.get("resolved_topic")
        ]
        by_topic: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for event in raw_events:
            by_topic[event["topic"]].append(event)

        issue_counts: Counter = Counter()
        report_topics: list[dict[str, Any]] = []
        topics_with_issues = 0

        for topic, events in sorted(by_topic.items()):
            exact_bucket = resolved_topic_index.get(topic, {})
            exact_subs = _dedupe_dicts(exact_bucket.get("subscribers", []))
            wildcard_subs = _dedupe_dicts(
                [
                    site
                    for site in all_subscribers
                    if site.get("wildcard")
                    and site.get("resolved_topic")
                    and site["resolved_topic"] != topic
                    and self._topic_matches_pattern(topic, site["resolved_topic"])
                ]
            )
            publishers = _dedupe_dicts(exact_bucket.get("publishers", []))
            aliases = sorted({*exact_bucket.get("topic_aliases", []), *(s["topic"] for s in publishers)})
            issue_entries = self._issue_entries_for_events(events)
            if issue_entries:
                topics_with_issues += 1
                issue_counts.update({e["code"]: e["count"] for e in issue_entries})

            report_topics.append(
                {
                    "topic": topic,
                    "static_topic_aliases": aliases,
                    "count": len(events),
                    "first_seen": events[0]["time"],
                    "last_seen": events[-1]["time"],
                    "issues": issue_entries,
                    "publishers": publishers,
                    "subscribers": {
                        "exact_count": len(exact_subs),
                        "wildcard_count": len(wildcard_subs),
                        "filter_count": sum(1 for s in exact_subs + wildcard_subs if s.get("has_filter")),
                        "exact": exact_subs,
                        "wildcard": wildcard_subs,
                    },
                    "handler_resolution": self._build_handler_resolution(events, exact_subs, wildcard_subs),
                    "runtime_samples": events[:5],
                }
            )

        log_stat = log_path.stat()
        return {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "log_file": str(log_path),
            "log_modified_at": datetime.fromtimestamp(log_stat.st_mtime).isoformat(timespec="seconds"),
            "log_size_bytes": log_stat.st_size,
            "event_count": len(raw_events),
            "topic_count": len(report_topics),
            "topics_with_issues": topics_with_issues,
            "issue_counts": dict(sorted(issue_counts.items())),
            "topics": report_topics,
        }

    @staticmethod
    def _empty_report() -> dict[str, Any]:
        return {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "log_file": None,
            "log_modified_at": None,
            "log_size_bytes": 0,
            "event_count": 0,
            "topic_count": 0,
            "topics_with_issues": 0,
            "issue_counts": {},
            "topics": [],
        }


__all__ = ["RuntimeLogAnalyzer", "RuntimeEvent", "ISSUE_DEFINITIONS"]
