import asyncio
import json
from pathlib import Path

import pytest

from bloom_safari.safari import Safari
from bloom_safari.timing import Timings, native_call, phase, recording


@pytest.mark.parametrize("height,start", [(512, 0), (2048, 0), (4096, 1000)])
@pytest.mark.parametrize("sticky_from_start", [True, False])
async def test_adaptive_images_cover_exact_range_without_sticky_header_or_corner_overlap(
    tmp_path, monkeypatch, height, start, sticky_from_start
):
    frames = []
    scrolls = []

    async def command(*args, **kwargs):
        if str(args[0]) == "/usr/sbin/screencapture":
            Path(args[-1]).write_bytes(b"native screenshot fixture")
            return b""
        job = json.loads(Path(args[1]).read_text())
        frames.extend(job["parts"])
        Path(job["output"]).write_bytes(b"composed fixture")
        return json.dumps(
            {"width": job["width"], "height": sum(p["outputHeight"] for p in frames)}
        ).encode()

    monkeypatch.setattr("bloom_safari.safari.command", command)

    class Browser(Safari):
        viewport = 950
        scroll = 0

        async def bridge(self, action, *args):
            assert action == "resize"
            self.viewport = args[1]

        async def navigate(self, url):
            self.last_url = url

        async def image_helper(self):
            return Path("compose")

        async def metrics(self):
            return {
                "url": self.last_url,
                "width": 512,
                "height": self.viewport - 52,
                "outerHeight": self.viewport,
                "dpr": 1,
                "page_height": 10000,
                "scroll_y": self.scroll,
                "occlusion_top": 48 if sticky_from_start or self.scroll else 0,
            }

        async def evaluate(self, mode, **options):
            if mode == "scroll":
                self.scroll = options["start"]
                scrolls.append(self.scroll)
                return {}
            assert mode == "extract"
            return {
                "url": self.last_url,
                "status": "ok",
                "text": "full source text",
                "page_height": 10000,
            }

    browser = Browser(tmp_path, "capture")
    result = await browser.capture(
        "https://example.test/page", tmp_path / "image", height=height, start=start
    )
    assert result["status"] == "ok" and result["text"] == "full source text"
    coverage = result["capture_coverage"]
    assert coverage[0]["start_y"] == start and coverage[-1]["end_y"] == start + height
    assert all(a["end_y"] == b["start_y"] for a, b in zip(coverage, coverage[1:]))
    assert sum(f["height"] for f in frames) == height
    assert all(f["y"] + f["height"] <= browser.viewport - 32 for f in frames)
    assert all(f["y"] >= 52 + (48 if c["start_y"] else 0) for f, c in zip(frames, coverage))
    if height == 2048:
        assert len(frames) == 2
        if sticky_from_start:
            assert len(scrolls) == len(frames)


async def test_timing_scopes_do_not_mix_parallel_pages():
    async def page(label):
        timing = Timings()
        with recording(timing):
            with phase(label):
                await asyncio.sleep(0.001)
                native_call(label, timing.started, ok=True, dispatch=0.001)
        return timing.result()

    first, second = await asyncio.gather(page("first"), page("second"))
    assert set(first["phases"]) == {"first"} and set(second["phases"]) == {"second"}
    assert first["native"][0]["action"] == "first"
    assert second["native"][0]["action"] == "second"
    assert "args" not in first["native"][0]


async def test_short_page_retains_its_native_image_when_it_cannot_scroll(tmp_path, monkeypatch):
    async def command(*args, **kwargs):
        if str(args[0]) == "/usr/sbin/screencapture":
            Path(args[-1]).write_bytes(b"native fixture")
            return b""
        job = json.loads(Path(args[1]).read_text())
        Path(job["output"]).write_bytes(b"composed fixture")
        return json.dumps(
            {"width": job["width"], "height": sum(p["outputHeight"] for p in job["parts"])}
        ).encode()

    monkeypatch.setattr("bloom_safari.safari.command", command)

    class ShortPage(Safari):
        async def bridge(self, action, *args):
            assert action == "resize"

        async def navigate(self, url):
            self.last_url = url

        async def image_helper(self):
            return Path("compose")

        async def metrics(self):
            return {
                "url": self.last_url,
                "width": 512,
                "height": 898,
                "outerHeight": 950,
                "dpr": 1,
                "page_height": 898,
                "scroll_y": 0,
            }

        async def evaluate(self, mode, **options):
            if mode == "scroll":
                return {}  # A page shorter than its viewport cannot scroll.
            return {
                "url": self.last_url,
                "status": "ok",
                "text": "The complete short page.",
                "page_height": 898,
            }

    result = await ShortPage(tmp_path, "short").capture("https://example.test/short", tmp_path)
    assert result["status"] == "ok" and result["images"]
    assert result["images"][0]["height"] == 898
    assert result["capture_coverage"][-1]["end_y"] == 898
    assert result["capture_coverage"][-1]["bottom_corners_included"]
    assert not result["more_below"]
