#!/usr/bin/env bash
# Take a GPU compute node out of the cluster again.
#
#   deploy/remove-gpu-node.sh <node name> [<node ssh target> [<controller ssh target>]]
#   deploy/remove-gpu-node.sh jl-vm-591200 ubuntu@10.0.0.7
#
# <node name> is the node's Slurm name, as sinfo -N shows it. With the node's
# ssh target, its slurmd is stopped and disabled first and the controller's
# directories are unmounted, so the machine does not join again when it is
# resumed; leave the target out (or pass "") for a machine that is already
# paused or destroyed. Then the controller forgets the node. Slurm refuses
# that while a job is running on it: cancel or wait for the job first. Removing
# a node the controller does not know is not an error.
set -euo pipefail

if [ "$#" -lt 1 ] || [ "$#" -gt 3 ]; then echo "usage: $0 <node name> [<node ssh target> [<controller ssh target>]]" >&2; exit 2; fi
name=$1
node=${2:-}
controller=${3:-ubuntu@10.0.0.3}
[[ "$name" =~ ^[A-Za-z0-9._-]+$ ]] || { echo "not a node name: $name" >&2; exit 2; }

# name is checked above and meant to expand on this side.
# shellcheck disable=SC2029
{
    if [ -n "$node" ]; then
        ssh "$node" "sudo systemctl disable --now slurmd
            for dir in \$(awk '/ # cwa gpu-node\$/ {print \$2}' /etc/fstab); do sudo umount \"\$dir\" 2>/dev/null || true; done
            sudo sed -i '/ # cwa gpu-node\$/d' /etc/fstab"
    fi
    ssh "$controller" "if [ -z \"\$(sinfo -h -N -n $name -o %N)\" ]; then echo 'node $name is not in the cluster'; exit 0; fi
        sudo scontrol update NodeName=$name State=DOWN Reason=removed &&
        sudo scontrol delete NodeName=$name && echo 'node $name removed from the cluster'"
}
