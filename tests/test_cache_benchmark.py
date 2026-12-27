import json
from pathlib import Path

import httpx

from bloom41.models import Responses
from test_models_context import reply


async def test_paid_probe_driver_is_bounded_and_preserves_response_inclusive_forks(
    tmp_path, monkeypatch
):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    import benchmark_cache

    requests, providers = [], []

    async def handle(request):
        body = json.loads(request.content)
        requests.append(body)
        assert body["tool_choice"] == "none"
        return httpx.Response(
            200,
            json={
                **reply("READY"),
                "model": body["model"],
                "usage": {"input_tokens": 100, "input_tokens_details": {"cached_tokens": 0}},
                "prompt_cache_key": body.get("prompt_cache_key"),
            },
        )

    class Fake(Responses):
        simulated = True

        def __init__(self, **kwargs):
            super().__init__(transport=httpx.MockTransport(handle), **kwargs)
            providers.append(self)

        def headers(self):
            return {}

    monkeypatch.setattr(benchmark_cache, "Responses", Fake)
    await benchmark_cache.run(tmp_path / "workspace", tmp_path / "out")
    report = json.loads((tmp_path / "out/report.json").read_text())
    assert report["status"] == "completed"
    assert report["purchases"] == report["completed"] == len(requests) == 12
    assert report["failed"] == 0 and report["prefix_checks"]
    assert all(not p._clients for p in providers)
    for case in report["cases"]:
        assert bool(case["routing"]) == (case["arm"] == "affinity")
