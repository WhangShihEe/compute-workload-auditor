#!/usr/bin/env bash
# Integration check, run as root on a machine that has had the controller and
# submit roles applied: a researcher without sudo submits a hello-world batch
# job and sees its output, and the hooks later tickets rely on are in place.
#
#   sudo tests/integration/hello_world.sh
set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
RESEARCHER_USER=${RESEARCHER_USER:-researcher}
fails=0

check() {
    local name=$1
    shift
    if "$@"; then
        echo "ok   - $name"
    else
        echo "FAIL - $name"
        fails=$((fails + 1))
    fi
}

researcher_has_no_sudo() {
    ! sudo -u "$RESEARCHER_USER" sudo -n true 2>/dev/null
}

# config KEY : the running controller's value for a slurm.conf parameter.
config() {
    awk -v key="$1" '$1 == key {print $3}' <<<"$slurm_config"
}

job_submit_hook_enabled() {
    [ "$(config JobSubmitPlugins)" = lua ] && [ -s /etc/slurm/job_submit.lua ]
}

# GPU compute nodes in the VPC fetch the config from the controller and
# register as dynamic nodes into the (still empty) gpu partition.
gpu_nodes_can_join() {
    local partitions
    partitions=$(sinfo -h -o '%R')
    [[ "$(config SlurmctldParameters)" == *enable_configless* ]] &&
        [ "$(config GresTypes)" = gpu ] &&
        [ "$(config MaxNodeCount)" -gt 1 ] &&
        grep -qx gpu <<<"$partitions"
}

slurm_config=$(scontrol show config)

# The researcher seals and submits with one command. The job must be held
# until a gatekeeper pass, here in unaudited mode, releases it.
hello_world_runs() {
    local home job out state log
    home=$(getent passwd "$RESEARCHER_USER" | cut -d: -f6)
    install -d -o "$RESEARCHER_USER" "$home/hello-world"
    install -o "$RESEARCHER_USER" -m 0644 "$here/hello-world.sbatch" "$home/hello-world/job.sbatch"
    job=$(sudo -u "$RESEARCHER_USER" -H cwa-submit "$home/hello-world") || return 1
    sleep 3
    state=$(squeue -h -j "$job" -o '%T %Q')
    [ "$state" = "PENDING 0" ] || { echo "     job $job is '$state', expected held (PENDING 0)"; return 1; }
    cwa-gatekeeper --unaudited
    for _ in $(seq 60); do
        [ -n "$(squeue -h -j "$job" 2>/dev/null)" ] || break
        sleep 1
    done
    log=$(grep -l "\"job_id\":$job\b" /var/lib/cwa/events/*.jsonl)
    [ "$(grep -o '"event":"[a-z_]*"' "$log" | tr '\n' ' ')" = '"event":"sealed" "event":"held" "event":"released" ' ] ||
        { echo "     unexpected event log $log: $(cat "$log")"; return 1; }
    out="$home/hello-world/hello-world-$job.out"
    echo "     job $job output: $(sudo -u "$RESEARCHER_USER" cat "$out")"
    sudo -u "$RESEARCHER_USER" grep -q "^hello world from .* as $RESEARCHER_USER\$" "$out"
}

# job_submit turns away a job that was not sealed, and says why.
unsealed_job_is_rejected() {
    local out
    if out=$(sudo -u "$RESEARCHER_USER" -H sbatch --chdir=/tmp --wrap true 2>&1); then
        echo "     an unsealed job was accepted: $out"
        return 1
    fi
    grep -q "carries no bundle digest" <<<"$out" || { echo "     unclear rejection: $out"; return 1; }
    out=$(sudo -u "$RESEARCHER_USER" -H sbatch --chdir=/tmp --wrap true \
        --comment="bundle=sha256:$(printf '0%.0s' $(seq 64))" 2>&1) && return 1
    grep -q "is not in the bundle store" <<<"$out" || { echo "     unclear rejection: $out"; return 1; }
}

check "researcher account has no sudo" researcher_has_no_sudo
check "job_submit plugin hook is enabled" job_submit_hook_enabled
check "configuration lets GPU compute nodes join" gpu_nodes_can_join
check "a job without a valid bundle digest is rejected at submission" unsealed_job_is_rejected
check "researcher's sealed hello-world job is held, released by the gatekeeper in unaudited mode, and runs" hello_world_runs

[ "$fails" -eq 0 ] || { echo "$fails check(s) failed"; exit 1; }
echo "all checks passed"
