# Safari tabs: implementation and earlier investigation

## Implementation status

The CLI now selects `--browser-mode tabs` by default: six page slots across six
reusable owned windows (`--browser-tabs 6 --browser-windows 6`). Pages navigate and extract
DOM text in background tabs. Selection, resizing, scrolling and screenshots hold
one mutex per window. Text/images/coverage still use the existing source projection.
`--browser-mode windows` retains the previous six independent windows.

The separate **Bloom v4.1 Tabs Helper** uses a versioned bridge and its own Automation
grant. Prepare/check/setup commands select the chosen browser mode. Preparing tabs
does not replace the legacy helper or its assets. Source/bundle fingerprints must
match; build preparation refuses to replace a running helper.

Pool windows contain a unique anchor and fixed page slots. The controller never
inserts, removes or reorders slots while pages are active. Each borrowed page gets
a fresh document lease, checked with the tab layout and expected URL before effects.
Cancellation waits for accepted native effects, resets its slots and discards queued
pages. CLI completion drains the service and closes idle pool windows. The controller
may upgrade to an exclusive browser lease after draining. With that lease, the
bridge quits directly from the last verified idle owned window, or from an already
empty application. Other clients or unrelated windows prevent application shutdown.
Changed ownership is preserved for review.

Cold startup uses LaunchServices with the application launch/noop event, then checks
the existing Automation permission without prompting. A normal open/reopen launch
created extraneous Start Pages in a native probe, and a permission check against a
stopped Safari returned procNotFound (-600). Both lifecycle failures were corrected;
two successive cold start/shutdown cycles finished with no Safari process. The
legacy window helper is retained unchanged and expects Safari to be running.

Safari exposes no stable tab ID. A `window.name` experiment failed: Safari18.5 clears
it on navigation, including cross-origin redirects. The implementation instead
uses controlled fixed slots and post-navigation document leases. External editing
of pool windows is unsupported: detected layout/document changes stop work and
leave cleanup receipts. A user reorder during initial uncommitted loads cannot be
identified as reliably as a browser-native stable tab handle; this is a practical
ownership guard, not a substitute for that API.

The earlier 330-test validation passed, including duplicate-URL leases, cancellation during
accepted open, slot reuse, modified-slot preservation, per-window capture exclusion,
and preservation of unrelated windows/clients. Native Safari18.5 checks passed:

- Six complete source texts and 512×1024 native images, including a cross-origin
  redirect; screenshot labels were visually checked against every source.
- Independent same-URL document leases; explicit rejection of a different tab's
  lease and of a changed selected tab during capture.
- Error-page cleanup, six active/two queued page cancellation in 2.8s with a
  separate window preserved, and cancellation after an actual first screenshot
  strip in 1.0s. Operations drained and the controlled cancellation receipt settled.
- Scripted-model CLI completion: exit0, one expected answer, owned pool closed,
  Safari stopped. No paid model calls.

The six-page local comparison took 20.3s for six tabs/two windows versus17.4s for
six independent windows. It confirms correctness with fewer windows, not a
throughput gain or full-research latency improvement. Validation combined the
capture/duplicate/error cases with resumed cancellation/CLI checks after correcting
the fixture's legacy-helper warm-start precondition; original failed probes remain
in the local diagnostics. No live FRMI rerun is included in this browser validation.

The earlier investigation below explains the alternatives and capture constraints.

## Earlier feasibility investigation

Tabs are feasible. The earlier implementation deliberately gave each captured page
its own window; that was a capture and ownership design, not a Safari requirement.
This investigation inspected the installed Safari 18.5 scripting dictionary, the
current helper/client code, the installed Inspector protocol and primary API docs.
At the time of this investigation no tab implementation was deployed.

## What the available interfaces support

The installed `Safari.sdef` exposes a window's `current tab`, tab URL, source, text,
index and visibility, plus `do JavaScript ... in <tab>` and tab closure. Thus the
bridge can address a particular tab for navigation and DOM extraction. The dictionary
exposes an index but no stable tab ID; its hidden WebContent PID is a process identity,
not a suitable page handle. Background loading, lazy content and rendering behavior
still need a real runtime check.

Our [AppleScript bridge](../lib/bloom_safari/web_assets/safari.applescript) currently
rejects any owned window containing more than one tab and addresses `current tab`.
The [Python capture client](../lib/bloom_safari/safari.py) scrolls that page and calls
`screencapture -l <window-id>`. Its screenshot therefore shows the selected tab.
Changing the page pool to tabs without changing these two pieces would break capture
and cleanup.

