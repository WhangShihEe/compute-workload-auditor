#!/usr/bin/env bash
# Join a GPU machine in the VPC to the cluster as a GPU compute node: copy
# deploy/ and the controller's munge key and slurm.conf to it and run the
# gpu-node role there.
#
#   deploy/join-gpu-node.sh <node ssh target> [<controller ssh target>]
#   deploy/join-gpu-node.sh ubuntu@10.0.0.7
#
# Runs from a machine whose SSH key both machines accept (dev-machine). The
# controller defaults to ubuntu@10.0.0.3 (Host-CPU). Rerun it any time: the
# role is idempotent.
#
# Settings (environment), passed on to deploy/roles/gpu-node.sh:
#   NODE_NAME        the node's Slurm name (default: the machine's short hostname)
#   NODE_FEATURE     smoke (default): the node serves the smoke partition, whose
#                    jobs are released without an audit. gpu: it serves the gpu
#                    partition, where audited GPU jobs wait.
#   CONTROLLER_ADDR  the controller's address as the node reaches it (default:
#                    the host part of the controller ssh target)
#
# The munge key goes from the controller to the node through this machine's
# memory only; it is never written here.
set -euo pipefail

if [ "$#" -lt 1 ] || [ "$#" -gt 2 ]; then echo "usage: $0 <node ssh target> [<controller ssh target>]" >&2; exit 2; fi
node=$1
controller=${2:-ubuntu@10.0.0.3}

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
remote_dir=compute-workload-auditor-deploy
controller_addr=${CONTROLLER_ADDR:-${controller##*@}}
researcher=${RESEARCHER_USER:-researcher}

# The values below are fixed or come from our own controller, and are meant to
# expand on this side.
# shellcheck disable=SC2029
{
    researcher_uid=$(ssh "$controller" "id -u $researcher" || true)
    [[ "$researcher_uid" =~ ^[0-9]+$ ]] || { echo "the controller has no $researcher account: run the submit role there first" >&2; exit 1; }

    tar -C "$repo" -czf - deploy |
        ssh "$node" "rm -rf $remote_dir && mkdir -p $remote_dir && tar -C $remote_dir -xzf -"
    ssh "$controller" "sudo cat /etc/munge/munge.key" |
        ssh "$node" "sudo sh -c 'umask 077 && mkdir -p /etc/cwa && cat >/etc/cwa/munge.key'"
    ssh "$controller" "cat /etc/slurm/slurm.conf" |
        ssh "$node" "sudo sh -c 'cat >/etc/cwa/slurm.conf'"

    ssh "$node" "sudo env CONTROLLER_ADDR=$controller_addr RESEARCHER_USER=$researcher RESEARCHER_UID=$researcher_uid \
        ${NODE_NAME:+NODE_NAME=$NODE_NAME} ${NODE_FEATURE:+NODE_FEATURE=$NODE_FEATURE} \
        $remote_dir/deploy/roles/gpu-node.sh"
}

echo "the cluster, as the controller sees it:" >&2
ssh "$controller" "sinfo -N -o '%N %P %T %G %f'" >&2
