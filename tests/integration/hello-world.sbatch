#!/bin/bash
#SBATCH --job-name=hello-world
#SBATCH --output=hello-world-%j.out
#SBATCH --ntasks=1
#SBATCH --time=00:01:00
echo "hello world from $(hostname) as $(whoami)"
