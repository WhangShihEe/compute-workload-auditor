#!/usr/bin/env bash
# GPU compute node role (ADR-0001, ADR-0003): make an L4 VM in the VPC a
# compute node of the cluster. It installs munge and slurmd, takes the
# controller's munge key and slurm.conf, creates the researcher account with
# the controller's UID, mounts the bundle store, the event log directory and
# the researcher's home from the controller, installs cwa-job, and starts
# slurmd as a dynamic node that offers the machine's GPUs. Idempotent: rerun
# it any time, including after the VM is resumed.
#
# Run it through deploy/join-gpu-node.sh, which copies the munge key and
# slurm.conf over and fills in the settings below from the controller:
#
#   deploy/join-gpu-node.sh ubuntu@<node address>
#
# Settings (environment):
#   CONTROLLER_ADDR   the controller's address in the VPC (default 10.0.0.3)
#   RESEARCHER_UID    the researcher's UID on the controller (required: files
#                     on the mounts belong to that number)
#   NODE_NAME         the node's Slurm name (default: its short hostname)
#   NODE_FEATURE      the feature that picks its partition (default smoke, the
#                     partition whose jobs are released without an audit; gpu
#                     is the partition audited GPU jobs wait in)
#   MUNGE_KEY_FILE    where the controller's munge key was put for this run
#                     (default /etc/cwa/munge.key; removed once installed)
#   SLURM_CONF_FILE   where the controller's slurm.conf was put for this run
#                     (default /etc/cwa/slurm.conf; removed once installed)
set -euo pipefail

ROLE=gpu-node
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# shellcheck source=deploy/roles/lib/slurm.sh
. "$here/lib/slurm.sh"

require_root

CONTROLLER_ADDR=${CONTROLLER_ADDR:-10.0.0.3}
RESEARCHER_USER=${RESEARCHER_USER:-researcher}
RESEARCHER_HOME=${RESEARCHER_HOME:-/home/$RESEARCHER_USER}
NODE_NAME=${NODE_NAME:-$(hostname -s)}
NODE_FEATURE=${NODE_FEATURE:-smoke}
MUNGE_KEY_FILE=${MUNGE_KEY_FILE:-/etc/cwa/munge.key}
SLURM_CONF_FILE=${SLURM_CONF_FILE:-/etc/cwa/slurm.conf}
# The oldest slurmd the controller's Slurm 23.11 still talks to.
MIN_SLURM=23.02
SLURM_PPA=${SLURM_PPA:-ppa:ubuntu-hpc/slurm-wlm-23.02}

: "${RESEARCHER_UID:?the researcher UID on the controller (join-gpu-node.sh passes it)}"
case "$NODE_FEATURE" in
    smoke | gpu) ;;
    *) die "NODE_FEATURE is '$NODE_FEATURE': a GPU compute node serves smoke (released without an audit) or gpu (audited)" ;;
esac
gpus=$(nvidia-smi -L 2>/dev/null | grep -c '^GPU ' || true)
[ "$gpus" -ge 1 ] || die "nvidia-smi lists no GPU: this role is for GPU machines"

# Ubuntu 24.04 packages Slurm 23.11, the controller's version. Ubuntu 22.04
# (the image of the 4x L4 machine) packages 21.08, more than the two releases
# back that Slurm supports between daemons, so there slurmd 23.02 comes from
# the Ubuntu HPC team's PPA (seen to register and run jobs under 23.11).
candidate=$(apt-cache policy slurmd | awk '$1 == "Candidate:" {print $2}')
if ! dpkg --compare-versions "${candidate:-0}" ge "$MIN_SLURM"; then
    log "slurmd ${candidate:-none} is older than $MIN_SLURM: adding $SLURM_PPA"
    apt_install software-properties-common
    add-apt-repository -y "$SLURM_PPA" >/dev/null
    candidate=$(apt-cache policy slurmd | awk '$1 == "Candidate:" {print $2}')
    dpkg --compare-versions "${candidate:-0}" ge "$MIN_SLURM" ||
        die "no slurmd $MIN_SLURM or newer for this Ubuntu release, even with $SLURM_PPA"
fi
# python3-venv: dataset entries build their environment with it.
apt_install munge slurmd slurm-client nfs-common python3 python3-venv

# The munge key is the cluster's shared secret: with the controller's copy,
# this node's slurmd is believed. join-gpu-node.sh leaves it in MUNGE_KEY_FILE.
if [ -s "$MUNGE_KEY_FILE" ]; then
    install_file /etc/munge/munge.key 0400 munge:munge <"$MUNGE_KEY_FILE"
    rm -f "$MUNGE_KEY_FILE"
elif [ ! -s /etc/munge/munge.key ]; then
    die "no munge key: run deploy/join-gpu-node.sh, which copies the controller's"
fi
ensure_service munge # restarted only if the key changed

# The researcher account, with the UID it has on the controller: the home and
# the event logs are the controller's files, owned by that number.
if id -u "$RESEARCHER_USER" >/dev/null 2>&1; then
    [ "$(id -u "$RESEARCHER_USER")" = "$RESEARCHER_UID" ] ||
        die "$RESEARCHER_USER exists here with UID $(id -u "$RESEARCHER_USER"), not the controller's $RESEARCHER_UID"
