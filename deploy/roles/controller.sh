#!/usr/bin/env bash
# Controller role (ADR-0001): slurmctld with the job_submit hook enabled, a
# slurmd so the controller is also a CPU compute node (ADR-0003), and the
# gatekeeper with the stub auditor stack it audits with (ADR-0004, ADR-0005).
# Idempotent: rerun it any time, including after the VM is resumed.
#
#   sudo deploy/roles/controller.sh
set -euo pipefail

ROLE=controller
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# shellcheck source=deploy/roles/lib/slurm.sh
. "$here/lib/slurm.sh"

require_root

# python3: cwa-submit and the gatekeeper read and write JSON with it.
apt_install munge slurmctld slurmd slurm-client python3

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
# Only the two files above are a reason to restart the Slurm daemons.
slurm_changed=$CHANGED

# The bundle store and the event logs (ADR-0007). Researchers seal into the
# store with cwa-submit; the sticky bit stops them replacing each other's
# bundles, and nothing more is enforced (ADR-0013). The event log directory
# has no sticky bit: the researcher's cwa-submit starts each log and root's
# gatekeeper appends to it, which the kernel (fs.protected_regular) refuses
# in a sticky world-writable directory.
install -d -m 1777 /var/lib/cwa/bundles
install -d -m 0777 /var/lib/cwa/events
install_file /usr/local/bin/cwa-submit 0755 root:root <"$here/../bin/cwa-submit"

# What a released job runs: cwa-job unpacks the bundle into a read-only
# snapshot here, as the researcher, and runs the batch script from it.
install -d -m 1777 /var/lib/cwa/snapshots
install_file /usr/local/bin/cwa-job 0755 root:root <"$here/../bin/cwa-job"

# The stub auditor Compose stack (ADR-0005) and the adapter the gatekeeper
# reaches it through. It needs docker with the compose plugin, which a Jarvis
# Labs VM already has. The image is pulled now so that an audit never waits
# for it.
stub="$here/../../auditor/stub"
[ -f "$stub/compose.yaml" ] || die "auditor/stub is missing next to deploy/: copy it along (deploy/apply.sh does)"
docker compose version >/dev/null 2>&1 || apt_install docker.io docker-compose-v2
systemctl enable --quiet docker
systemctl is-active --quiet docker || systemctl start docker
install_file /opt/cwa/auditor-stub/compose.yaml 0644 root:root <"$stub/compose.yaml"
install_file /opt/cwa/auditor-stub/stub_auditor.py 0644 root:root <"$stub/stub_auditor.py"
install_file /usr/local/bin/cwa-audit-stub 0755 root:root <"$here/../bin/cwa-audit-stub"
stub_image=$(awk '$1 == "image:" {print $2}' "$stub/compose.yaml")
if ! docker image inspect "$stub_image" >/dev/null 2>&1; then
    log "pulling $stub_image"
    docker pull -q "$stub_image" >/dev/null
fi

# GPU compute nodes run cwa-job too: they mount the bundle store (to read) and
# the event log directory (to append to) from here.
nfs_export cwa-controller /var/lib/cwa/bundles:ro /var/lib/cwa/events:rw,async

# The policy auditor (ADR-0012): outside the sealed stack, on the controller,
# reaching the model on Auditor enclave over SSH. The gatekeeper uses it only
# when CWA_POLICY_CMD is set (docs/policy-auditor.md).
# It is installed in /usr/local/lib/cwa-policy with its policies/ and prompts/
# and the special-token module, and run through a link in /usr/local/bin.
policy="$here/../../auditor/policy"
tokens="$here/../../auditor/description_auditor/special_tokens.py"
if [ ! -f "$policy/policy_auditor.py" ] || [ ! -f "$tokens" ]; then
    die "auditor/policy or special_tokens.py is missing next to deploy/: copy them along (deploy/apply.sh does)"
fi
command -v ssh >/dev/null || apt_install openssh-client
policy_lib=/usr/local/lib/cwa-policy
install_file "$policy_lib/policy_auditor.py" 0755 root:root <"$policy/policy_auditor.py"
install_file "$policy_lib/special_tokens.py" 0644 root:root <"$tokens"
for f in "$policy"/policies/*.md "$policy"/prompts/*/*.md; do
    install_file "$policy_lib/${f#"$policy"/}" 0644 root:root <"$f"
done
[ "$(readlink /usr/local/bin/cwa-policy-auditor 2>/dev/null)" = "$policy_lib/policy_auditor.py" ] || {
    ln -sfn "$policy_lib/policy_auditor.py" /usr/local/bin/cwa-policy-auditor
    log "linked /usr/local/bin/cwa-policy-auditor"
}

# The gatekeeper (ADR-0004): its working directory for audits, and the audit
# traces, which are confidential and so readable by root only (ADR-0014).
install -d -m 0700 /var/lib/cwa/audits /var/lib/cwa/traces
install_file /usr/local/bin/cwa-gatekeeper 0755 root:root <"$here/../bin/cwa-gatekeeper"
# The audit plan the gatekeeper hands to the description auditor, and the
# adapter to the real auditor stack on `Auditor enclave`
# (docs/description-auditor.md). The stub stays the default CWA_AUDITOR_CMD.
install_file /etc/cwa/plan.yaml 0644 root:root <"$here/../plan.yaml"
install_file /usr/local/bin/cwa-audit-enclave 0755 root:root <"$here/../bin/cwa-audit-enclave"
command -v ssh >/dev/null 2>&1 || apt_install openssh-client
install_file /etc/cwa/gatekeeper.env 0644 root:root <"$here/../systemd/gatekeeper.env"

# The munge package generates /etc/munge/munge.key on install. Compute nodes
# joining later need a copy of this key.
[ -s /etc/munge/munge.key ] || die "/etc/munge/munge.key missing"
systemctl enable --quiet munge
systemctl is-active --quiet munge || systemctl restart munge

any_changed=$CHANGED
CHANGED=$slurm_changed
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

# The gatekeeper runs as a timer: a pass every few seconds picks up held jobs.
CHANGED=0
for unit in cwa-gatekeeper.service cwa-gatekeeper.timer; do
    install_file "/etc/systemd/system/$unit" 0644 root:root <"$here/../systemd/$unit"
done
if [ "$CHANGED" -eq 1 ]; then
    systemctl daemon-reload
    log "restarting cwa-gatekeeper.timer"
    systemctl restart cwa-gatekeeper.timer
fi
systemctl enable --quiet cwa-gatekeeper.timer
systemctl is-active --quiet cwa-gatekeeper.timer || systemctl start cwa-gatekeeper.timer
CHANGED=$((CHANGED | any_changed))

if [ "$CHANGED" -eq 1 ]; then
    log "configured: controller $CONTROLLER_HOST ($CONTROLLER_ADDR), CPU compute node $CPU_NODE_NAME"
else
    log "unchanged: already configured"
fi
