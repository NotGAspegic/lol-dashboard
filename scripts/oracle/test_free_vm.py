"""No cloud requests. Simulate OCI policy decisions and launch outcomes."""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as Record
from unittest.mock import Mock, patch

import free_vm as vm
import oci
import watch


class FreeVmTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.marker = Path(temp.name) / "launch"
        for module in (vm, watch):
            override = patch.object(module, "MARKER", self.marker)
            override.start()
            self.addCleanup(override.stop)
        self.monitor = Mock(domain="test:EU-MILAN-1-AD-1", warned=False)
        self.launcher = object.__new__(vm.FreeLauncher)
        self.launcher.monitor = self.monitor
        self.launcher.tenancy = "root"
        self.launcher.ssh = "ssh-rsa test"
        self.launcher.retry = lambda fn: fn()
        self.launcher.osp = Mock()
        self.launcher.network = Mock()
        self.launcher.limits = Mock()
        self.launcher.usage = Mock()
        self.plan = Record(plan_type="FREE_TIER", upgrade_state="PROMO", is_intent_to_pay=False,
                           time_plan_upgrade=None)
        self.api = self.monitor.compute.launch_instance
        self.big, self.small, self.amd = watch.SHAPES
        self.monitor.poll.return_value = {key: "AVAILABLE" for key in watch.SHAPES}

    def mock_checks(self):
        def answer(method, data):
            method.return_value = Record(data=data, has_next_page=False)

        answer(self.monitor.identity.list_region_subscriptions,
               [Record(is_home_region=True, region_name="eu-milan-1")])
        answer(self.monitor.identity.list_compartments, [])
        answer(self.monitor.compute.list_instances, [])
        self.resources = Record(used=0, available=200)
        answer(self.launcher.limits.get_resource_availability, self.resources)
        answer(self.launcher.usage.request_summarized_usages, Record(items=[]))
        answer(self.launcher.osp.list_subscriptions, Record(items=[self.plan]))
        self.launcher.subnet = Mock(return_value="subnet")
        answer(self.monitor.compute.list_shapes,
               [Record(shape=vm.A1, billing_type="LIMITED_FREE")])
        self.image = Record(compartment_id=None, lifecycle_state="AVAILABLE", id="ubuntu",
                            operating_system="Canonical Ubuntu",
                            operating_system_version="24.04 Minimal aarch64", size_in_mbs=47694)
        answer(self.monitor.compute.list_images, [self.image])

    def test_subscription(self):
        for key, value in [("plan_type", "PAYG"), ("upgrade_state", "SUBMITTED"),
                           ("is_intent_to_pay", True), ("time_plan_upgrade", "today"),
                           ("plan_type", "UNKNOWN_ENUM_VALUE")]:
            changed = Record(**{**vars(self.plan), key: value})
            with self.assertRaises(vm.Blocked):
                vm.check_plan([changed])
        for subscriptions in ([], [self.plan, self.plan]):
            with self.assertRaises(vm.Blocked):
                vm.check_plan(subscriptions)

    def test_fail_closed(self):
        for condition in ("storage", "instances", "monthly", "paid", "image", "page", "region"):
            self.mock_checks()
            if condition == "storage":
                self.resources.available = 199
            elif condition == "instances":
                self.monitor.compute.list_instances.return_value.data = [Record()]
            elif condition == "monthly":
                self.launcher.usage.request_summarized_usages.return_value.data.items = [
                    Record(service="Compute", sku_name="Ampere")]
            elif condition == "image":
                self.image.compartment_id = "custom"
            elif condition == "page":
                self.launcher.osp.list_subscriptions.return_value.has_next_page = True
            elif condition == "region":
                self.monitor.identity.list_region_subscriptions.return_value.data[0].is_home_region = False
            elif condition == "paid":
                self.plan.plan_type = "PAYG"
            with self.subTest(condition=condition), self.assertRaises(vm.Blocked):
                self.launcher.launch(vm.FREE[0])
            self.plan.plan_type = "FREE_TIER"
        self.assertFalse(self.marker.exists())
        self.api.assert_not_called()

    @patch("watch.notify")
    def test_first_choice_and_stop(self, notify):
        self.mock_checks()
        self.assertIsNone(watch.auto_cycle(self.monitor, self.launcher))
        self.api.assert_called_once()
        request = self.api.call_args.args[0]
        self.assertEqual(request.shape, vm.A1)
        self.assertEqual(request.shape_config.ocpus, 2)
        self.assertEqual(request.shape_config.memory_in_gbs, 12)
        self.assertEqual(request.source_details.boot_volume_size_in_gbs, 50)
        self.assertEqual(request.source_details.boot_volume_vpus_per_gb, 10)
        self.assertEqual(request.create_vnic_details.subnet_id, "subnet")
        self.assertEqual(request.metadata, {"ssh_authorized_keys": "ssh-rsa test"})
        self.assertEqual(self.api.call_args.kwargs["opc_retry_token"], self.marker.read_text().strip())
        with self.assertRaises(vm.Blocked):
            self.launcher.launch(vm.FREE[1])
        self.api.assert_called_once()

    @patch("watch.notify")
    def test_race_then_small(self, notify):
        self.mock_checks()
        self.api.side_effect = [oci.exceptions.ServiceError(500, "InternalError", {},
                                                            "Out of host capacity."), Mock()]
        self.assertIsNone(watch.auto_cycle(self.monitor, self.launcher))
        self.assertEqual([c.args[0].shape_config.ocpus for c in self.api.call_args_list], [2, 1])
        self.assertTrue(self.marker.exists())

    @patch("watch.notify")
    def test_uncertain_outcome(self, notify):
        self.mock_checks()
        self.api.side_effect = TimeoutError()
        self.assertIsNone(watch.auto_cycle(self.monitor, self.launcher))
        self.api.assert_called_once()
        self.assertTrue(self.marker.exists())

    @patch("watch.notify")
    def test_amd_never_launched(self, notify):
        self.monitor.poll.return_value = {self.amd: "AVAILABLE"}
        self.assertFalse(watch.auto_cycle(self.monitor, self.launcher))
        self.api.assert_not_called()
        for bad in (watch.SHAPES[self.amd], (vm.A1, 4, 24), (vm.A1, 2, 16)):
            with self.assertRaises(vm.Blocked):
                self.launcher.launch(bad)

    @patch("watch.notify")
    def test_failed_checks(self, notify):
        self.mock_checks()
        self.launcher.osp.list_subscriptions.side_effect = TimeoutError()
        self.assertTrue(watch.auto_cycle(self.monitor, self.launcher))
        self.api.assert_not_called()
        self.assertFalse(self.marker.exists())


if __name__ == "__main__":
    unittest.main()
