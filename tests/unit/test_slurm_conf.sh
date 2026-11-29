#!/usr/bin/env bash
# Off-machine tests for the rendered slurm.conf and the file-install helper.
set -euo pipefail

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
# shellcheck source=deploy/roles/lib/slurm.sh
. "$repo/deploy/roles/lib/slurm.sh"

fails=0
ok() { echo "ok   - $1"; }
fail() { echo "FAIL - $1"; fails=$((fails + 1)); }
has_line() { # has_line NAME EXACT-LINE
    if grep -qxF -- "$2" <<<"$conf"; then ok "$1"; else fail "$1 (missing: $2)"; fi
}

conf=$(CLUSTER_NAME=sandbox CONTROLLER_HOST=jl-vm-1 CONTROLLER_ADDR=10.0.0.3 \
    NODE_CPUS=2 NODE_MEMORY_MB=7600 MAX_NODE_COUNT=16 render_slurm_conf)

has_line "controller is addressed by its private IP" "SlurmctldHost=jl-vm-1(10.0.0.3)"
has_line "job_submit hook is the Lua plugin" "JobSubmitPlugins=lua"
has_line "GPU compute nodes can fetch the config" "SlurmctldParameters=enable_configless"
has_line "there is room for dynamic nodes" "MaxNodeCount=16"
has_line "gpu GRES type is declared" "GresTypes=gpu"
has_line "controller is a CPU compute node with a stable name" \
    "NodeName=host-cpu NodeHostname=jl-vm-1 NodeAddr=10.0.0.3 CPUs=2 RealMemory=7600 Feature=cpu State=UNKNOWN"
has_line "cpu partition is the default" "PartitionName=cpu Nodes=cpunodes Default=YES MaxTime=INFINITE State=UP"
has_line "gpu partition collects nodes by feature" "PartitionName=gpu Nodes=gpunodes MaxTime=INFINITE State=UP"
has_line "smoke partition collects the sandbox-check nodes by their own feature" "PartitionName=smoke Nodes=smokenodes MaxTime=INFINITE State=UP"
has_line "a sandbox-check node is not a gpu-partition node" "NodeSet=smokenodes Feature=smoke"
has_line "the gpu partition takes only nodes with the gpu feature" "NodeSet=gpunodes Feature=gpu"

if (unset CONTROLLER_ADDR; CONTROLLER_HOST=h NODE_CPUS=1 NODE_MEMORY_MB=1 render_slurm_conf) >/dev/null 2>&1; then
    fail "rendering without a controller address is refused"
else
    ok "rendering without a controller address is refused"
fi

# install_file reports a change only when content differs.
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
owner="$(id -un):$(id -gn)"
expect() { # expect NAME WANT GOT
    if [ "$2" = "$3" ]; then ok "$1"; else fail "$1 (want '$2', got '$3')"; fi
}
CHANGED=0
install_file "$tmp/f" 0644 "$owner" 2>/dev/null <<<one
expect "install_file reports a new file as a change" 1 "$CHANGED"
CHANGED=0
install_file "$tmp/f" 0644 "$owner" 2>/dev/null <<<one
expect "install_file leaves identical content alone" 0 "$CHANGED"
install_file "$tmp/f" 0644 "$owner" 2>/dev/null <<<two
expect "install_file replaces differing content" "1 two" "$CHANGED $(cat "$tmp/f")"

[ "$fails" -eq 0 ] || { echo "$fails test(s) failed"; exit 1; }
