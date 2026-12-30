"""One-shot OCI launch with a restrictive Free Tier policy for the Farsight tenancy."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import oci
from cryptography.hazmat.primitives.serialization import load_ssh_public_key
from oci.core import models
from setup_oci import DIRECTORY, REGION

MARKER = DIRECTORY / "farsight-launch"
SSH_KEY = Path.home() / ".ssh/farsight-oracle.pub"
A1 = "VM.Standard.A1.Flex"
FREE = ((A1, 2, 12), (A1, 1, 6))
NAME = "farsight-backend"


class Blocked(Exception):
    """A safe, non-sensitive reason to withhold launch."""


def require(condition, reason):
    if not condition:
        raise Blocked(reason)


def check_plan(subscriptions):
    require(len(subscriptions) == 1, "Expected exactly one Oracle subscription.")
    plan = subscriptions[0]
    require(plan.plan_type == "FREE_TIER" and plan.upgrade_state == "PROMO"
            and plan.is_intent_to_pay is False and plan.time_plan_upgrade is None,
            "Free Tier without an upgrade could not be verified.")


def build_request(tenancy, domain, shape, image, subnet_id, ssh):
    require(shape in FREE, "Shape outside free policy.")
    name, cpu, memory = shape
    return models.LaunchInstanceDetails(
        compartment_id=tenancy, availability_domain=domain, display_name=NAME,
        shape=name, shape_config=models.LaunchInstanceShapeConfigDetails(
            ocpus=cpu, memory_in_gbs=memory),
        metadata={"ssh_authorized_keys": ssh},
        instance_options=models.InstanceOptions(are_legacy_imds_endpoints_disabled=True),
        is_pv_encryption_in_transit_enabled=True,
        create_vnic_details=models.CreateVnicDetails(subnet_id=subnet_id, assign_public_ip=True),
        source_details=models.InstanceSourceViaImageDetails(
            image_id=image, boot_volume_size_in_gbs=50, boot_volume_vpus_per_gb=10),
    )


class FreeLauncher:
    def __init__(self, config, monitor, retry):
        require(config["region"] == REGION == "eu-milan-1", "Milan only.")
        self.monitor = monitor
        self.tenancy = config["tenancy"]
        self.retry = retry
        opts = {"timeout": (5, 20), "retry_strategy": oci.retry.NoneRetryStrategy()}
        self.osp = oci.osp_gateway.SubscriptionServiceClient(config, **opts)
        self.network = oci.core.VirtualNetworkClient(config, **opts)
        self.limits = oci.limits.LimitsClient(config, **opts)
        self.usage = oci.usage_api.UsageapiClient(config, **opts)
        require(SSH_KEY.with_suffix("").is_file(), "Missing the Farsight SSH private key.")
        fields = SSH_KEY.read_text().splitlines()
        require(len(fields) == 1, "Expected a single SSH public key.")
        self.ssh = " ".join(fields[0].split()[:2])
        load_ssh_public_key(self.ssh.encode())

    def read(self, fn, *args, **kwargs):
        response = self.retry(lambda: fn(*args, **kwargs))
        require(not response.has_next_page, "Incomplete resource listing.")
        return response.data

    def check_account(self):
        regions = self.read(self.monitor.identity.list_region_subscriptions, self.tenancy)
        require(len(regions) == 1 and regions[0].is_home_region is True
                and regions[0].region_name == REGION, "Expected only Milan as home region.")
        require(self.read(self.monitor.identity.list_compartments, self.tenancy,
                          compartment_id_in_subtree=True, lifecycle_state="ACTIVE") == [],
                "Additional compartments prevent safe verification.")
        require(self.read(self.monitor.compute.list_instances, self.tenancy) == [],
                "An instance already exists or was recently terminated.")
        free = self.read(self.limits.get_resource_availability, "block-storage",
                         "total-free-storage-gb-regional", self.tenancy)
        require(free.used == 0 and free.available == 200, "Expected 200 GB of unused free storage.")

    def check_ampere(self):
        for quota, minimum in (("standard-a1-core-regional-count", 2),
                               ("standard-a1-memory-regional-count", 12)):
            value = self.read(self.limits.get_resource_availability, "compute", quota, self.tenancy)
            require(value.used == 0 and value.available >= minimum, "Ampere quota unavailable.")
        # A1 is metered monthly. Reject earlier compute activity, even if the VM is gone.
        day = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        query = oci.usage_api.models.RequestSummarizedUsagesDetails(
            tenant_id=self.tenancy, time_usage_started=day.replace(day=1),
            time_usage_ended=day + timedelta(days=1), granularity="DAILY",
            query_type="USAGE", group_by=["service", "skuName"],
        )
        for item in self.read(self.usage.request_summarized_usages, query).items:
            require(item.service and item.sku_name, "Unidentified usage record.")
            require("compute" not in item.service.lower() and "ampere" not in item.sku_name.lower(),
                    "Earlier compute usage this month. Check the free allowance manually.")

    def subnet(self):
        matches = [s for s in self.read(self.network.list_subnets, self.tenancy)
                   if s.display_name == "public subnet-farsight-vcn"]
        require(len(matches) == 1, "Expected one Farsight public subnet.")
        subnet = matches[0]
        require(subnet.prohibit_public_ip_on_vnic is False and subnet.lifecycle_state == "AVAILABLE"
                and self.read(self.network.get_vcn, subnet.vcn_id).display_name == "farsight-vcn",
                "Farsight network unavailable.")
        for list_id in subnet.security_list_ids:
            for rule in self.read(self.network.get_security_list, list_id).ingress_security_rules:
                if rule.protocol == "1":  # ICMP
                    continue
                port = rule.tcp_options and rule.tcp_options.destination_port_range
                require(rule.protocol == "6" and port and port.min == port.max == 22,
                        "Subnet permits ingress beyond SSH and ICMP.")
        return subnet.id

    def prepare(self, shape):
        require(not MARKER.exists(), "Launch already attempted. Check Oracle Instances.")
        require(shape in FREE, "Shape outside free policy.")
        self.check_account()
        name = shape[0]
        self.check_ampere()
        subnet_id = self.subnet()
        domain = self.monitor.domain
        shapes = self.read(self.monitor.compute.list_shapes, self.tenancy, availability_domain=domain)
        require(any(s.shape == name and s.billing_type == "LIMITED_FREE" for s in shapes),
                "Oracle did not confirm the expected free billing type.")
        version = "24.04 Minimal aarch64"
        images = self.read(self.monitor.compute.list_images, self.tenancy, shape=name,
                           operating_system="Canonical Ubuntu", operating_system_version=version,
                           sort_by="TIMECREATED", sort_order="DESC")
        platform = [i for i in images if i.compartment_id is None and i.lifecycle_state == "AVAILABLE"
                    and i.operating_system == "Canonical Ubuntu" and i.operating_system_version == version
                    and i.size_in_mbs <= 50 * 1024]
        require(platform, "No compatible official Ubuntu 24.04 Minimal image.")
        # Check subscription last. Trial compute limits alone are much larger than Always Free.
        check_plan(self.read(self.osp.list_subscriptions, REGION, self.tenancy).items)
        return build_request(self.tenancy, domain, shape, platform[0].id, subnet_id, self.ssh)

    def launch(self, shape):
        details = self.prepare(shape)
        token = str(uuid4())
        # Atomic across local watchers. Keep this on timeout, crash or ambiguous response.
        with MARKER.open("x") as f:
            f.write(token + "\n")
        try:
            self.monitor.compute.launch_instance(
                details, opc_retry_token=token, retry_strategy=oci.retry.NoneRetryStrategy())
        except oci.exceptions.ServiceError as error:
            capacity = error.status in (400, 500) and "out of host capacity" in (error.message or "").lower()
            if capacity or error.status in (401, 429):
                MARKER.unlink()
            if capacity:
                return False
            raise
        return True
