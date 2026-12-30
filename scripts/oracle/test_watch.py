"""Offline tests using real OCI request and response models, never a live tenancy."""

import contextlib
import hashlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import oci
import setup_oci
import watch
from cryptography.hazmat.primitives import serialization
from oci.core import models


class WatchTests(unittest.TestCase):
    def setUp(self):
        self.identity = Mock()
        self.identity.list_availability_domains.return_value.data = [
            oci.identity.models.AvailabilityDomain(name="example:EU-MILAN-1-AD-1")
        ]
        self.compute = Mock()
        with patch.object(oci.identity, "IdentityClient", return_value=self.identity), \
                patch.object(oci.core, "ComputeClient", return_value=self.compute):
            self.monitor = watch.Monitor({"tenancy": "root"})

    def test_requests(self):
        self.compute.create_compute_capacity_report.return_value.data.shape_availabilities = []
        self.assertEqual(list(self.monitor.poll().values()), ["UNKNOWN"] * 3)
        requests = self.compute.create_compute_capacity_report.call_args_list
        self.assertEqual(len(requests), 3)
        shapes = []
        for call in requests:
            report = call.args[0]
            self.assertEqual(report.compartment_id, "root")
            self.assertEqual(report.availability_domain, "example:EU-MILAN-1-AD-1")
            row, = report.shape_availabilities
            cfg = row.instance_shape_config
            self.assertIsNone(row.fault_domain)
            shapes.append((row.instance_shape, cfg and cfg.ocpus, cfg and cfg.memory_in_gbs))
        self.assertEqual(shapes, list(watch.SHAPES.values()))

    def test_capacity(self):
        shape = next(iter(watch.SHAPES.values()))
        for state, count, expected in [
            ("AVAILABLE", 1, "AVAILABLE"),
            ("AVAILABLE", None, "AVAILABLE"),
            ("AVAILABLE", 0, "OUT_OF_HOST_CAPACITY"),
            ("HARDWARE_NOT_SUPPORTED", None, "HARDWARE_NOT_SUPPORTED"),
            ("OUT_OF_HOST_CAPACITY", None, "OUT_OF_HOST_CAPACITY"),
            ("NEW_STATUS", 1, "UNKNOWN"),
        ]:
            row = models.CapacityReportShapeAvailability(
                instance_shape=shape[0], availability_status=state, available_count=count,
            )
            self.compute.create_compute_capacity_report.return_value.data.shape_availabilities = [row]
            self.assertEqual(watch.report(self.compute, "root", "ad", shape), expected)

    @patch("watch.notify", return_value=True)
    def test_group_and_rearm(self, notify):
        self.monitor.poll = Mock(side_effect=[
            {"A": "AVAILABLE", "B": "AVAILABLE"},
            {"A": "HTTP 429 TooManyRequests"},
            {"A": "AVAILABLE", "B": "AVAILABLE"},
            {"A": "OUT_OF_HOST_CAPACITY", "B": "AVAILABLE"},
            {"A": "AVAILABLE", "B": "AVAILABLE"},
        ])
        for expected in [False, True, False, False, False]:
            self.assertEqual(self.monitor.cycle(), expected)
        self.assertEqual(notify.call_count, 3)
        self.assertIn("A, B.", notify.call_args_list[0].args[1])
        self.assertIn("incomplete", notify.call_args_list[1].args[0])
        self.assertTrue(notify.call_args_list[2].args[1].startswith("A."))

    @patch("watch.notify", return_value=True)
    def test_rate_limit(self, notify):
        self.compute.create_compute_capacity_report.side_effect = oci.exceptions.ServiceError(
            429, "TooManyRequests", {}, "sensitive details"
        )
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertTrue(self.monitor.cycle())
            self.assertTrue(self.monitor.cycle())
        self.assertNotIn("sensitive", output.getvalue())
        self.assertEqual(self.compute.create_compute_capacity_report.call_count, 2)
        notify.assert_called_once()

    @patch("watch.time.sleep")
    @patch("watch.notify")
    def test_intermittent_authentication(self, notify, sleep):
        unauthorized = oci.exceptions.ServiceError(401, "NotAuthenticated", {}, "details")
        lookup = self.identity.list_availability_domains
        lookup.side_effect = [unauthorized, lookup.return_value]
        with patch("watch.report", side_effect=[unauthorized] + ["OUT_OF_HOST_CAPACITY"] * 3):
            self.assertFalse(self.monitor.cycle())
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [2, 2])
        notify.assert_not_called()

    @patch("watch.time.sleep")
    @patch("watch.notify", return_value=True)
    def test_persistent_authentication_failure(self, notify, sleep):
        lookup = self.identity.list_availability_domains
        lookup.side_effect = oci.exceptions.ServiceError(401, "NotAuthenticated", {}, "details")
        self.assertTrue(self.monitor.cycle())
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [2, 5, 10])
        self.assertEqual(lookup.call_count, 4)
        self.compute.create_compute_capacity_report.assert_not_called()
        notify.assert_called_once()

    @patch("watch.notify", side_effect=[False, True])
    def test_alert_retry(self, notify):
        self.monitor.poll = Mock(return_value={"A": "AVAILABLE"})
        for _ in range(3):
            self.monitor.cycle()
        self.assertEqual(notify.call_count, 2)

    @patch("watch.subprocess.Popen")
    @patch("watch.subprocess.run")
    def test_disabled_notifications_use_popup(self, run, popup):
        run.return_value.returncode = 42
        self.assertTrue(watch.notify("Test", "Capacity available"))
        popup.assert_called_once()

    def test_network_failure_is_redacted(self):
        self.identity.list_availability_domains.side_effect = TimeoutError("private details")
        self.assertEqual(self.monitor.poll(), {"Oracle connection": "TimeoutError"})
        self.compute.create_compute_capacity_report.assert_not_called()

    def test_setup_and_sdk(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            with patch.multiple(setup_oci, DIRECTORY=path, CONFIG=path / "config", KEY=path / "key"), \
                    contextlib.redirect_stdout(io.StringIO()):
                with (
                    patch("builtins.input", side_effect=["fingerprint=bad", "key_file=bad"]),
                    self.assertRaises(SystemExit),
                ):
                    setup_oci.setup()
                self.assertFalse(setup_oci.CONFIG.exists())
                key = serialization.load_pem_private_key(setup_oci.KEY.read_bytes(), password=None)
                der = key.public_key().public_bytes(
                    serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo,
                )
                preview = [
                    "[DEFAULT]", "user=ocid1.user.oc1..example", "tenancy=ocid1.tenancy.oc1..example",
                    "fingerprint=" + hashlib.md5(der, usedforsecurity=False).digest().hex(":"),
                    "region=us-ashburn-1", "key_file=ignored",
                ]
                with patch("builtins.input", side_effect=preview):
                    setup_oci.setup()
                for file in [setup_oci.CONFIG, setup_oci.KEY]:
                    self.assertEqual(file.stat().st_mode & 0o777, 0o600)
                monitor = watch.Monitor(setup_oci.read_config())
                self.assertIn("eu-milan-1", monitor.compute.base_client.endpoint)


if __name__ == "__main__":
    unittest.main()
