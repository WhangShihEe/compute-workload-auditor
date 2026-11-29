#!/usr/bin/env bash
# Shared helpers for the Slurm role scripts. Sourced, never run directly.
# Everything a role writes goes through install_file, which is what makes the
# roles idempotent: a file is only replaced (and services only restarted) when
# its content actually differs.

SLURM_CONF_DIR=${SLURM_CONF_DIR:-/etc/slurm}
CLUSTER_NAME=${CLUSTER_NAME:-sandbox}
# Slurm name of the controller's own CPU compute node. Fixed, rather than the
# Jarvis Labs hostname (jl-vm-<id at creation>), so jobs and docs can name it.
CPU_NODE_NAME=${CPU_NODE_NAME:-host-cpu}
# Upper bound on nodes, leaving room for GPU compute nodes that register
# themselves later as dynamic nodes (ADR-0003: any number of L4 VMs).
MAX_NODE_COUNT=${MAX_NODE_COUNT:-16}

# Who may mount what this cluster serves over NFS: the VPC, where GPU compute
# nodes join from.
NFS_CLIENTS=${NFS_CLIENTS:-10.0.0.0/16}

CHANGED=0

log() { printf '[%s] %s\n' "${ROLE:-deploy}" "$*" >&2; }
die() { log "ERROR: $*"; exit 1; }

require_root() {
    [ "$(id -u)" -eq 0 ] || die "must run as root (sudo $0)"
}

# apt_install PKG... : install only what is missing, so reruns do not hit apt.
apt_install() {
    local pkg missing=()
    for pkg in "$@"; do
        dpkg-query -W -f='${Status}' "$pkg" 2>/dev/null | grep -q 'install ok installed' || missing+=("$pkg")
    done
    [ "${#missing[@]}" -eq 0 ] && return 0
    log "installing ${missing[*]}"
    DEBIAN_FRONTEND=noninteractive apt-get update -q
    DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends "${missing[@]}"
}

# install_file DEST MODE OWNER:GROUP  (content on stdin)
# Sets CHANGED=1 only if DEST was created or its content replaced. Feed it with
# a redirection (< file, <<EOF, < <(cmd)), never a pipe: a pipe runs it in a
# subshell and the CHANGED flag is lost.
install_file() {
    local dest=$1 mode=$2 owner=$3 tmp
    tmp=$(mktemp)
    cat >"$tmp"
    if [ -f "$dest" ] && cmp -s "$tmp" "$dest"; then
        rm -f "$tmp"
        chmod "$mode" "$dest"
        chown "$owner" "$dest"
        return 0
    fi
    install -D -m "$mode" -o "${owner%%:*}" -g "${owner##*:}" "$tmp" "$dest"
    rm -f "$tmp"
    CHANGED=1
    log "wrote $dest"
}

# The address other machines in the VPC reach this one on. Jarvis Labs VMs have
# a public interface and a private 10.0.0.0/16 one; Slurm runs over the private.
private_ip() {
    ip -4 -o addr show scope global 2>/dev/null |
        awk '{split($4, a, "/"); if (a[1] ~ /^10\./) {print a[1]; found=1; exit}} END {exit !found}' ||
        hostname -I | awk '{print $1}'
}

# 95% of physical memory in MB: what the CPU compute node offers to jobs.
node_memory_mb() {
    awk '/^MemTotal:/ {printf "%d\n", $2 / 1024 * 0.95}' /proc/meminfo
}

