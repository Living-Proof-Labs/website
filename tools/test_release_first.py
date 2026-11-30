# SPDX-License-Identifier: Apache-2.0
"""Release-first on main (#73): `verify` gates `release`, then the stamped site follows it.

collaboration-guidelines docs/releases.md L99-103: verification gates `release`,
`release` tags `main` first, and every job that builds, packages, or deploys a
versioned artifact on `main` depends on `release` and receives its `version`,
`git-tag`, and `commit` outputs. L174-180: no forecast on a normal main push.
Pull requests keep their candidate preview build.
"""
import json
from pathlib import Path
import re
import unittest

WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/release.yml"
PUBLISHED_AT_THIS_COMMIT = (
    "needs.release.outputs.published == 'true'",
    "needs.release.outputs.version != ''",
    "needs.release.outputs.git-tag == format('v{0}', needs.release.outputs.version)",
    "needs.release.outputs.commit == github.sha",
)


def job(name):
    body = WORKFLOW.read_text().split(f"\n  {name}:\n", 1)[1]
    return re.split(r"^  (?=[\w-]+:\s*$)", body, flags=re.MULTILINE)[0]


def needs(block):
    found = re.search(r"^    needs: (?:\[([^\]]*)\]|(\S+))$", block, flags=re.MULTILINE)
    return {n.strip() for n in (found.group(1) or found.group(2)).split(",")}


def condition(block):
    found = re.search(r"^    if: (?:>-\n((?: {6}.*\n)+)|(.+)\n)", block, flags=re.MULTILINE)
    return " ".join((found.group(1) or found.group(2)).split())


class ReleaseFirst(unittest.TestCase):
    def test_no_forecast_runs_on_a_main_push(self):
        self.assertEqual(condition(job("version")),
                         "github.event_name == 'pull_request' && github.base_ref == 'main'")
        self.assertEqual(condition(job("site")), "github.event_name == 'pull_request' && github.base_ref == 'main'")

    def test_verification_gates_the_release_not_a_forecast_build(self):
        release = job("release")
        self.assertEqual(needs(release), {"verify"})
        self.assertEqual(condition(release),
                         "github.event_name == 'push' && github.ref == 'refs/heads/main'")
        self.assertNotIn("needs.version", release)
        self.assertNotIn("needs.site", release)
        self.assertNotIn("expected-", release)

    def test_the_stamped_site_is_built_after_the_release_from_its_outputs(self):
        site = job("site-release")
        self.assertEqual(needs(site), {"release"})
        gate = condition(site)
        self.assertIn("github.event_name == 'push' && github.ref == 'refs/heads/main'", gate)
        for term in PUBLISHED_AT_THIS_COMMIT:
            self.assertIn(term, gate)
        self.assertIn("uses: ./.github/workflows/site-artifact.yml", site)
        self.assertIn("version: ${{ needs.release.outputs.version }}", site)
        self.assertIn("commit: ${{ needs.release.outputs.commit }}", site)
        self.assertIn("run: ${{ github.run_id }}", site)
        self.assertIn("attempt: ${{ github.run_attempt }}", site)
        self.assertNotIn("needs.version", site)

    def test_the_deploy_uses_the_site_built_after_the_release(self):
        deploy = job("deploy")
        self.assertEqual(needs(deploy), {"release", "site-release"})
        gate = condition(deploy)
        for term in PUBLISHED_AT_THIS_COMMIT:
            self.assertIn(term, gate)
        self.assertIn("needs.site-release.result == 'success'", gate)
        self.assertIn("artifact_id: ${{ needs.site-release.outputs.artifact-id }}", deploy)
        self.assertIn("digest: ${{ needs.site-release.outputs.digest }}", deploy)
        self.assertIn("run: ${{ github.run_id }}", deploy)
        self.assertIn("attempt: ${{ github.run_attempt }}", deploy)
        self.assertNotIn("needs.version", deploy)
        self.assertNotIn("needs.site.", deploy)

    def test_the_gate_lets_a_main_push_skip_the_forecast_and_candidate_site(self):
        gate = job("verification-gate")
        allowed = json.loads(re.search(r"ALLOWED_SKIPS: '([^']*)'", gate).group(1))
        self.assertEqual(sorted(allowed["push"]), ["site", "version"])
        self.assertNotIn("site-release", needs(gate))


if __name__ == "__main__":
    unittest.main(verbosity=2)
