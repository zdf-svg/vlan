import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from backend import deploy


class DeployTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(directory)
        self.runtime = self.root / ".runtime"
        self.runtime.mkdir()
        self.destination = self.root / "web" / "dist"
        self.destination.mkdir(parents=True)
        (self.destination / "index.html").write_text("previous")
        self.enterContext(patch.object(deploy.service, "ROOT", self.root))
        self.enterContext(patch.object(deploy.service, "RUNTIME", self.runtime))
        self.stop = self.enterContext(patch.object(deploy.service, "stop"))
        self.start = self.enterContext(patch.object(deploy.service, "start"))
        self.migrate = self.enterContext(patch.object(deploy, "migrate_legacy"))

    def test_build_failure_preserves_previous_server_and_files(self):
        with patch.object(deploy, "build", side_effect=RuntimeError("build failed")):
            with self.assertRaisesRegex(RuntimeError, "build failed"):
                deploy.deploy(migrate=True)
        self.stop.assert_not_called()
        self.start.assert_not_called()
        self.migrate.assert_not_called()
        self.assertEqual((self.destination / "index.html").read_text(), "previous")

    def test_deploy_stages_before_restart_and_passes_actual_bundle_to_verifier(self):
        def stage(path, release):
            (path / "assets").mkdir(parents=True)
            (path / "index.html").write_text('<script src="/assets/new.js"></script>')
            (path / "assets" / "new.js").write_bytes(b"new")
            (path / "assets" / "network-map.js").write_bytes(b"lazy graph")
            return deploy.bundle_files(path)

        steps = Mock()
        steps.attach_mock(self.stop, "stop")
        steps.attach_mock(self.start, "start")
        with patch.object(deploy, "build", side_effect=stage), patch.object(deploy, "verify") as verify:
            steps.attach_mock(verify, "verify")
            deploy.deploy()

        self.assertEqual([call[0] for call in steps.mock_calls], ["stop", "start", "verify"])
        self.assertEqual((self.destination / "assets" / "new.js").read_bytes(), b"new")
        self.assertEqual(verify.call_args.args[0]["/assets/new.js"], b"new")
        self.assertEqual(verify.call_args.args[0]["/assets/network-map.js"], b"lazy graph")
        self.assertIn(verify.call_args.args[1], (self.destination / "release.json").read_text())
