"""Organic-link extraction and honest empty/failure results; no live browser/model."""

import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from bloom41.agents import Actor, Agents
from bloom41.loop import Loop
from bloom41.store import Store
from bloom_safari.service import BrowserService
from test_delivery import done
from test_models_context import Scripted
from test_search import Captures


EXTRACT = Path(__file__).resolve().parents[1] / "lib/bloom_safari/web_assets/extract.js"
JS = """
const fs=require('node:fs'),vm=require('node:vm');
const input=JSON.parse(fs.readFileSync(0,'utf8'));
const anchors=(input.links||[]).map(link=>({href:link.url,
 querySelector:()=>({innerText:link.title||'Source'}),
 closest:selector=>selector.includes('[hidden]')?(link.hidden?{}:null):({innerText:link.snippet||'Useful result'}),
 parentElement:{parentElement:{innerText:'Useful result'}}}));
const location=new URL(input.page||'https://www.google.com/search?q=fixture');
const context={URL,location,BLOOM_OPTIONS:{mode:'search'},innerWidth:1024,innerHeight:768,
 outerWidth:1024,outerHeight:768,devicePixelRatio:1,scrollY:0,getComputedStyle:()=>({display:'block'}),
 document:{title:'Search',readyState:'complete',documentElement:{scrollHeight:768},
 body:{innerText:input.notice||'Search Results',scrollHeight:768},
 querySelectorAll:selector=>selector==='a:has(h3)'?anchors:[]}};
process.stdout.write(vm.runInNewContext('(function(){'+fs.readFileSync(process.argv[1],'utf8')+'})()',context));
"""


def extract(**fixture):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is needed to execute the browser extractor's URL logic")
    result = subprocess.run(
        [node, "-e", JS, str(EXTRACT)],
        input=json.dumps(fixture),
        text=True,
        capture_output=True,
        check=True,
    )
    return json.loads(result.stdout)


def test_google_opaque_results_are_kept_and_explicit_redirects_are_unwrapped():
    opaque = "https://www.google.com/goto?url=CAES_fixture-opaque_123"
    result = extract(
        links=[
            {"url": opaque},
            {"url": "https://www.google.com/url?url=CAES_old-opaque"},
            {"url": "https://www.google.com/url?q=https%3A%2F%2Fexample.test%2Freport"},
            {"url": "https://example.test/report"},  # duplicate after unwrapping
            {"url": "https://www.google.com/goto?url=https%3A%2F%2Fexample.test%2Fother"},
        ]
    )
    assert result["search_status"] == "ok"
    assert [r["url"] for r in result["results"]] == [
        opaque,
        "https://www.google.com/url?url=CAES_old-opaque",
        "https://example.test/report",
        "https://example.test/other",
    ]
    assert result["diagnostics"]["redirects"] == 4
    assert result["diagnostics"]["duplicates"] == 1


def test_navigation_unsafe_links_and_hidden_results_do_not_become_candidates():
    result = extract(
        links=[
            {"url": url}
            for url in (
                "https://www.google.com/search?q=another",
                "https://www.google.com/preferences",
                "https://www.google.com/aclk?url=opaque",
                "https://www.google.com/url?q=not-a-destination",
                "https://www.google.com/goto?url=javascript%3Aalert(1)",
                "https://name:password@example.test/private",
                "javascript:alert(1)",
                "http://[invalid",
            )
        ]
        + [{"url": "https://example.test/hidden", "hidden": True}]
    )
    assert not result["results"]
    assert result["search_status"] == "unrecognized"
    assert "not a confirmed empty search" in result["discovery_error"]


@pytest.mark.parametrize(
    "notice,status",
    [
        ("Your search did not match any documents.", "no_results"),
        ("Our systems have detected unusual traffic.", "blocked"),
        ("Search Results: there are headlines here.", "unrecognized"),
    ],
)
def test_zero_extracted_results_are_not_automatically_success(notice, status):
    assert extract(notice=notice)["search_status"] == status


def test_searching_about_verification_is_not_mistaken_for_a_challenge():
    assert (
        extract(
            notice="Search Results for verify you are human",
            links=[{"url": "https://example.test/guide"}],
        )["search_status"]
        == "ok"
    )


@pytest.mark.parametrize(
    "status,expected",
    [
        ("no_results", "no_results"),
        ("unrecognized", "discovery_failed"),
        ("blocked", "discovery_failed"),
    ],
)
async def test_search_tool_preserves_empty_vs_failed_discovery_without_buying_readers(
    tmp_path, status, expected
):
    class Browser(Captures):
        async def discover_page(self, url):
            return {
                "url": url,
                "results": [],
                "search_status": status,
                "page_notice": "Retained page",
                "discovery_error": None
                if status == "no_results"
                else "Fixture extraction/access failure",
            }

    provider = Scripted()
    loop = Loop(tmp_path, provider, trusted_tools=sys.platform != "darwin")
    loop.services["safari"] = BrowserService(loop.store, Browser)
    await loop.jobs.start()
    try:
        job = loop.jobs.submit(Actor("astra"), "search", {"query": "fixture"})
        finished = await done(loop.jobs, job["id"])
        result = loop.store.json(finished["result"])
        assert result["status"] == expected and result["candidate_count"] == 0
        assert result["discovery_complete"] == (status == "no_results")
        assert bool(result["discovery_limitation"]) == (status != "no_results")
        assert not provider.requests
        record = loop.store.events("web.file")[0]["data"]
        pages = loop.store.json(record["source"])["pages"]
        assert pages[0]["status"] == status and pages[0]["notice"] == "Retained page"
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_a_failed_later_search_page_retains_earlier_candidates_and_limitation(tmp_path):
    class Browser(Captures):
        async def discover_page(self, url):
            if "start=0" in url:
                return await super().discover_page(url)
            return {
                "url": url,
                "results": [],
                "search_status": "unrecognized",
                "discovery_error": "Changed search layout",
            }

    store = Store(tmp_path)
    Agents(store).bootstrap()
    try:
        result = await BrowserService(store, Browser)(
            Actor("astra"), {"id": "partial"}, {"query": "fixture", "max_sources": 20}
        )
        assert len(result["sources"]) == 10 and result["candidate_count"] == 10
        assert (
            not result["discovery_complete"]
            and result["discovery_limitation"] == "Changed search layout"
        )
    finally:
        store.close()
