-- Slurm job_submit plugin (ADR-0004). Installed by deploy/roles/controller.sh
-- as /etc/slurm/job_submit.lua and run by slurmctld on every submission.
--
-- A no-op for now: every job is accepted unchanged. The gatekeeper's plugin
-- replaces this file to hold jobs at submission and reject malformed ones.
-- It must return quickly: slurmctld is blocked while it runs.

function slurm_job_submit(job_desc, part_list, submit_uid)
    return slurm.SUCCESS
end

function slurm_job_modify(job_desc, job_rec, part_list, modify_uid)
    return slurm.SUCCESS
end

return slurm.SUCCESS
