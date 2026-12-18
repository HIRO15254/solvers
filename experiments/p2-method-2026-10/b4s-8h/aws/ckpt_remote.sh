#!/usr/bin/env bash
# Invoked only for opted-in jobs. A failed checkpoint must not stop the solver.
set -u
prefix=${1%/}/results/
interval=$2
mkdir -p "$HOME/results"
log=$HOME/results/ckpt-sync.log
if [[ -f $HOME/resume.tgz ]]; then
  tar -xzf "$HOME/resume.tgz" -C "$HOME" >> "$log" 2>&1 || echo 'resume extraction failed' >> "$log"
  rm -f "$HOME/resume.tgz"
fi
if ! command -v aws >/dev/null 2>&1; then
  install_dir=$(mktemp -d)
  if curl -fsSL https://awscli.amazonaws.com/awscli-exe-linux-x86_64.zip -o "$install_dir/aws.zip" &&
     python3 -m zipfile -e "$install_dir/aws.zip" "$install_dir" &&
     chmod +x "$install_dir/aws/install" "$install_dir/aws/dist/aws" "$install_dir/aws/dist/aws_completer" &&
     sudo "$install_dir/aws/install" >> "$log" 2>&1; then
    echo "$(date -u +%FT%TZ) installed AWS CLI v2" >> "$log"
  else
    echo "$(date -u +%FT%TZ) AWS CLI install failed" >> "$log"
  fi
  rm -rf "$install_dir"
fi
sync_results() {
  echo "$(date -u +%FT%TZ) sync start" >> "$log"
  if flock "$HOME/ckpt-sync.lock" aws s3 sync "$HOME/results/" "$prefix" --region us-east-2 --exclude '*.tmp' --exclude '*.part' --exclude 'ckpt-sync.log' >> "$log" 2>&1; then
    echo "$(date -u +%FT%TZ) sync success" >> "$log"
  else
    echo "$(date -u +%FT%TZ) sync failed" >> "$log"
  fi
}
echo "$(date -u +%FT%TZ) restore start" >> "$log"
if aws s3 cp "$prefix" "$HOME/results/" --recursive --region us-east-2 --exclude '*.tmp' --exclude '*.part' --exclude 'ckpt-sync.log' >> "$log" 2>&1; then
  echo "$(date -u +%FT%TZ) restore success" >> "$log"
else
  echo "$(date -u +%FT%TZ) restore failed" >> "$log"
fi
# A failed or finished run's terminal markers would end this launch at its first download.
sed -i -E 's/(^|[[:space:]])(ALL_DONE|JOB_FAILED)([[:space:]]|$)/\1previous-\2\3/g' "$HOME/results/progress.txt" 2>/dev/null || true
export CKPT_S3=$1
# Wait for each sync to finish before sleeping; there is never more than one uploader.
( while :; do sleep "$interval"; sync_results; done ) &
sync_pid=$!
bash "$HOME/job.sh" >> "$HOME/results/job.log" 2>&1
job_rc=$?
kill "$sync_pid" 2>/dev/null || true
wait "$sync_pid" 2>/dev/null || true
sync_results
touch "$HOME/ckpt-finished"
exit "$job_rc"
