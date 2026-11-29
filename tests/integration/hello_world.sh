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

hello_world_runs() {
    local home job out
    home=$(getent passwd "$RESEARCHER_USER" | cut -d: -f6)
    install -o "$RESEARCHER_USER" -m 0644 "$here/hello-world.sbatch" "$home/hello-world.sbatch"
    job=$(sudo -u "$RESEARCHER_USER" -H bash -c 'cd ~ && sbatch --parsable --wait hello-world.sbatch') || return 1
    out="$home/hello-world-$job.out"
    echo "     job $job output: $(sudo -u "$RESEARCHER_USER" cat "$out")"
    sudo -u "$RESEARCHER_USER" grep -q "^hello world from .* as $RESEARCHER_USER\$" "$out"
}

check "researcher account has no sudo" researcher_has_no_sudo
check "job_submit plugin hook is enabled" job_submit_hook_enabled
check "configuration lets GPU compute nodes join" gpu_nodes_can_join
check "researcher's hello-world batch job runs and its output is visible" hello_world_runs

[ "$fails" -eq 0 ] || { echo "$fails check(s) failed"; exit 1; }
echo "all checks passed"
