# 06 — ETL service setup: WSL Ubuntu + systemd + Windows

This describes a **new installation** and also how to inspect an **already configured** installation.

The installer uses `de-project-2-etl.service`, the unit name on the current machine. For an existing installation, review the current unit before applying an update. See the [installer explanation](07-install-service-script.md).

## Part A — Prepare the project on Ubuntu WSL

1. Verify WSL Ubuntu is running and the project contains `main.py`, `app/`, `data/product_ids.csv` and `scripts/install_service.sh`.
2. Ensure Python and cURL are available, and create the project's virtual environment.
3. Install Python requirements and prepare local environment configuration.

```bash
cd /path/to/de-project-2
python3 --version
curl --version
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env   # Only for a fresh setup; keep any existing .env
.venv/bin/python -m unittest discover -s tests -v
```

Verify `BATCH_SIZE`, `CSV_FILE` and `REQUEST_DELAY` before starting a new or resumed run. A saved checkpoint is bound to its input CSV order and batch size.

## Part B — Ensure `systemd` is PID 1

```bash
ps -p 1 -o comm=
```

If it prints `systemd`, continue. If not, edit `/etc/wsl.conf` in Ubuntu:

```ini
[boot]
systemd=true
```

Do not remove unrelated sections already in `wsl.conf`. In **Windows PowerShell**, run `wsl --shutdown`; reopen Ubuntu and verify PID 1 again. The shutdown stops WSL applications; plan this for a maintenance window.

Reference: https://learn.microsoft.com/en-us/windows/wsl/systemd

## Part C — Install or update the systemd unit

```bash
# Show what the script would install, without touching systemd
bash scripts/install_service.sh --dry-run

# Install the unit and enable it for WSL startup
bash scripts/install_service.sh

sudo systemctl start de-project-2-etl.service
sudo systemctl status de-project-2-etl.service --no-pager
sudo journalctl -u de-project-2-etl.service -f -o cat
```

`install_service.sh` **installs and enables**, but does **not** start the ETL. Review its unit definition before installing: `ExecStart` must point to your actual `.venv/bin/python` and `main.py`.

For an **existing installation**, review the current unit and compare it with the dry-run output. Check for `RestartPreventExitStatus=69 78` and `SuccessExitStatus=143` in the update.

```bash
sudo systemctl cat de-project-2-etl.service
bash scripts/install_service.sh --dry-run
```

During maintenance, install the updated unit and restart the service. The installer runs `sudo systemctl daemon-reload`.

```bash
bash scripts/install_service.sh
sudo systemctl restart de-project-2-etl.service
sudo systemctl status de-project-2-etl.service --no-pager
```

## Part D — How auto-restart works

The script creates a unit with:

```ini
[Service]
Type=simple
ExecStart=/absolute/path/to/.venv/bin/python -u /absolute/path/to/main.py
Restart=on-failure
RestartSec=300
RestartPreventExitStatus=69 78
SuccessExitStatus=143
KillSignal=SIGTERM
TimeoutStopSec=60
```

The actual unit also configures user, working directory, environment and file permissions. The systemd behavior depends on **process exit status**:

| Outcome | Python status | Auto-restart? |
|---|---:|---|
| All IDs processed; normal finish | `0` | No |
| Intentional Ctrl+C | `0` | No |
| Persistent BytePlus access challenge | `69` | No, prevented explicitly |
| Network/server retries exhausted | `75` | Yes, after 300 seconds |
| Fatal configuration/checkpoint error; another instance | `78` | No, prevented explicitly |
| SIGTERM, including `systemctl stop` | `143` | No, treated as a clean exit |
| SIGKILL / crash | signal / nonzero | Yes, after 300 seconds |

On restart, the pipeline reads the checkpoint and current `.partial.json` files. Service restart does not erase them.

## Part E — Start WSL after Windows logon

An enabled `systemd` unit starts when its **Ubuntu WSL distribution** starts; Windows does not guarantee that the distribution will remain running on its own. On the current Windows setup, a Task Scheduler task called **`Tiki ETL Auto Start`** starts WSL at logon:

1. In **Windows PowerShell**, check `wsl -l -v` (the distribution name is `Ubuntu`).
2. Open **Task Scheduler** → **Task Scheduler Library** → **Create Task**.
3. **General:** task name `Tiki ETL Auto Start`, choose your Windows account; `Run only when user is logged on` is a straightforward choice.
4. **Triggers:** `At log on`, `Enabled`.
5. **Actions:** `Start a program`; program `C:\Windows\System32\wsl.exe`, arguments:

   ```text
   -d Ubuntu --exec /usr/bin/sleep infinity
   ```

6. **Settings:** do not stop the task merely after 3 days; do not launch a new instance while one is running.
7. **Conditions:** review battery/AC restrictions appropriate to your device; optionally disable the rule that stops when switching to battery.
8. Save and choose **Run** to verify the task launches. Check the Ubuntu service separately with `systemctl status`.

The `sleep infinity` command **keeps a WSL session alive**; it does *not* run `main.py`. `systemd` runs the ETL unit. Running the task successfully does not by itself prove the logon trigger or a reboot will succeed.

**Limitations:** No requests run while Windows is shut down or asleep. The task begins at **user logon**, not before. On startup, the Python ETL resumes from the last valid checkpoint. Service uptime depends on WSL/Windows power and session settings.

## Part F — Verify without disturbing a live collection

```bash
sudo systemctl is-enabled de-project-2-etl.service
sudo systemctl show de-project-2-etl.service -p ActiveState -p MainPID -p Restart -p RestartUSec
sudo journalctl -u de-project-2-etl.service -n 30 --no-pager
```

The project has previously verified auto-restart after a forced process kill and resume from checkpoint on its WSL machine. Repeating a forced-kill test during a multi-day real ETL run is not necessary and can require re-fetching recent IDs.

During maintenance, stop an active service and check that `ActiveState=inactive` and `Result=success`.

```bash
sudo systemctl stop de-project-2-etl.service
systemctl show -p ActiveState -p Result de-project-2-etl.service
```

Start the service again to resume from the checkpoint and follow the journal.

```bash
sudo systemctl start de-project-2-etl.service
sudo journalctl -u de-project-2-etl.service -f -o cat
```

## Keep logs across reboots (Giữ log qua reboot)

In `/etc/systemd/journald.conf`, set these options in the `[Journal]` section.

```ini
[Journal]
Storage=persistent
SystemMaxUse=200M
```

Apply the settings with `sudo systemctl restart systemd-journald`.
