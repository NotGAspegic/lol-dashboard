# Oracle Milan capacity monitor

Run from the root of lol-dashboard in Kali WSL. This is separate from the dashboard, collector and Neon. It needs Python 3 with venv, a systemd user session and Windows PowerShell via WSL interop.

## First use

1. Run `./scripts/oracle-watch.sh setup`. It installs the OCI SDK in a separate virtual environment if needed. The wizard generates a dedicated API signing key under `~/.oci`. Keep the private file `farsight-api.pem` on your computer.
2. In [Oracle Cloud](https://cloud.oracle.com/), open your profile, User settings, Tokens and keys, API keys, Add API key, then Paste public key. Paste the complete public block from Kali, including the BEGIN and END lines. This is separate from the SSH key for the VM.
3. Click Add. Copy the Configuration File Preview into the waiting **Kali terminal**, through the key_file line, then press Enter. The wizard verifies the fingerprint and writes `~/.oci/farsight-config`. It leaves your standard OCI config alone.
4. Run `./scripts/oracle-watch.sh test` to try an alert. If Windows banners are disabled, the test pop-up closes after eight seconds. Real fallback pop-ups wait for dismissal.
5. Run `./scripts/oracle-watch.sh start`. This checks immediately and every five minutes. Use `./scripts/oracle-watch.sh status` to see the service state and recent results.

## Controls

| Command after `./scripts/oracle-watch.sh` | Action |
| --- | --- |
| `check` | Print one live check without alerts |
| `start 120` | Start alerts only, every two minutes. Stop first to change mode or interval |
| `plan` | Test the free launch checks without creating anything |
| `auto 60` | Arm one automatic Ampere launch, polling every minute |
| `logs` | Follow the log. Ctrl+C leaves monitoring active |
| `stop` | Stop polling |
| `status` | Show whether the service is active and the last few log entries |

Keep the laptop awake and WSL running. A minimized Kali terminal is fine. After restarting WSL or Windows, use `start` for alerts only or `auto 60` to rearm automatic creation.

## Automatic creation

Only `auto` can request a VM. It targets one `farsight-backend` Ampere A1 in Milan. The order is 2 OCPUs with 12 GB, then 1 OCPU with 6 GB. AMD is excluded. It uses Oracle's Ubuntu 24.04 Minimal Arm image, one 50 GB balanced boot volume, a public IPv4 address on the existing Farsight public subnet and the public key in `~/.ssh/farsight-oracle.pub`. SSH is the only permitted TCP ingress. It does not install or deploy the dashboard.

Before launching it checks the subscription, home region, tenancy inventory, available free storage, reported monthly compute usage, shape billing type and network. Missing information blocks creation. The [Free Tier account](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier.htm) is the billing safeguard. There is no per-request euro price cap. Usage reports can lag. Do not upgrade or provision other resources concurrently. Stop the watcher before making those changes.

The watcher records a local lock in `~/.oci/farsight-launch` before sending the request. An accepted launch or an uncertain result stops further attempts, including after a restart. A definite capacity rejection allows another attempt. Check [Milan Instances](https://cloud.oracle.com/compute/instances?region=eu-milan-1) and the logs if the lock is present. A launch acknowledgement does not guarantee successful provisioning. Stopping the watcher cannot cancel a sent request or delete a VM.

## Interpreting results

The monitor requests [capacity reports](https://docs.oracle.com/en-us/iaas/tools/oci-cli/latest/oci_cli_docs/cmdref/compute/compute-capacity-report/create.html) in eu-milan-1, without selecting a fault domain. It checks Ampere A1 Flex with 2 OCPUs and 12 GB, A1 with 1 OCPU and 6 GB, and AMD E2.1.Micro. It alerts on initial availability and when a previously unavailable option opens again.

An AVAILABLE result is a snapshot. The default `start` mode only notifies you. Check your [Always Free limits](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm) before launching manually.

- OUT_OF_HOST_CAPACITY means to wait for another check.
- HARDWARE_NOT_SUPPORTED or UNKNOWN means the API cannot confirm that shape. Other shapes are still checked.
- HTTP 401 on capacity checks is retried after 2, 5 and 10 seconds before alerting. If it persists, verify the signing key, profile and system clock. For 403 or 404, verify access to list availability domains and create compute capacity reports in the root compartment. Auto mode also requires resource, usage and subscription reads and launch permissions. API keys inherit the user's permissions.
- HTTP 429 or complete failures trigger slower retries. Errors never count as availability.

Offline tests run with `cd scripts/oracle && .venv/bin/python -m unittest -v test_watch test_free_vm`.
