"""Static checks for the GitHub release workflow's stable download aliases."""

import os
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RELEASE_WORKFLOW = os.path.join(REPO_ROOT, ".github", "workflows", "release.yml")


class TestReleaseWorkflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(RELEASE_WORKFLOW, encoding="utf-8") as fh:
            cls.workflow = fh.read()

    def test_publish_creates_stable_download_aliases(self):
        self.assertIn("Create stable download aliases", self.workflow)
        self.assertIn(
            'cp "$(ls FocusGuard-Setup-*.exe | head -n 1)" FocusGuard-Setup.exe',
            self.workflow,
        )
        self.assertIn(
            'cp "$(ls *.deb | head -n 1)" focus-guard_amd64.deb',
            self.workflow,
        )

    def test_publish_uploads_stable_aliases_and_versioned_assets(self):
        files_block = self.workflow.split("files: |", 1)[1]
        for entry in (
            "dist/*.deb",
            "dist/FocusGuard-Setup-*.exe",
            "dist/FocusGuard-Setup.exe",
            "dist/focus-guard_amd64.deb",
            "dist/FocusGuard-portable-win64.zip",
            "dist/SHA256SUMS.txt",
        ):
            self.assertIn(entry, files_block)

    def test_sha256sums_covers_debs_and_exes_after_aliasing(self):
        alias_pos = self.workflow.index("Create stable download aliases")
        sums_pos = self.workflow.index("Generate SHA256SUMS.txt")
        self.assertLess(alias_pos, sums_pos)
        self.assertIn(
            "sha256sum *.deb *.whl *.tar.gz *.zip *.exe > SHA256SUMS.txt",
            self.workflow,
        )

    def test_least_privilege_permissions(self):
        before_jobs = self.workflow.split("jobs:", 1)[0]
        self.assertIn("permissions:\n  contents: read", before_jobs)
        self.assertNotIn("contents: write", before_jobs)

        publish = self.workflow.split("\n  publish:\n", 1)[1]
        publish_head = publish.split("    steps:", 1)[0]
        self.assertIn("permissions:\n      contents: write", publish_head)
        self.assertNotIn("contents: write", self.workflow.replace(publish, ""))


if __name__ == "__main__":
    unittest.main()
