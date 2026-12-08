#!/usr/bin/env bash
# Install systemd units for the current WSL Ubuntu user.
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
PROJECT_DIR="$(cd -- "$SCRIPT_DIR/.." && pwd -P)"
PYTHON_PATH="$PROJECT_DIR/.venv/bin/python"
CURRENT_USER="$(id -un)"
SERVICE_NAME="de-project-2-etl.service"
DISK_SERVICE="de-project-2-disk.service"
DISK_TIMER="de-project-2-disk.timer"
DRY_RUN=false
WITH_DISK_CHECK=false

for option in "$@"; do
    case "$option" in
        --dry-run) DRY_RUN=true ;;
        --with-disk-check) WITH_DISK_CHECK=true ;;
        *)
            echo "Usage: $0 [--dry-run] [--with-disk-check]" >&2
            exit 2
            ;;
    esac
done

if ! "$DRY_RUN" && [[ "$EUID" -eq 0 ]]; then
    echo "Run as your normal Linux user (script will use sudo when needed)." >&2
    exit 1
fi
if [[ ! -x "$PYTHON_PATH" || ! -f "$PROJECT_DIR/main.py" ]]; then
    echo "Missing .venv/bin/python or main.py in: $PROJECT_DIR" >&2
    exit 1
fi
if [[ "$PROJECT_DIR" == *' '* ]]; then
    echo "This installer expects a project path without spaces." >&2
    exit 1
fi
if ! "$DRY_RUN" && [[ "$(ps -p 1 -o comm= | tr -d '[:space:]')" != "systemd" ]]; then
    echo "systemd is not PID 1. Enable it in /etc/wsl.conf and restart WSL first." >&2
    exit 1
fi

UNIT_CONTENT=$(cat <<EOF
[Unit]
Description=Tiki product ETL pipeline
Wants=network-online.target
After=network-online.target
StartLimitIntervalSec=0

[Service]
Type=simple
User=$CURRENT_USER
WorkingDirectory=$PROJECT_DIR
ExecStart=$PYTHON_PATH -u $PROJECT_DIR/main.py
Restart=on-failure
RestartSec=300
RestartPreventExitStatus=69 78
SuccessExitStatus=143
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=strict
ReadWritePaths=$PROJECT_DIR
TimeoutStopSec=60
KillSignal=SIGTERM
Environment=PYTHONUNBUFFERED=1
UMask=0077

[Install]
WantedBy=multi-user.target
EOF
)

if "$WITH_DISK_CHECK"; then
    DISK_SERVICE_CONTENT=$(cat <<EOF
[Unit]
Description=Check ETL project disk space
Wants=network-online.target
After=network-online.target

[Service]
Type=oneshot
User=$CURRENT_USER
WorkingDirectory=$PROJECT_DIR
ExecStart=$PYTHON_PATH -B -m scripts.check_disk
TimeoutStartSec=15
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=strict
UMask=0077
EOF
    )
    DISK_TIMER_CONTENT=$(cat <<EOF
[Unit]
Description=Run ETL project disk check periodically

[Timer]
OnBootSec=5min
OnUnitActiveSec=10min
Persistent=true

[Install]
WantedBy=timers.target
EOF
    )
fi

if "$DRY_RUN"; then
    if "$WITH_DISK_CHECK"; then
        printf '# %s\n%s\n\n' "$SERVICE_NAME" "$UNIT_CONTENT" \
            "$DISK_SERVICE" "$DISK_SERVICE_CONTENT" "$DISK_TIMER" "$DISK_TIMER_CONTENT"
    else
        printf '%s\n' "$UNIT_CONTENT"
    fi
    exit 0
fi

# Do not start a second copy if the pipeline is already running manually.
if pgrep -u "$CURRENT_USER" -f "[p]ython.*$PROJECT_DIR/main.py" >/dev/null; then
    echo "A manual pipeline process seems active. Stop it before starting the service." >&2
fi
UNIT_PATH="/etc/systemd/system/$SERVICE_NAME"
if [[ -e "$UNIT_PATH" ]]; then
    echo "Updating $SERVICE_NAME. Applying an update requires sudo systemctl daemon-reload (run by this installer) and a manual sudo systemctl restart $SERVICE_NAME."
fi
printf '%s\n' "$UNIT_CONTENT" | sudo tee "$UNIT_PATH" >/dev/null
if "$WITH_DISK_CHECK"; then
    printf '%s\n' "$DISK_SERVICE_CONTENT" | sudo tee "/etc/systemd/system/$DISK_SERVICE" >/dev/null
    printf '%s\n' "$DISK_TIMER_CONTENT" | sudo tee "/etc/systemd/system/$DISK_TIMER" >/dev/null
fi
sudo systemctl daemon-reload
sudo systemctl enable "$SERVICE_NAME"
echo "Installed and enabled $SERVICE_NAME."
echo "To start: sudo systemctl start $SERVICE_NAME"
echo "To view logs: journalctl -u $SERVICE_NAME -f -o cat"
if "$WITH_DISK_CHECK"; then
    sudo systemctl enable "$DISK_TIMER"
    echo "Installed $DISK_SERVICE and enabled $DISK_TIMER."
    echo "To start the timer: sudo systemctl start $DISK_TIMER"
fi
