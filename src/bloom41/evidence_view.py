"""Readable evidence and receipt-verified coverage of the current native context."""

import base64
from collections import defaultdict
import json
import re

import yaml

from .agents import Actor, Agents
from .evidence import NumberedSource, SearchResult
from .references import project
from .store import digest, encoded
from .tool import resolve_path


def enabled(store):
    row = store.by_key("evidence-presentation")
    return bool(row and row["data"]["format"] == "used-markdown")


def configure(store, format):
    if format is None:
        return
    if format not in ("legacy", "used-markdown"):
        raise ValueError("Choose legacy or used-markdown evidence")
    old = store.by_key("evidence-presentation")
    if old and old["data"]["format"] != format:
        raise ValueError("This workspace retains its recorded evidence presentation")
    if not old:
        if store.events("agent.created"):
            raise ValueError("Select evidence presentation when creating a fresh workspace")
        store.event("evidence.policy", "workspace", {"format": format}, key="evidence-presentation")


def merged(spans):
    result = []
    for start, end in sorted(set(map(tuple, spans))):
        if result and start <= result[-1][1]:
            result[-1] = (result[-1][0], max(end, result[-1][1]))
        else:
            result.append((start, end))
    return result


def uncovered(start, end, known):
    cursor = start
    for a, b in merged(known):
        if b <= cursor:
            continue
        if a >= end:
            break
        if a > cursor:
            yield cursor, min(a, end)
        cursor = max(cursor, b)
    if cursor < end:
        yield cursor, end


class Seen:
    def __init__(self):
        self.ranges = defaultdict(list)
        self.units, self.views, self.images = set(), set(), set()

    def remember(self, manifest):
        for source, spans in manifest.get("ranges", {}).items():
            self.ranges[source] = merged([*self.ranges[source], *spans])
        self.units.update(manifest.get("units", []))
        self.views.update(manifest.get("views", []))


