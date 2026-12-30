"""Poll Milan capacity. Only the explicit auto command can provision a VM."""

import shutil
import subprocess
import sys
import time
from xml.sax.saxutils import escape

import oci
from free_vm import FREE, MARKER, Blocked, FreeLauncher
from oci.core import models
from setup_oci import CONFIG, read_config, setup

# The SDK's transport exceptions (including timeouts) inherit from OSError.
WATCH_ERRORS = (Blocked, oci.exceptions.ClientError, oci.exceptions.ServiceError, OSError, ValueError)

SHAPES = {
    "A1 (2 OCPU, 12 GB)": ("VM.Standard.A1.Flex", 2, 12),
    "A1 (1 OCPU, 6 GB)": ("VM.Standard.A1.Flex", 1, 6),
    "AMD E2.1.Micro": ("VM.Standard.E2.1.Micro", None, None),
}
TOAST = r"""
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType=WindowsRuntime] | Out-Null
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml([Console]::In.ReadToEnd())
$id = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
$sender = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($id)
if ($sender.Setting.ToString() -ne 'Enabled') { exit 42 }
$sender.Show([Windows.UI.Notifications.ToastNotification]::new($xml))
"""


def notify(title, message, test=False, final=False):
    print(f"{title} - {message}", flush=True)
    xml = (
        '<toast activationType="protocol" launch="https://cloud.oracle.com/compute/instances?region=eu-milan-1">'
        '<visual><binding template="ToastGeneric">'
        f'<text>{escape(title)}</text><text>{escape(message)}</text>'
        '</binding></visual></toast>'
    )
    powershell = [shutil.which("powershell.exe") or "powershell.exe", "-NoProfile",
                  "-NonInteractive", "-WindowStyle", "Hidden", "-Command"]
    try:
        # Exit 42 selects the desktop fallback. Check all other failures below.
        result = subprocess.run(powershell + [TOAST], input=xml, text=True,
                                capture_output=True, timeout=20, check=False)
        if result.returncode == 42:
            print("Windows banners disabled. Using a desktop pop-up.", flush=True)
            # Run independently so an unattended dialog never pauses polling.
            body = message.replace("Click to check", "Open Oracle Cloud to check").replace("'", "''")
            caption = title.replace("'", "''")
            command = (f"$ErrorActionPreference = 'Stop'; "
                       f"(New-Object -ComObject WScript.Shell).Popup('{body}', "
                       f"{8 if test else 0}, '{caption}', 4160) | Out-Null")
            popup = subprocess.Popen(powershell + [command], stdin=subprocess.DEVNULL)
            if test:
                return popup.wait(timeout=25) == 0
            if final:
                return popup.wait() == 0
            return True
        result.check_returncode()
        return True
    except (OSError, subprocess.SubprocessError) as error:
        print(f"Windows notification failed ({type(error).__name__}). Check WSL interop "
              "and Windows notification settings for PowerShell.", file=sys.stderr)
        return False


def report(client, tenancy, domain, shape):
    name, cpu, memory = shape
    request = models.CreateCapacityReportShapeAvailabilityDetails(instance_shape=name)
    if cpu:
        request.instance_shape_config = models.CapacityReportInstanceShapeConfig(
            ocpus=cpu, memory_in_gbs=memory,
        )
    details = models.CreateComputeCapacityReportDetails(
        compartment_id=tenancy, availability_domain=domain, shape_availabilities=[request],
    )
    rows = client.create_compute_capacity_report(details).data.shape_availabilities or []
    statuses = set()
    for row in rows:
        if row.instance_shape != name:
            continue
        if row.availability_status == "AVAILABLE":
            if row.available_count is None or row.available_count > 0:
                return "AVAILABLE"
            statuses.add("OUT_OF_HOST_CAPACITY")
        else:
            statuses.add(row.availability_status)
    if statuses and statuses <= {"OUT_OF_HOST_CAPACITY", "HARDWARE_NOT_SUPPORTED"}:
        return "OUT_OF_HOST_CAPACITY" if "OUT_OF_HOST_CAPACITY" in statuses else "HARDWARE_NOT_SUPPORTED"
    return "UNKNOWN"


def describe(error):
    # Avoid logging SDK exceptions containing request details or config contents.
    if isinstance(error, Blocked):
        return str(error)
    if isinstance(error, oci.exceptions.ServiceError):
        return f"HTTP {error.status} {error.code}"
    return type(error).__name__


def request_with_auth_retry(operation, *args):
    """Retry only transient 401s, leaving quota and service errors to the poller."""
    for delay in (2, 5, 10, None):
        try:
            return operation(*args)
        except oci.exceptions.ServiceError as error:
            if error.status != 401 or delay is None:
                raise
            print(f"Oracle returned HTTP 401. Retrying in {delay} seconds.", flush=True)
            time.sleep(delay)


