#!/usr/bin/env bash
# Launches job_final.sh (stage 3 of the ICM check) on one AWS Spot machine with
# experiments/p2-method-2026-10/b4s-8h/aws/aws_run.sh.
#
# usage: cloud_final.sh NAME FOLD   (Git Bash; AWS_PROFILE defaults to solvers-spot)
#   NAME   run name (letters, digits, - and _): the S3 prefix is BUCKET/p2v-NAME, the outputs go to D/cloud/NAME
#   FOLD   true|false: the card corrections of the solve
#
# Environment: CAP (dollars; no default: the user approves it per launch), BUCKET (s3://bucket of the solver states,
# no default: the name stays out of the repository), INSTANCE_PROFILE (solvers-spot-ckpt), TREE (the tree; default
# E:/solvers-data/p2-verify/w/tree/tree.toml, local-only), D (E:/solvers-data/p2-verify/icm-flop), TABLES (the
# showdown tables), EHS2 (the strength table), TYPES (c7a.8xlarge), ITERS_A and ITERS_B (1000 each), LEAF3 (off;
# three adds step C of job_final.sh), LEAF3_D_EVERY (100), LEAF3_D_SAMPLES (4000), SMOKE_VALUES (1; 0 for a large
# tree), C_POINTS, C_TAIL and KEEP_STATE (step C's kept iterations, fixed-table branches and states: job_final.sh).
# Machine: us-east-2 (the region of BUCKET), every zone. Stop: timeout ends aws_run.sh, which deletes the machine,
# after floor((CAP - 0.2) / (max price x 1.15) x 3600) seconds; max price = the highest current Spot price of TYPES
# in the region, 0.2 dollars = the disk and IP address. The machine also shuts itself down a little earlier.
set -Eeuo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../../../.." && pwd)
name=$1; fold=$2
[[ $fold == true || $fold == false ]] || { echo 'FOLD is true or false' >&2; exit 2; }
D=${D:-E:/solvers-data/p2-verify/icm-flop}
TREE=${TREE:-E:/solvers-data/p2-verify/w/tree/tree.toml}
TABLES=${TABLES:-E:/solvers-data/p2-verify/public-cards/p2d15/cache/p2-trunk}
EHS2=${EHS2:-$(cygpath -m "$LOCALAPPDATA")/solvers/ehs2/v2-f128-t128-r128.postcard}
: "${CAP:?CAP (dollars) is required}" "${BUCKET:?BUCKET (s3://bucket) is required}"
export AWS_PROFILE=${AWS_PROFILE:-solvers-spot} AWS_PAGER=""
types=${TYPES:-c7a.8xlarge}
region=us-east-2
C=$D/cloud/$name
S=$C/stage
mkdir -p "$S"
cp "$TREE" "$S/final.toml"
max=$(aws ec2 describe-spot-price-history --region "$region" --instance-types $types --product-descriptions Linux/UNIX \
        --start-time "$(date -u +%FT%TZ)" --query 'SpotPriceHistory[].SpotPrice' --output text |
      tr -s '\t\r ' '\n' | grep . | sort -g | tail -1)
seconds=$(python -c "import math; print(math.floor(($CAP - 0.2) / ($max * 1.15) * 3600))")
hours=$(( (seconds + 3599) / 3600 ))
printf 'FOLD=%s\nITERS_A=%s\nITERS_B=%s\nSTATE_SECONDS=1200\nMAX_MINUTES=%s\nLEAF3=%s\nLEAF3_D_EVERY=%s\nLEAF3_D_SAMPLES=%s\nSMOKE_VALUES=%s\n' \
  "$fold" "${ITERS_A:-1000}" "${ITERS_B:-1000}" "$(( seconds / 60 - 8 ))" "${LEAF3:-off}" "${LEAF3_D_EVERY:-100}" \
  "${LEAF3_D_SAMPLES:-4000}" "${SMOKE_VALUES:-1}" > "$S/final-options.env"
printf 'C_POINTS="%s"\nC_TAIL=%s\nKEEP_STATE=%s\n' "${C_POINTS:-}" "${C_TAIL:-0}" "${KEEP_STATE:-0}" \
  >> "$S/final-options.env"
echo "$(date -u +%FT%TZ) $name: fold $fold; cap $CAP; max spot price $max per hour; stop after $seconds s" |
  tee -a "$D/cloud/launch.log"
REGIONS=$region INSTANCE_TYPES=$types RESUME=1 CKPT_S3="${BUCKET%/}/p2v-$name" \
  INSTANCE_PROFILE=${INSTANCE_PROFILE:-solvers-spot-ckpt} CKPT_SYNC_SECONDS=300 timeout "$seconds" \
  bash "$REPO/experiments/p2-method-2026-10/b4s-8h/aws/aws_run.sh" "$name" "$hours" "$C/out" "$HERE/job_final.sh" \
  "$S/final-options.env" "$S/final.toml" "$EHS2" "$TABLES/t2-v1.bin" "$TABLES/t2-ranks-v1.bin" \
  "$TABLES/t3-v1-n4096-seed0.bin" "$TABLES/t3-disjoint-v1-n4096-seed0.bin"
