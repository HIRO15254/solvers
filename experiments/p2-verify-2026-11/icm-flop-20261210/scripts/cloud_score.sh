#!/usr/bin/env bash
# Launches job_score.sh (the scoring of stage 3 of the ICM check) on one AWS Spot machine with
# experiments/p2-method-2026-10/b4s-8h/aws/aws_run.sh.
#
# usage: cloud_score.sh NAME "STEPS"   (Git Bash; AWS_PROFILE defaults to solvers-spot)
#   NAME    run name (letters, digits, - and _): the outputs go to D/cloud/NAME
#   STEPS   the steps of job_score.sh, e.g. "score:final-on score:final-off plain:final-off"
#
# Environment: CAP (dollars; no default: the user approves it per launch), BUCKET (s3://bucket that holds the
# solutions under p2v-RUN/, no default: the name stays out of the repository), INSTANCE_PROFILE (solvers-spot-ckpt),
# TREE, D, TABLES, EHS2 (as cloud_final.sh), TYPES (32 vCPU and 64 GiB or more), SIZES and MARGIN_MINUTES
# (job_score.sh), REGIONS (default: us-east-2 us-east-1).
# Machine: the region of REGIONS chosen by aws_run.sh from the Spot placement scores; a machine in us-east-1 reads
# the solutions across regions (about 4 GB each). Stop: timeout ends aws_run.sh, which deletes the machine, after
# floor((CAP - 0.2) / (max price x 1.15) x 3600) seconds; max price = the highest current Spot price of TYPES in
# every zone of REGIONS, 0.2 dollars = the disk, the IP address and the transfer.
set -Eeuo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../../../.." && pwd)
name=$1; steps=$2
D=${D:-E:/solvers-data/p2-verify/icm-flop}
TREE=${TREE:-E:/solvers-data/p2-verify/w/tree/tree.toml}
TABLES=${TABLES:-E:/solvers-data/p2-verify/public-cards/p2d15/cache/p2-trunk}
EHS2=${EHS2:-$(cygpath -m "$LOCALAPPDATA")/solvers/ehs2/v2-f128-t128-r128.postcard}
: "${CAP:?CAP (dollars) is required}" "${BUCKET:?BUCKET (s3://bucket) is required}"
export AWS_PROFILE=${AWS_PROFILE:-solvers-spot} AWS_PAGER=""
types=${TYPES:-c7i.8xlarge c6a.8xlarge c6i.8xlarge c7a.8xlarge m7a.8xlarge}
regions=${REGIONS:-us-east-2 us-east-1}
C=$D/cloud/$name
S=$C/stage
mkdir -p "$S"
cp "$TREE" "$S/final.toml"
max=$(for region in $regions; do
        aws ec2 describe-spot-price-history --region "$region" --instance-types $types --product-descriptions Linux/UNIX \
          --start-time "$(date -u +%FT%TZ)" --query 'SpotPriceHistory[].SpotPrice' --output text
      done | tr -s '\t\r ' '\n' | grep . | sort -g | tail -1)
seconds=$(python -c "import math; print(math.floor(($CAP - 0.2) / ($max * 1.15) * 3600))")
hours=$(( (seconds + 3599) / 3600 ))
{ printf 'STEPS="%s"\nSOLUTIONS=%s\nS3_REGION=us-east-2\nMAX_MINUTES=%s\nDEADLINE=%s\n' "$steps" "${BUCKET%/}" \
    "$(( seconds / 60 - 8 ))" "$(( $(date +%s) + seconds - 480 ))"
  [[ -z ${SIZES:-} ]] || printf 'SIZES="%s"\n' "$SIZES"
  [[ -z ${MARGIN_MINUTES:-} ]] || printf 'MARGIN_MINUTES=%s\n' "$MARGIN_MINUTES"; } > "$S/score-options.env"
echo "$(date -u +%FT%TZ) $name: steps $steps; cap $CAP; max spot price $max per hour; stop after $seconds s" |
  tee -a "$D/cloud/launch.log"
# CKPT_S3 starts the job through ckpt_remote.sh, which installs the AWS CLI the job reads the solutions with.
REGIONS="$regions" INSTANCE_TYPES=$types RESUME=1 CKPT_S3="${BUCKET%/}/p2v-$name" \
  INSTANCE_PROFILE=${INSTANCE_PROFILE:-solvers-spot-ckpt} \
  timeout "$seconds" \
  bash "$REPO/experiments/p2-method-2026-10/b4s-8h/aws/aws_run.sh" "$name" "$hours" "$C/out" "$HERE/job_score.sh" \
  "$S/score-options.env" "$S/final.toml" "$EHS2" "$TABLES/t2-v1.bin" "$TABLES/t2-ranks-v1.bin" \
  "$TABLES/t3-v1-n4096-seed0.bin" "$TABLES/t3-disjoint-v1-n4096-seed0.bin"