class Monitor:
    def __init__(self, config):
        options = {"timeout": (5, 20), "retry_strategy": oci.retry.NoneRetryStrategy()}
        self.tenancy = config["tenancy"]
        self.identity = oci.identity.IdentityClient(config, **options)
        self.compute = oci.core.ComputeClient(config, **options)
        self.domain = None
        self.announced = set()
        self.warned = False

    def discover(self):
        if not self.domain:
            domains = request_with_auth_retry(
                self.identity.list_availability_domains, self.tenancy
            ).data
            if len(domains) != 1 or not domains[0].name.endswith(":EU-MILAN-1-AD-1"):
                raise Blocked("Expected a single Milan availability domain.")
            self.domain = domains[0].name

    def poll(self, shapes=SHAPES):
        results = {}
        try:
            self.discover()
            for label, shape in shapes.items():
                try:
                    results[label] = request_with_auth_retry(
                        report, self.compute, self.tenancy, self.domain, shape
                    )
                except oci.exceptions.ServiceError as error:
                    results[label] = describe(error)
                    if error.status in (401, 403, 429) or error.status >= 500:
                        break
        except WATCH_ERRORS as error:
            results["Oracle connection"] = describe(error)
        print("Milan | " + " | ".join(f"{k}: {v}" for k, v in results.items()), flush=True)
        return results

    def cycle(self):
        results = self.poll()
        opened = []
        problems = []
        for label, state in results.items():
            if state == "AVAILABLE":
                if label not in self.announced:
                    opened.append(label)
            elif state in ("OUT_OF_HOST_CAPACITY", "HARDWARE_NOT_SUPPORTED"):
                self.announced.discard(label)
                if state == "HARDWARE_NOT_SUPPORTED":
                    problems.append(label)
            else:
                problems.append(label)
        if opened and notify("Oracle Milan - capacity reported", ", ".join(opened) +
                             ". Click to check availability and free limits in Oracle."):
            self.announced.update(opened)
        if problems and not self.warned:
            self.warned = notify("Oracle Milan - checks incomplete",
                                 "Run ./scripts/oracle-watch.sh status in Kali for details.")
        if not problems:
            self.warned = False
        return any(s.startswith("HTTP 429") for s in results.values()) or not any(
            s in ("AVAILABLE", "OUT_OF_HOST_CAPACITY") for s in results.values()
        )


def auto_cycle(monitor, launcher):
    """Return None to end monitoring, True for backoff, False for a normal poll."""
    shapes = {label: shape for label, shape in SHAPES.items() if shape in FREE}
    results = monitor.poll(shapes)
    try:
        for label, shape in shapes.items():
            if results.get(label) != "AVAILABLE":
                continue
            print(f"{label} available. Checking Free Tier and resource usage.")
            if launcher.launch(shape):
                notify("Oracle Milan - launch accepted",
                       f"farsight-backend, {label}. Check Instances for provisioning status. "
                       "Auto-launch stopped.", final=True)
                return None
            print(f"{label} filled before launch. No instance created.")
    except WATCH_ERRORS as error:
        print("Auto-launch:", describe(error))
        if MARKER.exists() or isinstance(error, Blocked):
            notify("Oracle Milan - auto-launch stopped",
                   "Check Oracle Instances and watcher status before taking further action.", final=True)
            return None
        results["preflight"] = "ERROR"
    failed = any(state not in ("AVAILABLE", "OUT_OF_HOST_CAPACITY") for state in results.values())
    if failed and not monitor.warned:
        monitor.warned = notify("Oracle Milan - auto-launch delayed",
                                "Checks incomplete. Run ./scripts/oracle-watch.sh status in Kali.")
    if not failed:
        monitor.warned = False
    return failed


def main():
    action = sys.argv[1]
    if action == "test":
        if not notify("Oracle Milan - TEST", "Notification test only. No capacity was checked.", test=True):
            raise SystemExit(1)
        return
    if action == "setup":
        setup()
        return
    if not CONFIG.is_file():
        raise SystemExit("Run ./scripts/oracle-watch.sh setup first.")
    config = read_config()
    monitor = Monitor(config)
    if action in ("plan", "auto"):
        launcher = FreeLauncher(config, monitor, request_with_auth_retry)
        if action == "plan":
            monitor.discover()
            launcher.prepare(FREE[0])
            print("Preflight passed. Milan Free Tier, Ampere 2/12 then 1/6, Ubuntu 24.04 "
                  "Minimal Arm, 50 GB balanced boot volume, public IPv4. No launch requested.")
            return
        print("Auto-launch armed for ONE Milan Ampere VM, 2/12 then 1/6. No AMD.")
    if action == "validate":
        return
    if action == "check":
        results = monitor.poll()
        if not all(s in ("AVAILABLE", "OUT_OF_HOST_CAPACITY") for s in results.values()):
            raise SystemExit(1)
        return
    if action not in ("watch", "auto"):
        raise SystemExit("Unknown command")
    interval = delay = int(sys.argv[2])
    while True:
        backoff = auto_cycle(monitor, launcher) if action == "auto" else monitor.cycle()
        if backoff is None:
            return
        delay = min(delay * 2, max(1800, interval)) if backoff else interval
        if backoff:
            print(f"Retrying in {delay} seconds.")
        time.sleep(delay)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        raise SystemExit(130)
    except Exception as error:
        raise SystemExit(f"Monitor error: {describe(error)}") from error
