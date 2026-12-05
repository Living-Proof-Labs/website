# SPDX-License-Identifier: Apache-2.0
"""collaboration-guidelines bumps move every consumer pin together and keep the release interface.

Proposed by Vera in the capability-verifier#72 review (guidelines bump checklist items 2, 3 and 6),
adapted for this repository. Offline: the shared release interface is recorded here and checked
against the workflow call when this repo has one. When a guidelines release changes
`semantic-release.yml` inputs or outputs, update SHARED_RELEASE_* in the same PR, after reading
the diff. LIVINGPROOF_NETWORK=1 also compares them with the pinned tag.

Run with: python3 tools/test_guidelines_pins.py
"""

from __future__ import annotations

import json
import os
import re
import unittest
import urllib.request
from pathlib import Path

REPO = "Living-Proof-Labs/collaboration-guidelines"
TAG = r"v(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)"
USES = re.compile(
    rf"^\s+uses:\s*{re.escape(REPO)}/\.github/workflows/"
    rf"(?P<file>[\w.-]+\.ya?ml)@(?P<ref>\S+)\s*$",
    re.MULTILINE,
)
GUIDELINES_PRESET = re.compile(rf"^github>{REPO}(?:[:#/]|$)", re.IGNORECASE)
PRESET = re.compile(rf"github>{REPO}:renovate-(?:preset|batching/leaves)#(?P<ref>{TAG})")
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


def workflow_path() -> Path | None:
    for name in (".github/workflows/verify.yml", ".github/workflows/release.yml"):
        path = ROOT / name
        if path.is_file() and USES.search(path.read_text()):
            return path
    return None


def guideline_calls(text: str | None = None) -> dict[str, re.Match[str]]:
    path = workflow_path()
    if text is None:
        if path is None:
            return {}
        text = path.read_text()
    calls: dict[str, re.Match[str]] = {}
    for match in USES.finditer(text):
        headers = re.findall(r"^  ([A-Za-z0-9_-]+):\s*$", text[: match.start()], re.MULTILINE)
        assert headers, "expected a job name above the guidelines workflow call"
        calls[headers[-1]] = match
    return calls


def preset_version(config: dict | None = None) -> str:
    if config is None:
        config = json.loads((ROOT / "renovate.json").read_text())
    candidates = [entry for entry in config.get("extends", []) if GUIDELINES_PRESET.match(entry)]
    if len(candidates) != 1:
        raise AssertionError("expected exactly one shared Guidelines preset")
    match = PRESET.fullmatch(candidates[0])
    if match is None:
        raise AssertionError("expected a baseline or Leaves preset pinned to an exact stable tag")
    return match.group("ref")


def pinned_versions(text: str | None = None, config: dict | None = None) -> set[str]:
    refs = {preset_version(config)}
    if text is not None or workflow_path() is not None:
        refs |= {match.group("ref") for match in guideline_calls(text).values()}
    return refs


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


class GuidelinesPins(unittest.TestCase):
    def test_every_guidelines_pin_is_a_full_release_tag(self):
        refs = pinned_versions()
        self.assertTrue(refs, "expected a Renovate preset pin and/or a release workflow call")
        for ref in refs:
            self.assertRegex(ref, rf"^{TAG}$", f"{ref} is not a full vX.Y.Z release tag")

    def test_workflow_call_and_renovate_preset_name_one_guidelines_release(self):
        # A partial bump (one pin moved, the other left behind) fails here.
        # Repos that only pin the preset still need exactly one release tag.
        self.assertEqual(len(pinned_versions()), 1, sorted(pinned_versions()))

    def test_only_one_exact_baseline_or_leaves_preset_is_allowed(self):
        prefix = f"github>{REPO}:"
        baseline = prefix + "renovate-preset#v9.21.0"
        leaves = prefix + "renovate-batching/leaves#v9.21.0"
        for entry in (baseline, leaves):
            self.assertEqual(preset_version({"extends": ["config:recommended", entry]}), "v9.21.0")
        for entries in (
            [], [baseline, leaves], [leaves, leaves], [leaves, prefix + "default#v9.21.0"],
            [leaves.replace("leaves", "roots")], [leaves.replace("v9.21.0", "main")],
            [leaves.replace("v9.21.0", "v9.21")], [leaves.replace("v9.21.0", "v09.21.0")],
            [leaves.replace("v9.21.0", "v9.21.0-rc.1")], [leaves + "\n"],
        ):
            with self.subTest(entries=entries), self.assertRaises(AssertionError):
                preset_version({"extends": entries})

    @unittest.skipUnless(
        workflow_path() is not None, "this repository has no guidelines workflow call"
    )
    def test_mismatched_pins_are_reported(self):
        text = workflow_path().read_text()
        mutated = USES.sub(lambda m: m.group(0).replace(m.group("ref"), "v2.2.0", 1), text, count=1)
        self.assertEqual(len(pinned_versions(mutated)), 2)

    @unittest.skipUnless(
        workflow_path() is not None, "this repository has no guidelines workflow call"
    )
    def test_release_call_uses_only_the_shared_interface(self):
        path = workflow_path()
        text = path.read_text()
        calls = guideline_calls(text)
        self.assertTrue(calls, "expected a job that uses the shared semantic-release workflow")
        for name, match in calls.items():
            inputs, outputs, permission = INTERFACES[match.group("file")]
            block = _job_block(text, name)
            self.assertLessEqual(set(_mapping(block, "with")), inputs)
            self.assertEqual(_mapping(block, "permissions").get("contents"), permission)
            used = set(re.findall(rf"needs\.{re.escape(name)}\.outputs\.([\w-]+)", text))
            self.assertLessEqual(used, outputs, sorted(used - outputs))

    @unittest.skipUnless(
        workflow_path() is not None, "this repository has no guidelines workflow call"
    )
    def test_an_unknown_release_output_is_reported(self):
        text = workflow_path().read_text()
        mutated = (
            text + "\n# needs.release.outputs.tag\n"
            if "needs.release.outputs" in text
            else text.replace(
                "permissions:", "needs.release.outputs.tag: placeholder\n  permissions:", 1
            )
        )
        found = set(re.findall(r"needs\.release\.outputs\.([\w-]+)", mutated))
        self.assertIn("tag", found)
        self.assertGreaterEqual(found - SHARED_RELEASE_OUTPUTS, {"tag"})

    @unittest.skipUnless(bool(os.environ.get("LIVINGPROOF_NETWORK")), "set LIVINGPROOF_NETWORK=1")
    @unittest.skipUnless(
        workflow_path() is not None, "this repository has no guidelines workflow call"
    )
    def test_recorded_interface_matches_the_pinned_shared_workflow(self):
        for match in guideline_calls().values():
            file, ref = match.group("file", "ref")
            inputs, outputs, _ = INTERFACES[file]
            url = f"https://raw.githubusercontent.com/{REPO}/{ref}/.github/workflows/{file}"
            with urllib.request.urlopen(url, timeout=30) as response:
                shared = response.read().decode()
            self.assertEqual(_workflow_call_keys(shared, "inputs"), inputs)
            self.assertEqual(_workflow_call_keys(shared, "outputs"), outputs)


if __name__ == "__main__":
    raise SystemExit(0 if unittest.main(verbosity=2, exit=False).result.wasSuccessful() else 1)
