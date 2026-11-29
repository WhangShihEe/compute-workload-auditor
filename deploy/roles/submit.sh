#!/usr/bin/env bash
# Submit role (ADR-0001): the Slurm client commands and an unprivileged
# researcher account to submit jobs from. Idempotent.
#
#   sudo deploy/roles/submit.sh
#
# On Host-CPU the submit host is the controller, so run controller.sh first:
# it writes the slurm.conf and munge key this role relies on.
set -euo pipefail

ROLE=submit
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# shellcheck source=deploy/roles/lib/slurm.sh
. "$here/lib/slurm.sh"

require_root

RESEARCHER_USER=${RESEARCHER_USER:-researcher}

apt_install munge slurm-client python3 # python3: cwa-submit reads the description with it

[ -s "$SLURM_CONF_DIR/slurm.conf" ] ||
    die "$SLURM_CONF_DIR/slurm.conf missing: run controller.sh first (a separate submit host needs the controller's slurm.conf and munge key)"
systemctl enable --quiet munge
systemctl is-active --quiet munge || systemctl restart munge

if ! id -u "$RESEARCHER_USER" >/dev/null 2>&1; then
    useradd --create-home --shell /bin/bash "$RESEARCHER_USER"
    CHANGED=1
    log "created researcher account $RESEARCHER_USER"
fi
# A researcher is unprivileged: refuse to continue if the account can sudo.
case " $(id -nG "$RESEARCHER_USER") " in
    *" sudo "* | *" admin "* | *" wheel "*) die "researcher account $RESEARCHER_USER is in a sudo group" ;;
esac

# A job's output file and results go to the directory it was submitted from,
# under the researcher's home: GPU compute nodes mount the home from here.
nfs_export cwa-submit "$(getent passwd "$RESEARCHER_USER" | cut -d: -f6):rw,async"

sudo -u "$RESEARCHER_USER" sinfo >/dev/null ||
    die "researcher $RESEARCHER_USER cannot reach the controller with sinfo"

if [ "$CHANGED" -eq 1 ]; then
    log "configured: researcher $RESEARCHER_USER can submit"
else
    log "unchanged: already configured"
fi