Apple's [ScreenCaptureKit](https://developer.apple.com/documentation/screencapturekit)
also selects screen/window content. Switching to that API alone does not create a
page-targeted capture interface for hidden Safari tabs.

## Practical first design: tab loading plus per-window image capture

Separate page-loading capacity from screenshot capacity. A bounded pool of owned
tabs can navigate and extract DOM text while one or two owned windows capture ready
pages. The window count determines how many visible-tab captures can overlap.

```mermaid
flowchart LR
    Q[URLs] --> T[Owned tabs: overlapping navigation]
    T --> D[DOM extraction addressed to each tab]
    D --> C[Per-window capture lock]
    C --> S[Select tab, verify viewport, scroll and capture]
    S --> R[Save exact text, native images and coverage]
    R --> L[Stateless Luna reading]
```

Keep the ordinary Safari session, the existing document projection and native images.
Luna still receives the completed source package with images. Moving navigation into
tabs should not silently turn readers into text-only requests or replace source bytes
with another representation.

The required changes are contained but real:

1. **Tab ownership in the helper.** Add explicit create/select/evaluate/close-tab
   operations for a harness-owned window. Give jobs opaque internal handles and keep
   the mapping in the controller. Do not use a positional index alone: closing or
   reordering another tab changes it. Verify ownership and the expected document
   before effects, and preserve uncertainty on external modification.
2. **Separate loading and capture leases.** Allow background work on distinct tabs.
   Serialize selection, resize, scroll, screenshot and tab-layout mutations within
   each window. Opening/closing a tab can change the selected tab and viewport, so
   those operations must respect the same window lock.
3. **Verify actual rendered identity.** After selection, establish that the selected
   document and viewport match the source being captured. A completed DOM call is
   not proof that pixels have repainted. Test occluded windows and lazy content;
   preserve the existing source/URL checks and explicit image coverage.
4. **Retain scoped cancellation.** Cancel queued tab work, release capture leases and
   close only the job's owned tabs. Close the containing window only when its owned
   work is drained and no externally added tab would be affected. Keep the existing
   durable service receipts and no-replay behavior.

This can reduce window churn and overlap network waits with screenshot work. A
single window would serialize the image phase; tabs alone do not imply faster
throughput or lower memory use. A small multi-window tab pool is worth comparing
with the current six independent windows. Reusing a bounded set of existing windows
is also a useful control for separating window-creation overhead from tab benefits.

## A second route: browser-internal page snapshots

WebKit exposes [`Page.snapshotRect` and `snapshotNode`](https://github.com/WebKit/WebKit/blob/main/Source/JavaScriptCore/inspector/protocol/Page.json),
and the installed Inspector protocol registers them too. The
[page-agent implementation](https://github.com/WebKit/WebKit/blob/main/Source/WebCore/inspector/agents/InspectorPageAgent.cpp)
captures an inspected frame region into an image. This is a page-oriented route,
unlike capturing a macOS window.

The unresolved part is a reliable supported transport from our helper to ordinary
Safari page targets. Protocol presence does not establish a usable external endpoint
or correct snapshots of hidden tabs on this installation. A prototype would need
to demonstrate attachment, target identity, background rendering, image fidelity
and cleanup before this becomes a replacement for the current capture path.

`WKWebView` has a public
[`takeSnapshot`](https://developer.apple.com/documentation/webkit/wkwebview/takesnapshot(with:completionhandler:))
instance method, but using our own web views changes the browser/session model; it
is not an API for obtaining the existing Safari tab's web view.

Safari WebDriver is also not a direct substitute for the existing signed-in session:
WebKit documents [separate Automation windows and isolated browsing state](https://webkit.org/blog/6900/webdriver-support-in-safari-10/).
Apple's [setup documentation](https://developer.apple.com/documentation/webkit/testing-with-webdriver-in-safari)
describes an explicitly enabled driver service. This investigation did not enable
it, export cookies or replace ordinary Safari.

## What would establish that a tab implementation is worth adopting

Use the same source set and image geometry for six-window and tab-pool cases. Measure
first useful evidence, total completion, capture-lock wait, actual page concurrency
and peak memory. Include delayed pages, redirects, long/lazy pages, two identical URLs,
selection changes and cancellation during navigation/capture. Check exact source
identity, native images and coverage, plus cleanup and preservation of unrelated tabs.

The current code inspection establishes a concrete implementation path. It does not
establish a tab speedup, correct background snapshots or production readiness.