class EvidenceView:
    def __init__(self, store):
        self.store, self.agents = store, Agents(store)
        self.documents, self.readings = {}, {}

    def actor(self, scope):
        branch = self.store.latest("branch.created", scope)
        return Actor(branch["data"]["owner"], scope) if branch else Actor(scope)

    def applies(self, scope):
        return (
            enabled(self.store)
            and scope != "user"
            and self.agents.get(self.actor(scope))["role"] in ("astra", "sol")
        )

    def source_hash(self, ref):
        if not isinstance(ref, str):
            return None
        value = ref.removeprefix("source:")
        if re.fullmatch(r"[a-f0-9]{64}", value):
            return value
        if re.fullmatch(r"[sr][1-9][0-9]*", value):
            for row in self.store.events("source.named"):
                if row["data"]["prefix"] + str(row["seq"]) == value:
                    return row["subject"]
        return None

    def path(self, actor, ref):
        return resolve_path(
            self.agents.path(actor),
            ref,
            read_roots=self.agents.read_roots(actor),
            shared=self.store.root / "workspace/shared",
            memory=self.agents.path(actor.agent) / "memory",
        )

    def reading(self, actor, ref):
        """Only sender/recipient-authorized bytes may be expanded from a handle."""
        try:
            path = self.path(actor, ref)
            raw = path.read_bytes()
        except (ValueError, PermissionError, FileNotFoundError, OSError):
            return None
        checksum = digest(raw)
        if checksum not in self.readings:
            self.readings[checksum] = SearchResult.maybe(raw)
        return self.readings[checksum]

    def document(self, actor, source):
        try:
            # Check the grant even when another actor populated the byte cache.
            path = self.path(actor, "source:" + source)
            raw = path.read_bytes()
            if digest(raw) != source:
                return None
            if source not in self.documents:
                self.documents[source] = NumberedSource.index(raw.decode())
            return self.documents[source]
        except (ValueError, PermissionError, FileNotFoundError, OSError, UnicodeError):
            return None

    def header(self, fields):
        return (
            "---\n"
            + yaml.safe_dump(
                {k: v for k, v in fields.items() if v is not None and v != ""},
                allow_unicode=True,
                sort_keys=False,
                width=10000,
            )
            + "---\n"
        )

    def register(self, text, manifest, seen):
        manifest = {
            "ranges": {s: merged(v) for s, v in manifest.get("ranges", {}).items()},
            "units": sorted(set(manifest.get("units", []))),
            "views": sorted(set(manifest.get("views", []))),
        }
        key = "evidence-view:" + digest(text.encode())
        prior = self.store.by_key(key)
        value = {"text": self.store.put(text.encode(), "text/markdown"), **manifest}
        if prior:
            if prior["data"] != json.loads(encoded(value)):
                raise ValueError("Evidence presentation identity changed")
        else:
            self.store.event("evidence.view", "presentation", value, key=key)
        seen.remember(manifest)
        return text

    def seen(self, items):
        seen = Seen()
        for item in items:
            if item.get("role") == "assistant" or item.get("type") == "reasoning":
                continue
            parts = item.get("content")
            if not isinstance(parts, list):
                continue
            for part in parts:
                if part.get("type") == "input_image":
                    url = part.get("image_url", "")
                    if url.startswith("data:"):
                        seen.images.add(digest(base64.b64decode(url.split(",", 1)[1])))
                text = part.get("text", "")
                row = self.store.by_key("evidence-view:" + digest(text.encode()))
                if row:
                    # Only text actually present in this working view contributes
                    # coverage. An unconsumed delivery or an old compacted view does not.
                    seen.remember(row["data"])
                elif text.startswith("{"):
                    self.legacy_seen(text, seen)
        return seen

    def legacy_seen(self, text, seen):
        """Recognize exact old source slices without trusting a displayed ID alone."""
        try:
            value = json.loads(text)
            if not isinstance(value, dict):
                return
            source = self.source_hash(value.get("source_id"))
            if source and isinstance(value.get("text"), str) and "start_char" in value:
                original = self.store.read({"sha256": source}).decode()
                a, b = value["start_char"], value["end_char"]
                if original[a:b] == value["text"]:
                    seen.remember({"ranges": {source: [(a, b)]}})
            rid = self.source_hash(value.get("result_id"))
            if rid:
                reading = SearchResult.maybe(self.store.read({"sha256": rid}))
                if not reading:
                    return
                for section in ("all", "passages"):
                    expected = project(reading.review_view(section), self.store.present_reference)
                    if value == expected:
                        spans = defaultdict(list)
                        for p in reading.record()["passages"]:
                            if "start_char" in p and "end_char" in p:
                                source = p["source"].removeprefix("source:")
                                original = self.store.read({"sha256": source}).decode()
                                if original[p["start_char"] : p["end_char"]] == p["text"]:
                                    spans[source].append((p["start_char"], p["end_char"]))
                        seen.remember({"ranges": spans, "views": [rid + ":" + section]})
        except (ValueError, TypeError, KeyError, OSError, UnicodeError):
            return

    def full(self, actor, reading, seen, *, section="all", selected=None, explicit=False):
        record, rid = reading.record(), reading.result_id[7:]
        tag = rid + ":" + section
        if not explicit and (rid + ":all" in seen.views or tag in seen.views):
            return None
        source = record["source_id"][7:]
        context = record["context"]
        fields = {
            "reading": self.store.reference(reading.result_id),
            "source": self.store.reference(record["source_id"]),
            "title": context.get("title"),
            "url": context.get("url"),
            "published": context.get("published"),
            "question": record["question"],
            "view": "discovery" if section == "summary" else section,
        }
        parts = [self.header(fields)]
        manifest = {"ranges": defaultdict(list), "units": [], "views": []}

        def prose(label, text, *, coordinates=""):
            if not text:
                return
            # Interpretations are scoped to their question, not just the source.
            unit = digest(encoded([source, record["question"], label, text]))
            if explicit or unit not in seen.units:
                parts.extend([label + coordinates + ":", text, ""])
                manifest["units"].append(unit)

        prose("Finding", record["summary"])
        if context.get("status") not in (None, "ok"):
            prose("Capture status", str(context["status"]))
        for key in ("notice", "error"):
            if context.get(key):
                prose("Capture limitation", str(context[key]))
        if section != "summary":
            passages = record["passages"] if selected is None else selected
            ordered = record["sections"] if section == "all" and selected is None else []
            emitted = set()

            def passage(index):
                if index in emitted:
                    return
                emitted.add(index)
                p = passages[index]
                h = p.get("source", record["source_id"]).removeprefix("source:")
                doc = self.document(actor, h)
                a, b = p.get("start_char", p.get("start")), p.get("end_char")
                if (
                    doc
                    and isinstance(a, int)
                    and isinstance(b, int)
                    and 0 <= a < b <= len(doc.text)
                    and doc.text[a:b] == p["text"]
                ):
                    ranges = [(a, b)] if explicit else list(uncovered(a, b, seen.ranges[h]))
                    if not ranges:
                        window = doc.window(a, b)
                        parts.append(
                            f"Evidence already in context: {self.store.reference('source:' + h)}:{window.first}–{window.last}.\n"
                        )
                    for left, right in ranges:
                        window = doc.window(left, right)
                        fragment = (
                            " (partial line)"
                            if any(k.startswith("partial_") for k in window.metadata())
                            else ""
                        )
                        parts.extend(
                            [
                                f"Evidence [{self.store.reference('source:' + h)}:{window.first}–{window.last}]{fragment}",
                                window.render(numbered=False),
                                "",
                            ]
                        )
                        manifest["ranges"][h].append((left, right))
                        seen.ranges[h] = merged([*seen.ranges[h], (left, right)])
                else:
                    # Retain old/unlocated excerpts, but never claim source-range
                    # coverage that was not verified against original bytes.
                    prose("Saved excerpt (source coordinates unavailable)", p["text"])

            for s in ordered:
                if (
                    s["kind"] == "quote"
                    and isinstance(s.get("passage"), int)
                    and s["passage"] < len(passages)
                ):
                    passage(s["passage"])
                elif s["kind"] == "summary":
                    prose(
                        "Surrounding context",
                        s["summary"],
                        coordinates=f" [{fields['source']}:{s['start_line']}–{s['end_line']}]",
                    )
                elif s["kind"] == "unavailable_summary":
                    prose(
                        "Coverage limitation",
                        f"No saved context summary for lines {s['start_line']}–{s['end_line']}.",
                    )
            for i in range(len(passages)):
                passage(i)
            prose("Visual context", record.get("visual_reason", ""))
            if record["image_ids"]:
                parts.append(
                    "Images: "
                    + ", ".join(self.store.present_reference(i) for i in record["image_ids"])
                    + "\n"
                )
                if context.get("more_below"):
                    prose("Image coverage", "The saved screenshots cover only part of the page.")
        else:
            parts.append(
                f"Saved detail: {len(record['passages'])} passages, {len(record['image_ids'])} images; read_result({fields['reading']}) opens it.\n"
            )
        for limit in record["limitations"]:
            prose("Qualification", limit)
        if selected is None or selected == record["passages"]:
            manifest["views"].append(tag)
        return self.register("\n".join(parts), manifest, seen)

    def file(self, actor, value, seen, *, dedup=False):
        source = self.source_hash(value.get("source_id"))
        if not source or not isinstance(value.get("text"), str):
            return None
        doc = self.document(actor, source)
        a, b = value.get("start_char"), value.get("end_char")
        if (
            not doc
            or not isinstance(a, int)
            or not isinstance(b, int)
            or doc.text[a:b] != value["text"]
        ):
            return None
        name = self.store.reference("source:" + source)
        if a == b:
            return self.header({"source": name}) + "Empty requested range."
        spans = list(uncovered(a, b, seen.ranges[source])) if dedup else [(a, b)]
        if not spans:
            return None
        window = doc.window(a, b)
        text = self.header(
            {"source": name, "lines": f"{window.first}–{window.last}", "total_lines": len(doc.ends)}
        )
        if spans != [(a, b)]:
            text += "Previously shown lines are omitted below.\n"
        for start, end in spans:
            text += doc.window(start, end).render() + "\n"
        if value.get("next_start_char") is not None:
            last = value.get("requested_end_line")
            ending = f", end={last}" if last else ""
            text += f"\nMore requested text remains. Continue with read_file({name}, start={value.get('next_start_line') or window.last + 1}{ending}).\n"
        return self.register(text, {"ranges": {source: spans}}, seen)

    def tool(self, actor, value, sender, seen):
        if not isinstance(value, dict):
            return None
        if sender == "tool:read_file":
            return self.file(actor, value, seen)
        rid = value.get("result_id")
        if rid and sender in ("tool:read_result", "tool:extract"):
            reading = self.reading(actor, rid)
            if not reading:
                return None
            if "items" in value:
                if value.get("section") != "passages":
                    return None  # Explicit coverage/provenance inspection stays exact.
                if any(p not in reading.record()["passages"] for p in value["items"]):
                    return None
                return self.full(
                    actor, reading, seen, section="passages", selected=value["items"], explicit=True
                )
            if SearchResult.from_view(value):
                return self.full(actor, reading, seen, explicit=True)
        if sender != "tool:search" or not any(
            k in value for k in ("selected", "candidates", "available")
        ):
            return None
        parts = [
            self.header(
                {
                    "tool": "search",
                    "status": value.get("status"),
                    "query": value.get("query"),
                    "question": value.get("question"),
                }
            )
        ]
        found = set()
        manifest = {"ranges": defaultdict(list), "units": [], "views": []}
        for candidate in [
            *value.get("selected", []),
            *value.get("candidates", []),
            *value.get("available", []),
        ]:
            rid = candidate.get("result_id")
            key = rid or candidate.get("source_id") or candidate.get("id")
            if key in found:
                continue
            found.add(key)
            reading = self.reading(actor, rid) if rid else None
            if reading:
                view = self.full(actor, reading, seen, section="summary")
                if view:
                    parts.append(view)
                    saved = self.store.by_key("evidence-view:" + digest(view.encode()))["data"]
                    for h, spans in saved["ranges"].items():
                        manifest["ranges"][h].extend(spans)
                    manifest["units"].extend(saved["units"])
                    manifest["views"].extend(saved["views"])
            else:
                label = self.store.present_reference(candidate.get("source_id", key or "source"))
                parts.append(
                    f"Source {label}: {candidate.get('title') or candidate.get('url') or ''}\n{candidate.get('summary') or candidate.get('reader_status') or 'Captured; reading pending.'}"
                )
                if candidate.get("error"):
                    parts.append("Access/reader error: " + str(candidate["error"]))
        for limit in value.get("limitations", []):
            parts.append("Limitation: " + limit)
        if value.get("error"):
            parts.append("Error: " + str(value["error"]))
        if not found:
            parts.append(value.get("summary") or "No completed reading available.")
        return self.register("\n\n".join(parts), manifest, seen)
