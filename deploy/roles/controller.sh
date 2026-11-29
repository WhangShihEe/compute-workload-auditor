#!/usr/bin/env bash
# Controller role (ADR-0001): slurmctld with the job_submit hook enabled, plus
# a slurmd so the controller is also a CPU compute node (ADR-0003).
# Idempotent: rerun it any time, including after the VM is resumed.
#
#   sudo deploy/roles/controller.sh
set -euo pipefail

ROLE=controller
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# shellcheck source=deploy/roles/lib/slurm.sh
. "$here/lib/slurm.sh"

require_root

apt_install munge slurmctld slurmd slurm-client

plugin=$(find /usr/lib -path '*slurm*' -name job_submit_lua.so -print -quit)
[ -n "$plugin" ] || die "job_submit_lua.so not found: this Slurm build has no Lua job_submit plugin"

CONTROLLER_HOST=${CONTROLLER_HOST:-$(hostname -s)}
CONTROLLER_ADDR=${CONTROLLER_ADDR:-$(private_ip)}
NODE_CPUS=${NODE_CPUS:-$(nproc)}
NODE_MEMORY_MB=${NODE_MEMORY_MB:-$(node_memory_mb)}

install -d -o slurm -g slurm -m 0755 /var/lib/slurm/slurmctld /var/log/slurm
install -d -o root -g root -m 0755 /var/lib/slurm/slurmd "$SLURM_CONF_DIR"

install_file "$SLURM_CONF_DIR/slurm.conf" 0644 root:root < <(render_slurm_conf)
install_file "$SLURM_CONF_DIR/job_submit.lua" 0644 root:root <"$here/../slurm/job_submit.lua"

# The bundle store and the event logs (ADR-0007). Researchers seal into the
# store with cwa-submit; the sticky bit stops them replacing each other's
# bundles, and nothing more is enforced (ADR-0013). The event log directory
# has no sticky bit: the researcher's cwa-submit starts each log and root's
# gatekeeper appends to it, which the kernel (fs.protected_regular) refuses
# in a sticky world-writable directory.
install -d -m 1777 /var/lib/cwa/bundles
install -d -m 0777 /var/lib/cwa/events
install_file /usr/local/bin/cwa-submit 0755 root:root <"$here/../bin/cwa-submit"

# The gatekeeper (ADR-0004). Only installed here: nothing runs it on a timer
# yet, so a held job waits until root runs a pass.
install -d -m 0700 /var/lib/cwa/audits
install_file /usr/local/bin/cwa-gatekeeper 0755 root:root <"$here/../bin/cwa-gatekeeper"

# The munge package generates /etc/munge/munge.key on install. Compute nodes
# joining later need a copy of this key.
[ -s /etc/munge/munge.key ] || die "/etc/munge/munge.key missing"
systemctl enable --quiet munge
systemctl is-active --quiet munge || systemctl restart munge

ensure_service slurmctld
controller_up() { [[ "$(scontrol ping 2>/dev/null || true)" == *"is UP"* ]]; }
for _ in $(seq 30); do
    controller_up && break
    sleep 1
done
controller_up || die "slurmctld did not come up; see /var/log/slurm/slurmctld.log"
ensure_service slurmd

for _ in $(seq 30); do
    state=$(sinfo -h -n "$CPU_NODE_NAME" -o '%T' 2>/dev/null || true)
    state=${state%%$'\n'*}
    case "$state" in idle | mixed | allocated) break ;; esac
    sleep 1
done
case "${state:-}" in
    idle | mixed | allocated) ;;
    *) die "CPU compute node $CPU_NODE_NAME is '${state:-unknown}', expected idle; see /var/log/slurm/slurmd.log" ;;
esac

if [ "$CHANGED" -eq 1 ]; then
    log "configured: controller $CONTROLLER_HOST ($CONTROLLER_ADDR), CPU compute node $CPU_NODE_NAME"
else
    log "unchanged: already configured"
fi
