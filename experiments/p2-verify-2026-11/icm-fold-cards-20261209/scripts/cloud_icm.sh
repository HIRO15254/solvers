#!/usr/bin/env bash
# Launches job_icm.sh (stage 2b of the ICM check) on one AWS Spot machine with
# experiments/p2-method-2026-10/b4s-8h/aws/aws_run.sh.
#
# usage: cloud_icm.sh   (Git Bash; AWS_PROFILE defaults to solvers-spot)
#
# Environment: CAP (dollars; no default: the user approves it per launch), VARIANTS ("disjoint-hands board-cards"),
# D (E:/solvers-data/p2-verify/icm-deal: the plain model's solution icm6-model-i300.profile.json; the launcher writes
# D/cloud/stage and D/cloud/out), TABLES (the showdown tables), TYPES (the machine types below).
# aws_run.sh downloads results/ every 300 s and final.tgz at the end, and relaunches after a Spot reclaim with the
# results so far (RESUME=1).
# Machines: c7a.16xlarge or m7a.16xlarge (64 Zen 4 cores) in us-east-2 or us-east-1, the region chosen by aws_run.sh
# from the Spot placement scores. Stop: timeout ends aws_run.sh, which deletes the machine, after
# floor((CAP - 0.2) / (max price x 1.15) x 3600) seconds; max price = the highest current Spot price of those types in
# every zone of both regions, 0.2 dollars = the disk and IP address.
set -Eeuo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../../../.." && pwd)
D=${D:-E:/solvers-data/p2-verify/icm-deal}
TABLES=${TABLES:-E:/solvers-data/p2-verify/public-cards/p2d15/cache/p2-trunk}
VARIANTS=${VARIANTS:-disjoint-hands board-cards}
: "${CAP:?CAP (dollars) is required}"
export AWS_PROFILE=${AWS_PROFILE:-solvers-spot} AWS_PAGER=""
types=${TYPES:-c7a.16xlarge m7a.16xlarge}
regions="us-east-2 us-east-1"
C=$D/cloud
S=$C/stage
rm -rf "$S"
mkdir -p "$S"
gzip -c "$D/icm6-model-i300.profile.json" > "$S/icm6-model-i300.profile.json.gz"
printf 'VARIANTS="%s"\nITERS=300\nDEALS=4194304\n' "$VARIANTS" > "$S/icm-options.env"
max=$(for region in $regions; do
        aws ec2 describe-spot-price-history --region "$region" --instance-types $types --product-descriptions Linux/UNIX \
          --start-time "$(date -u +%FT%TZ)" --query 'SpotPriceHistory[].SpotPrice' --output text
      done | tr -s '\t\r ' '\n' | grep . | sort -g | tail -1)
seconds=$(python -c "import math; print(math.floor(($CAP - 0.2) / ($max * 1.15) * 3600))")
hours=$(( (seconds + 3599) / 3600 ))
echo "$(date -u +%FT%TZ) icm: cap $CAP; max spot price $max per hour; stop after $seconds s" | tee -a "$C/launch.log"
REGIONS=$regions INSTANCE_TYPES=$types RESUME=1 timeout "$seconds" \
  bash "$REPO/experiments/p2-method-2026-10/b4s-8h/aws/aws_run.sh" icm "$hours" "$C/out" "$HERE/job_icm.sh" \
  "$S/icm-options.env" "$S/icm6-model-i300.profile.json.gz" \
  "$REPO/experiments/p2-verify-2026-11/icm-deal-20261209/configs/icm-6max-checkdown.toml" \
  "$TABLES/t2-v1.bin" "$TABLES/t2-ranks-v1.bin" "$TABLES/t3-v1-n4096-seed0.bin" "$TABLES/t3-disjoint-v1-n4096-seed0.bin"