# render_slurm_conf : print slurm.conf on stdout.
# Inputs (environment): CLUSTER_NAME, CONTROLLER_HOST, CONTROLLER_ADDR,
# CPU_NODE_NAME, NODE_CPUS, NODE_MEMORY_MB, MAX_NODE_COUNT.
render_slurm_conf() {
    : "${CONTROLLER_HOST:?}" "${CONTROLLER_ADDR:?}" "${NODE_CPUS:?}" "${NODE_MEMORY_MB:?}"
    cat <<EOF
# Managed by deploy/roles/controller.sh: edit there, not here.
ClusterName=${CLUSTER_NAME}
SlurmctldHost=${CONTROLLER_HOST}(${CONTROLLER_ADDR})
SlurmUser=slurm
AuthType=auth/munge

StateSaveLocation=/var/lib/slurm/slurmctld
SlurmdSpoolDir=/var/lib/slurm/slurmd
SlurmctldLogFile=/var/log/slurm/slurmctld.log
SlurmdLogFile=/var/log/slurm/slurmd.log

# Toy sandbox (ADR-0013): jobs are not confined by cgroups, no accounting database.
ProctrackType=proctrack/linuxproc
TaskPlugin=task/none
AccountingStorageType=accounting_storage/none
JobAcctGatherType=jobacct_gather/none
MpiDefault=none
ReturnToService=2

SchedulerType=sched/backfill
SelectType=select/cons_tres
SelectTypeParameters=CR_Core_Memory

# The interception point (ADR-0004): ${SLURM_CONF_DIR}/job_submit.lua runs on
# every submission, rejecting a job without a bundle digest and holding the rest.
JobSubmitPlugins=lua

# GPU compute nodes in the same VPC join later without editing this file:
# they take a copy of it (deploy/join-gpu-node.sh) and register as dynamic nodes
# carrying a feature, which puts them in a partition: Feature=smoke in smoke,
# the partition of the sandbox checks, whose jobs the gatekeeper releases
# without an audit (CWA_UNAUDITED_PARTITIONS); Feature=gpu in gpu, where
# audited GPU jobs wait. No node carries both, so a job released by an audit
# into gpu never lands on a node joined for a sandbox check.
SlurmctldParameters=enable_configless
MaxNodeCount=${MAX_NODE_COUNT}
TreeWidth=65533
GresTypes=gpu

# The controller doubles as a CPU compute node.
NodeName=${CPU_NODE_NAME} NodeHostname=${CONTROLLER_HOST} NodeAddr=${CONTROLLER_ADDR} CPUs=${NODE_CPUS} RealMemory=${NODE_MEMORY_MB} Feature=cpu State=UNKNOWN

NodeSet=cpunodes Feature=cpu
NodeSet=gpunodes Feature=gpu
NodeSet=smokenodes Feature=smoke
PartitionName=cpu Nodes=cpunodes Default=YES MaxTime=INFINITE State=UP
PartitionName=gpu Nodes=gpunodes MaxTime=INFINITE State=UP
PartitionName=smoke Nodes=smokenodes MaxTime=INFINITE State=UP
EOF
}

# nfs_export NAME DIR:OPTIONS... : serve directories to GPU compute nodes in
# the VPC over NFS. A released job runs cwa-job on its node, which reads the
# bundle store, appends to the event log and writes the job's output into the
# researcher's submit directory: the node mounts all three from here
# (deploy/roles/gpu-node.sh). Each call owns /etc/exports.d/NAME.exports.
# CWA_NFS_EXPORTS=0 skips it, for a machine that cannot run an NFS server (the
# test container: the kernel module is the host's to load).
nfs_export() {
    local name=$1 spec before=$CHANGED
    shift
    if [ "${CWA_NFS_EXPORTS:-1}" != 1 ]; then
        log "CWA_NFS_EXPORTS=${CWA_NFS_EXPORTS}: not serving $* over NFS; GPU compute nodes cannot join"
        return 0
    fi
    apt_install nfs-kernel-server
    CHANGED=0
    install_file "/etc/exports.d/$name.exports" 0644 root:root < <(
        echo "# Managed by deploy/roles: edit there, not here."
        for spec in "$@"; do
            printf '%s %s(%s,no_subtree_check)\n' "${spec%%:*}" "$NFS_CLIENTS" "${spec#*:}"
        done
    )
    systemctl enable --quiet nfs-server
    systemctl is-active --quiet nfs-server || systemctl start nfs-server
    if [ "$CHANGED" -eq 1 ]; then
        log "exporting $*"
        exportfs -ra
    fi
    CHANGED=$((CHANGED | before))
}

# ensure_service NAME : enabled and running; restarted only if config changed.
ensure_service() {
    local name=$1
    systemctl enable --quiet "$name"
    if [ "$CHANGED" -eq 1 ] || ! systemctl is-active --quiet "$name"; then
        log "restarting $name"
        systemctl restart "$name"
    fi
}
