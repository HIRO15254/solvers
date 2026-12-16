#!/usr/bin/env bash
# Launches job_hands.sh on one AWS Spot machine with experiments/p2-method-2026-10/b4s-8h/aws/aws_run.sh.
#
# usage: cloud_hands.sh [hands|boards|sampling]   (Git Bash; AWS_PROFILE defaults to solvers-spot)
#   hands   the rest of the finer hand-grouping retraining (user decision, 2026-12-08: move it to the cloud, cap $3;
#           CAP defaults to 3 dollars). Stages H/cloud/stage, writes H/cloud/out.
#   boards  the training-boards follow-up on the 50% tree (user decision, 2026-12-08: cap $2; CAP defaults to 2
#           dollars). Stages H/cloud-boards/stage, writes H/cloud-boards/out.
#   sampling  the 50% tree retrained with boards drawn on their own (board-sampling-20261209; user decision,
#           2026-12-09: cap $1; CAP defaults to 1 dollar). Stages H/cloud-sampling/stage, writes H/cloud-sampling/out.
#
# The stage directory gets hands-inputs.tar (in/: the input folders of the e-tree comparison the stage needs, without
# the EHS2 tables; the specs of make_specs.py with 8 threads on the e tree; in/queues; for hands also in/pc/p2-K1-r50 =
# the steps finished on this PC without their Postflop snapshots), plus the EHS2 table, the showdown tables and the
# recorded runner. aws_run.sh writes to the out directory (results/ is downloaded every 300 s, final.tgz at the end) and
# relaunches after a Spot reclaim with the results so far (RESUME=1).
# Machines: c7a.16xlarge or m7a.16xlarge (64 Zen 4 cores, 128 or 256 GiB) in us-east-2 or us-east-1, the region chosen
# by aws_run.sh from the Spot placement scores. Stop: timeout ends aws_run.sh, which deletes the machine, after
# floor((CAP - 0.2) / (max price x 1.15) x 3600) seconds; max price = the highest current Spot price of those types in
# every zone of both regions, 0.2 dollars = the disk and IP address.
set -Eeuo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../../../.." && pwd)
E=${E:-E:/solvers-data/p2-verify/e-tree}
H=${H:-E:/solvers-data/p2-verify/hand-split}
STAGE=${1:-hands}
case $STAGE in
  hands) C=$H/cloud CAP=${CAP:-3} trees="r50 e100" queues=$'2 K1:e100\n2 K1:r50 K6:r50 K6:e100' ;;
  boards) C=$H/cloud-boards CAP=${CAP:-2} trees="r50" queues=$'3 K1:r50:boards\n1 K6:r50:boards' ;;
  sampling) C=$H/cloud-sampling CAP=${CAP:-1} trees="r50" queues=$'3 K1:r50:sampling\n1 K6:r50:sampling' ;;
  *) echo "usage: $0 [hands|boards|sampling]" >&2; exit 2 ;;
esac
export AWS_PROFILE=${AWS_PROFILE:-solvers-spot} AWS_PAGER=""
types="c7a.16xlarge m7a.16xlarge"
regions="us-east-2 us-east-1"
S=$C/stage
rm -rf "$S"
mkdir -p "$S/in"
python "$HERE/make_specs.py" --e "$E" --out "$S/in" --e100-threads 8 --stage "$STAGE"
printf '%s\n' "$queues" > "$S/in/queues"
for K in K1 K6; do
  for tree in $trees; do
    mkdir -p "$S/in/p2-$K-$tree"
    for f in "$E/p2-$K-$tree"/*; do [[ $f == *.postcard ]] || cp "$f" "$S/in/p2-$K-$tree/"; done
  done
done
if [[ $STAGE == hands ]]; then
  mkdir -p "$S/in/pc"
  tar -cf - -C "$H/results" --exclude='postflop.bin*' --exclude='*.tmp' p2-K1-r50 | tar -xf - -C "$S/in/pc"
fi
tar --force-local -cf "$S/hands-inputs.tar" -C "$S" in
max=$(for region in $regions; do
        aws ec2 describe-spot-price-history --region "$region" --instance-types $types --product-descriptions Linux/UNIX \
          --start-time "$(date -u +%FT%TZ)" --query 'SpotPriceHistory[].SpotPrice' --output text
      done | tr -s '\t\r ' '\n' | grep . | sort -g | tail -1)
seconds=$(python -c "import math; print(math.floor(($CAP - 0.2) / ($max * 1.15) * 3600))")
hours=$(( (seconds + 3599) / 3600 ))
echo "$(date -u +%FT%TZ) $STAGE: max spot price $max per hour; stop after $seconds s" | tee -a "$C/launch.log"
REGIONS=$regions INSTANCE_TYPES=$types RESUME=1 timeout "$seconds" \
  bash "$REPO/experiments/p2-method-2026-10/b4s-8h/aws/aws_run.sh" "$STAGE" "$hours" "$C/out" "$HERE/job_hands.sh" \
  "$S/hands-inputs.tar" "$E/p2-K1-r50/v2-f128-t128-r128.postcard" "$E/tables/t2-v1.bin" \
  "$E/tables/t3-v1-n4096-seed0.bin" "$REPO/experiments/p2-abstraction-2026-11/bench/aws/matrix_run.py"
