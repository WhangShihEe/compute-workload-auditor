#!/bin/bash
#SBATCH --job-name=linear-fit
#SBATCH --cpus-per-task=1
#SBATCH --time=00:05:00
python3 "$CWA_SNAPSHOT/train.py"
