"""Short display references; immutable payloads and quoted text stay unchanged."""

from pathlib import Path
import re
from urllib.parse import quote, urlsplit

FULL = re.compile(r"source:([a-f0-9]{64})\Z")
SHORT = re.compile(r"(?:source:)?([sr][1-9][0-9]*)\Z")
CITATION = re.compile(r"\bsource:(?:[a-f0-9]{64}|[sr][1-9][0-9]*)\b")
MENTION = re.compile(
    r"(?<![\w/.:#?=&%+-])(?:source:(?:[a-f0-9]{64}|[sr][1-9][0-9]*)|[sr][1-9][0-9]*)(?![\w/-]|\.[\w])"
)
FIELDS = {
    "source",
    "source_id",
    "result_id",
    "source_path",
    "image_path",
    "reference",
    "reference_files",
    "image_ids",
    "files",
    "links",
    "trace",
    "investigation_trace",
    "activity_trace",
    "previous_deltas",
    "available_readings",
    "result_refs",
}


def is_reference(value):
    return isinstance(value, str) and bool(FULL.fullmatch(value) or SHORT.fullmatch(value))


def project(value, reference, field=None):
    """Project reference metadata only. Never rewrite prose, quotes or file contents."""
    if isinstance(value, list):
        return [project(v, reference, field) for v in value]
    if isinstance(value, dict):
        if {"sha256", "media", "bytes"} <= value.keys() and re.fullmatch(
            r"[a-f0-9]{64}", str(value["sha256"])
        ):
            return {
                **{k: project(v, reference, k) for k, v in value.items() if k != "sha256"},
                "reference": reference("source:" + value["sha256"]),
            }
        source = value.get("source_id")
        result = {}
        for key, item in value.items():
            if key in ("sha256", "source_sha256") and source == "source:" + str(item):
                continue
            if key == "path" and isinstance(item, str) and isinstance(source, str):
                if Path(item).name == source.removeprefix("source:"):
                    result[key] = reference(source)
                    continue
            result[key] = project(item, reference, key)
        return result
    if isinstance(value, str) and field in FIELDS and FULL.fullmatch(value):
        return reference(value)
    return value


def citation_view(store, text, attachments):
    """Readable derived export; the native final body remains authoritative."""
    if not MENTION.search(text):
        return text, {}
    from .evidence import SearchResult

    entries = {}
    for item in attachments:
        full = "source:" + item["source"]["sha256"]
        short = store.reference(item["source"])
        entry = {
            "reference": short,
            "title": item["name"],
            "url": "attachments/" + quote(item["name"]),
        }
        entries[full] = entries["source:" + short] = entries[short] = entry
    for item in attachments:
        if item["media"] != "application/json":
            continue
        reading = SearchResult.maybe(store.read(item["source"]))
        if not reading:
            continue
        value = reading.record()
        context = value["context"]
        url = context.get("url")
        if not isinstance(url, str):
            continue
        try:
            parsed = urlsplit(url)
        except ValueError:
            continue
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.netloc
            or parsed.username is not None
            or any(ord(c) < 32 for c in url)
        ):
            continue
        for ref in (reading.result_id, value["source_id"]):
            if ref in entries:
                entries[ref].update(url=url, title=context.get("title") or url)
    pattern = re.compile(
        r"\[([^\]\n]+)\]\((source:(?:[a-f0-9]{64}|[sr][1-9][0-9]*)|[sr][1-9][0-9]*)\)"
    )

    def link(match):
        entry = entries.get(match[2])
        if not entry:
            return match[0]
        url = entry["url"].replace("(", "%28").replace(")", "%29").replace(" ", "%20")
        return "[" + match[1] + "](" + url + ")"

    return pattern.sub(link, text), {k: v for k, v in entries.items() if k in MENTION.findall(text)}
