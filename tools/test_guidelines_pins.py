# SPDX-License-Identifier: Apache-2.0
"""Verify exact release-action pins and the reusable workflow interface.

LIVINGPROOF_NETWORK=1 also checks the declared interface at each pinned release.
"""

from __future__ import annotations

import os
import re
import unittest
import urllib.request
from pathlib import Path

REPO = "Living-Proof-Labs/release-action"
TAG = r"v(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)"
USES = re.compile(
    rf"^\s+uses:\s*{re.escape(REPO)}/\.github/workflows/"
    rf"(?P<file>[\w.-]+\.ya?ml)@(?P<ref>\S+)\s*$",
    re.MULTILINE,
)
SHARED_RELEASE_INPUTS = {"dry-run", "draft-release", "expected-version", "expected-commit"}
SHARED_RELEASE_OUTPUTS = {"draft-created", "published", "version", "git-tag", "release-url", "commit"}
CANDIDATE_INPUTS = {"replay-tag"}
CANDIDATE_OUTPUTS = {
    "semver-version", "pep440-version", "debian-version", "version",
    "git-tag", "commit", "run-id", "run-attempt",
}
INTERFACES = {
    "semantic-release.yml": (SHARED_RELEASE_INPUTS, SHARED_RELEASE_OUTPUTS, "write"),
    "semantic-release-candidate.yml": (CANDIDATE_INPUTS, CANDIDATE_OUTPUTS, "read"),
}


def _root() -> Path:
    here = Path(__file__).resolve().parent
    for candidate in (here, *here.parents):
        if (candidate / "renovate.json").is_file():
            return candidate
    raise AssertionError("could not find the repository root (renovate.json)")


ROOT = _root()


def workflow_paths() -> tuple[Path, ...]:
    workflows = ROOT / ".github" / "workflows"
    return (workflows / "release.yml", workflows / "deploy.yml")


def release_calls(text: str) -> dict[str, re.Match[str]]:
    calls: dict[str, re.Match[str]] = {}
    for match in USES.finditer(text):
        headers = re.findall(r"^  ([A-Za-z0-9_-]+):\s*$", text[: match.start()], re.MULTILINE)
        assert headers, "expected a job name above the release workflow call"
        calls[headers[-1]] = match
    return calls


def _job_block(text: str, job: str) -> str:
    match = re.search(rf"^  {re.escape(job)}:\n", text, re.MULTILINE)
    assert match, f"job {job} not found"
    start = match.start()
    end = len(text)
    for later in re.finditer(r"^  [A-Za-z0-9_-]+:\s*$", text[match.end() :], re.MULTILINE):
        end = match.end() + later.start()
        break
    return text[start:end]


def _mapping(block: str, key: str, indent: int = 4) -> dict[str, str]:
    pad = " " * indent
    inner = " " * (indent + 2)
    found = re.search(rf"^{pad}{re.escape(key)}:\n((?:{inner}.*\n)*)", block, re.MULTILINE)
    if not found:
        return {}
    return dict(re.findall(rf"^{inner}([A-Za-z0-9_-]+):\s*(\S+)", found.group(1), re.MULTILINE))


def _workflow_call_keys(shared: str, section: str) -> set[str]:
    call = re.search(r"^  workflow_call:\n((?:    .*\n)+)", shared, re.MULTILINE)
    assert call, "expected a workflow_call interface"
    body = call.group(1)
    found = re.search(rf"^    {re.escape(section)}:\n((?:      .*\n)+)", body, re.MULTILINE)
    if not found:
        return set()
    return set(re.findall(r"^      ([A-Za-z0-9_-]+):", found.group(1), re.MULTILINE))


class ReleasePins(unittest.TestCase):
    def test_release_calls_use_exact_pins_and_only_the_shared_interface(self):
        expected = {"release.yml": {"version", "release"}, "deploy.yml": {"version"}}
        for path in workflow_paths():
            text = path.read_text()
            calls = release_calls(text)
            self.assertEqual(set(calls), expected[path.name])
            for name, match in calls.items():
                with self.subTest(workflow=path.name, job=name):
                    self.assertRegex(match.group("ref"), rf"^{TAG}$")
                    inputs, outputs, permission = INTERFACES[match.group("file")]
                    block = _job_block(text, name)
                    self.assertLessEqual(set(_mapping(block, "with")), inputs)
                    self.assertEqual(_mapping(block, "permissions").get("contents"), permission)
                    used = set(re.findall(rf"needs\.{re.escape(name)}\.outputs\.([\w-]+)", text))
                    self.assertLessEqual(used, outputs, sorted(used - outputs))

    def test_an_unknown_release_output_is_reported(self):
        text = (ROOT / ".github/workflows/release.yml").read_text()
        found = set(re.findall(r"needs\.release\.outputs\.([\w-]+)", text + "\n# needs.release.outputs.tag\n"))
        self.assertGreaterEqual(found - SHARED_RELEASE_OUTPUTS, {"tag"})

    @unittest.skipUnless(bool(os.environ.get("LIVINGPROOF_NETWORK")), "set LIVINGPROOF_NETWORK=1")
    def test_recorded_interface_matches_the_pinned_shared_workflow(self):
        pins = {
            match.group("file", "ref")
            for path in workflow_paths()
            for match in release_calls(path.read_text()).values()
        }
        self.assertEqual({file for file, _ in pins}, set(INTERFACES))
        for file, ref in sorted(pins):
            inputs, outputs, _ = INTERFACES[file]
            url = f"https://raw.githubusercontent.com/{REPO}/{ref}/.github/workflows/{file}"
            with urllib.request.urlopen(url, timeout=30) as response:
                shared = response.read().decode()
            self.assertEqual(_workflow_call_keys(shared, "inputs"), inputs)
            self.assertEqual(_workflow_call_keys(shared, "outputs"), outputs)


if __name__ == "__main__":
    raise SystemExit(0 if unittest.main(verbosity=2, exit=False).result.wasSuccessful() else 1)
