# 09 — Monitoring the ETL service

Healthchecks.io receives progress signals from WSL and alerts when they stop. A check running only inside WSL cannot send an alert while WSL is offline.

## Phase B — Set up the ETL heartbeat

1. Create a check on Healthchecks.io, for example `tiki-etl-wsl`. Select a **Simple** schedule and set **Period = 5 minutes** and **Grace Time = 10 minutes**.
2. In the project's **Integrations** page, configure email or Telegram and enable the integration on the ETL check. Verify that the check shows the integration as enabled. [Configuring notifications](https://healthchecks.io/docs/configuring_notifications/)
3. Copy the check's base Ping URL into the project root's `.env`. Keep the URL private and use a separate check for each WSL machine. [Ping URLs](https://healthchecks.io/docs/#concepts)

```dotenv
HEARTBEAT_URL=https://hc-ping.com/REPLACE_WITH_YOUR_ETL_CHECK_UUID
```

Use the base URL with no `/start`, `/fail` or `/log` suffix. A blank value disables the heartbeat. With the default security cooldown, two waits take about four minutes in total. If the run spends more than 15 minutes between durable checkpoints under normal conditions, increase the check's timing to fit your workload.

Run these commands from the project root in Ubuntu WSL. For a new machine, complete [service setup](06-service-setup.md) first. For an existing service, apply the [updated unit](06-service-setup.md#part-c--install-or-update-the-systemd-unit) if needed.

```bash
.venv/bin/python -m unittest discover -s tests -v
sudo systemctl restart de-project-2-etl.service
sudo journalctl -u de-project-2-etl.service -f -o cat
```

On the Healthchecks.io dashboard, look for a ping with a body like `next_index=50/49000` after a checkpoint is saved. Progress pings are sent at most once per minute. A completed input sends `completed` as its final ping. Pause the check on Healthchecks.io after an intentional long stop or final completion to avoid overdue alerts. Resume monitoring when you start a new run.

### What produces an alert

| Situation | How it is detected |
|---|---|
| WSL or Windows shuts down, or loses Internet | Heartbeat goes overdue |
| Python dies and systemd cannot restart it, for example if the venv is broken | Heartbeat goes overdue |
| Process is alive but its checkpoint stops advancing | Heartbeat goes overdue |
| BytePlus blocks access after the configured retries | `/fail` on exit `69`, with the saved cursor |
| Configuration or checkpoint error | `/fail` on exit `78` if the heartbeat URL is usable |

The pipeline sends no progress pings during security cooldown and no terminal ping for an offline retry, Ctrl+C, SIGTERM or a rejected second instance. HTTP failures are logged as `Heartbeat warning` and keep the original pipeline exit code.

### Verify an overdue alert on WSL

1. Wait for a progress ping on a run with work remaining and note its timestamp. Keep the dashboard check active.
2. Run `sudo systemctl stop de-project-2-etl.service`. Confirm `ActiveState=inactive` and `Result=success` with `systemctl show -p ActiveState -p Result de-project-2-etl.service`.
3. Expect the check to be **Late** after 5 minutes and **Down** about 15 minutes after the **last successful ping**. Confirm the email or Telegram notification arrives. [Period and grace time](https://healthchecks.io/docs/#concepts)
4. Run `sudo systemctl start de-project-2-etl.service` and confirm that the next progress ping brings the check back to **Up**.

If the dashboard has no pings, use `sudo journalctl -u de-project-2-etl.service -n 50 --no-pager` to confirm the service is using the intended checkout, has saved a checkpoint, and has no `Heartbeat warning` lines. Check the ping URL and HTTPS connectivity from WSL if warning lines appear.

## Phase C — Set up the disk timer

Enable the timer after the ETL check is receiving progress pings and the overdue-alert test above passes. The disk check monitors free space on the filesystem holding the project and acts as a second signal that WSL is alive.

1. Create a **separate** check on Healthchecks.io, for example `tiki-etl-wsl-disk`. Use a **Simple** schedule with **Period = 15 minutes** and **Grace Time = 15 minutes**. Enable the email or Telegram integration on this check too.
2. Add its own base Ping URL to your existing `.env`. Keep `HEARTBEAT_URL` pointing at the ETL check.

```dotenv
DISK_HEARTBEAT_URL=https://hc-ping.com/REPLACE_WITH_YOUR_DISK_CHECK_UUID
```

3. From the project root, preview all three units, then install them and start the disk timer.

```bash
bash scripts/install_service.sh --dry-run --with-disk-check
bash scripts/install_service.sh --with-disk-check
sudo systemctl start de-project-2-disk.timer
systemctl list-timers --all de-project-2-disk.timer
```

The installer enables the timer for WSL boot. Starting a timer after WSL has been up for more than five minutes may trigger its first check immediately. After the first run, expect a check about every ten minutes while WSL is running. The service's default threshold is **1,024 MiB** free. A check below that threshold sends `/fail` and exits `2`. A passing check sends a success ping and exits `0`. When `DISK_HEARTBEAT_URL` is blank, the check prints the same result locally to the journal with the same exit status.

### Verify the timer and the low-space alert

Check the next scheduled run and watch the disk service journal. Expect a `Disk space OK` line and an event on the **disk** dashboard check. Check again after about ten minutes to confirm that the timer is repeating.

```bash
systemctl list-timers --all de-project-2-disk.timer
sudo journalctl -u de-project-2-disk.service -n 20 --no-pager
```

To test the failure path without filling the disk, temporarily use a threshold higher than the current free space for one manual run. This sends a real alert to the disk check's enabled integrations.

```bash
disk_test_min=$(.venv/bin/python -c 'import shutil; print(shutil.disk_usage(".").free // (1024**2) + 1024)')
.venv/bin/python -m scripts.check_disk --min-free-mib "$disk_test_min"
echo "$?"  # Expected: 2
```

Confirm the dashboard receives `/fail` with the free space in MiB, then run the normal check to restore the check to **Up** if at least 1,024 MiB is available.

```bash
.venv/bin/python -m scripts.check_disk
```

To disable scheduled checks, run `sudo systemctl disable --now de-project-2-disk.timer`. Pause the disk check on the dashboard as well if you intend to stop receiving overdue alerts. The ETL service and its progress check operate independently.
