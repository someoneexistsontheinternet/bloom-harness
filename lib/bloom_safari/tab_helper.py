"""A versioned tab bridge, separate from the retained single-window helper."""

import hashlib

from .safari_helper import ASSETS, SafariHelper, prepare


class TabHelper(SafariHelper):
    app_name = "Bloom v4.1 Tabs Helper"
    executable = "Bloom41TabsHelper"
    identifier = "dev.bloom.v41.tabs-helper"
    protocol = 2
    script_asset = "tabs.applescript"
    swift_asset = "tabs_helper.swift"
    counts = {
        "status": 0,
        "open": 2,
        "init": 3,
        "state": 4,
        "navigate": 6,
        "claim": 6,
        "eval": 7,
        "select": 5,
        "resize": 5,
        "reset": 7,
        "close": 4,
        "quit-if-empty": 0,
        "check": 0,
        "setup": 0,
    }

    def paths(self):
        web = self.workspace / "web/tabs"
        return web, web / "native" / (self.app_name + ".app"), web / "native/helper.json"

    def expected_build(self):
        digest = hashlib.sha256(str(self.workspace).encode())
        for name in (self.swift_asset, self.script_asset):
            digest.update(name.encode())
            digest.update((ASSETS / name).read_bytes())
        digest.update(str(self.protocol).encode())
        digest.update(self.identifier.encode())
        return digest.hexdigest()


def prepare_tabs(root, log_directory):
    return prepare(root, log_directory, helper_class=TabHelper)
