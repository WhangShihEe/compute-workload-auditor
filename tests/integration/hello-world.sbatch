#!/bin/bash
#SBATCH --job-name=hello-world
#SBATCH --output=hello-world-%j.out
#SBATCH --ntasks=1
#SBATCH --time=00:01:00
echo "hello world from $(hostname) as $(whoami)"
if touch written-by-the-job 2>/dev/null; then
    echo "running in $PWD, which is writable"
else
    echo "running in $PWD, a read-only snapshot"
fi