else
    owner=$(getent passwd "$RESEARCHER_UID" | cut -d: -f1 || true)
    [ -z "$owner" ] || die "UID $RESEARCHER_UID belongs to $owner here; the researcher needs it"
    useradd --no-create-home --home-dir "$RESEARCHER_HOME" --uid "$RESEARCHER_UID" --user-group --shell /bin/bash "$RESEARCHER_USER"
    CHANGED=1
    log "created researcher account $RESEARCHER_USER (UID $RESEARCHER_UID)"
fi

# What cwa-job needs (ADR-0007): the bundle store to read, the event log
# directory to append to, and a local directory for snapshots. The job's
# output goes to its submit directory under the researcher's home. All three
# shared directories are the controller's, mounted over NFS (the controller
# and submit roles export them to the VPC).
mounts=(/var/lib/cwa/bundles /var/lib/cwa/events "$RESEARCHER_HOME")
for dir in "${mounts[@]}"; do
    mountpoint -q "$dir" || install -d -m 0755 "$dir" # once mounted it is the controller's directory
done
install -d -m 1777 /var/lib/cwa/snapshots
install_file /usr/local/bin/cwa-job 0755 root:root <"$here/../bin/cwa-job"
fstab=$(grep -v ' # cwa gpu-node$' /etc/fstab || true)
for dir in "${mounts[@]}"; do
    options=rw
    [ "$dir" = /var/lib/cwa/bundles ] && options=ro
    # nofail: a node resumed while the controller is away still boots.
    fstab+=$'\n'"$CONTROLLER_ADDR:$dir $dir nfs4 $options,_netdev,nofail 0 0 # cwa gpu-node"
done
install_file /etc/fstab 0644 root:root <<<"$fstab"
for dir in "${mounts[@]}"; do
    mountpoint -q "$dir" && continue
    mount "$dir" || die "cannot mount $dir from $CONTROLLER_ADDR: has the controller been rebuilt with the current roles (they export it)?"
    log "mounted $dir"
done

# slurmd as a dynamic node: it registers itself with the controller, carrying
# its feature and its GPUs, so nothing is edited on the controller. It keeps
# its own copy of the controller's slurm.conf rather than fetching it
# (configless), because Slurm only counts GPUs that a gres.conf beside
# slurm.conf names by device file, and a configless node can only get that
# file from the controller. After the controller's slurm.conf changes, rerun
# deploy/join-gpu-node.sh to bring the copy up to date.
before=$CHANGED
CHANGED=0
if [ -s "$SLURM_CONF_FILE" ]; then
    install_file "$SLURM_CONF_DIR/slurm.conf" 0644 root:root <"$SLURM_CONF_FILE"
    rm -f "$SLURM_CONF_FILE"
elif [ ! -s "$SLURM_CONF_DIR/slurm.conf" ]; then
    die "no slurm.conf: run deploy/join-gpu-node.sh, which copies the controller's"
fi
if [ "$gpus" -eq 1 ]; then devices=/dev/nvidia0; else devices="/dev/nvidia[0-$((gpus - 1))]"; fi
install_file "$SLURM_CONF_DIR/gres.conf" 0644 root:root <<EOF
# Managed by deploy/roles/gpu-node.sh: edit there, not here.
Name=gpu File=$devices
EOF
# A drop-in rather than /etc/default/slurmd, because systemd would split the
# quoted --conf value at its space.
install_file /etc/systemd/system/slurmd.service.d/cwa-gpu-node.conf 0644 root:root <<EOF
# Managed by deploy/roles/gpu-node.sh: edit there, not here.
[Unit]
After=munge.service remote-fs.target
[Service]
ExecStart=
ExecStart=/usr/sbin/slurmd -D -s -Z -N $NODE_NAME --conf "Feature=$NODE_FEATURE Gres=gpu:$gpus"
EOF
slurmd_changed=$CHANGED
[ "$slurmd_changed" -eq 0 ] || systemctl daemon-reload
install -d -o root -g root -m 0755 /var/lib/slurm/slurmd /var/log/slurm
CHANGED=$slurmd_changed
ensure_service slurmd
CHANGED=$((slurmd_changed | before))

for _ in $(seq 30); do
    state=$(sinfo -h -N -n "$NODE_NAME" -o '%T' 2>/dev/null | head -n 1 || true)
    case "$state" in idle | mixed | allocated) break ;; esac
    sleep 1
done
case "${state:-}" in
    idle | mixed | allocated) ;;
    *) die "node $NODE_NAME is '${state:-not registered}', expected idle; see journalctl -u slurmd" ;;
esac
partition=$(sinfo -h -N -n "$NODE_NAME" -o '%P' | head -n 1)

if [ "$CHANGED" -eq 1 ]; then
    log "configured: node $NODE_NAME, $gpus GPU(s), partition ${partition:-none}, controller $CONTROLLER_ADDR"
else
    log "unchanged: already configured (node $NODE_NAME, partition ${partition:-none})"
fi
