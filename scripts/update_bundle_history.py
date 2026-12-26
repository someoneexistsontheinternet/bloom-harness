"""Record public ancestor bundle digests for safe upgrades in wheels/shallow checkouts."""

import hashlib
import json
from pathlib import Path
import subprocess


def main():
    root = Path(__file__).resolve().parents[1]
    paths = ["tools/bundled", "profiles"]
    rows = subprocess.check_output(
        ["git", "rev-list", "--objects", "HEAD", "--", *paths], cwd=root, text=True
    ).splitlines()
    objects = {}
    for row in rows:
        oid, _, path = row.partition(" ")
        if path.endswith((".py", ".md")) and any(path.startswith(p + "/") for p in paths):
            objects[oid] = path
    result = {}
    if objects:
        batch = subprocess.run(
            ["git", "cat-file", "--batch"],
            cwd=root,
            input=("\n".join(objects) + "\n").encode(),
            capture_output=True,
            check=True,
        ).stdout
        offset = 0
        for oid, path in objects.items():
            end = batch.index(b"\n", offset)
            _, kind, size = batch[offset:end].split()
            size = int(size)
            body = batch[end + 1 : end + 1 + size]
            offset = end + 2 + size
            if kind == b"blob":
                result.setdefault(path, set()).add(hashlib.sha256(body).hexdigest())
    for directory in paths:
        for path in (root / directory).glob("*"):
            if path.suffix in (".py", ".md"):
                result.setdefault(str(path.relative_to(root)), set()).add(
                    hashlib.sha256(path.read_bytes()).hexdigest()
                )
    target = root / "src/bloom41/data/bundled-history.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    previous = json.loads(target.read_text())["files"] if target.exists() else {}
    for path, hashes in previous.items():
        result.setdefault(path, set()).update(hashes)
    target.write_text(
        json.dumps(
            {"version": 1, "files": {p: sorted(values) for p, values in sorted(result.items())}},
            indent=2,
        )
        + "\n"
    )
    print(f"Recorded {sum(map(len, result.values()))} bundled versions across {len(result)} files")


if __name__ == "__main__":
    main()
