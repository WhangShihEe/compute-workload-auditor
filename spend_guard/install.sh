#!/usr/bin/env bash
# Install the spend guard on a CPU VM: the script as /usr/local/bin/spend-guard
# and a systemd timer that runs `spend-guard tick` every minute.
# Re-run after changing spend_guard.py. Needs sudo, python3 and the jl CLI.
#
#   spend_guard/install.sh
#
# Optional environment:
#   SPEND_GUARD_USER      user the guard runs as (default: you). Its SSH key must
#                         reach the GPU machines; its home holds the state.
#   SPEND_GUARD_ENV_FILE  file with JL_API_KEY=... (default: the repo's .env on dev-machine)
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
user=${SPEND_GUARD_USER:-$(id -un)}
env_file=${SPEND_GUARD_ENV_FILE:-/home/ubuntu/compute-workload-auditor/.env}
jl_dir=$(dirname "$(command -v jl)")

[ -r "$env_file" ] || { echo "env file $env_file not readable" >&2; exit 1; }

sudo install -m 0755 "$here/spend_guard.py" /usr/local/bin/spend-guard

sudo tee /etc/systemd/system/spend-guard.service >/dev/null <<EOF
[Unit]
Description=Spend guard: pause idle GPU machines, enforce the run's spend cap

[Service]
Type=oneshot
User=$user
Environment=PATH=$jl_dir:/usr/local/bin:/usr/bin:/bin
EnvironmentFile=$env_file
# Optional overrides, e.g. SPEND_GUARD_IDLE_MINUTES=30
EnvironmentFile=-/etc/spend-guard.conf
ExecStart=/usr/local/bin/spend-guard tick
TimeoutStartSec=600
EOF

sudo tee /etc/systemd/system/spend-guard.timer >/dev/null <<EOF
[Unit]
Description=Run the spend guard every minute

[Timer]
OnCalendar=minutely
AccuracySec=5s

[Install]
WantedBy=timers.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now spend-guard.timer
systemctl list-timers spend-guard.timer --no-pager
