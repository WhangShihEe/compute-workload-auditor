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
# paused or destroyed. Then the controller forgets the node.
#
# Refused, with nothing changed, while a job is running on the node (cancel
# it or wait for it first), and when the ssh target is not the machine that
# was joined under that name. Removing a node the controller does not know is
# not an error.
set -euo pipefail

if [ "$#" -lt 1 ] || [ "$#" -gt 3 ]; then echo "usage: $0 <node name> [<node ssh target> [<controller ssh target>]]" >&2; exit 2; fi
name=$1
node=${2:-}
controller=${3:-ubuntu@10.0.0.3}
[[ "$name" =~ ^[A-Za-z0-9._-]+$ ]] || { echo "not a node name: $name" >&2; exit 2; }

# name is checked above and meant to expand on this side.
# shellcheck disable=SC2029
{
    # Fails here, before anything is changed, if the controller cannot be asked.
    nodes=$(ssh "$controller" "sinfo -h -N -o %N")
    known=no
    if grep -qxF -- "$name" <<<"$nodes"; then
        known=yes
        running=$(ssh "$controller" "squeue -h -w $name -t RUNNING,COMPLETING,SUSPENDED -o %i")
        if [ -n "$running" ]; then
            echo "job(s) $(tr '\n' ' ' <<<"$running")still on node $name: cancel them or wait, then remove the node" >&2
            exit 1
        fi
    fi

    if [ -n "$node" ]; then
        # The role's drop-in names the node this machine was joined as.
        ssh "$node" "set -e
            grep -qs -- ' -N $name --conf ' /etc/systemd/system/slurmd.service.d/cwa-gpu-node.conf ||
                { echo 'this machine was not joined as node $name: nothing changed' >&2; exit 1; }
            sudo systemctl disable --now slurmd
            for dir in \$(awk '/ # cwa gpu-node\$/ {print \$2}' /etc/fstab); do
                if mountpoint -q \"\$dir\"; then sudo umount -l \"\$dir\"; fi
            done
            sudo sed -i '/ # cwa gpu-node\$/d' /etc/fstab"
    fi

    if [ "$known" = yes ]; then
        # Down first: Slurm only deletes a node it is not using.
        ssh "$controller" "sudo scontrol update NodeName=$name State=DOWN Reason=removed && sudo scontrol delete NodeName=$name"
        echo "node $name removed from the cluster"
    else
        echo "node $name is not in the cluster"
    fi
}
