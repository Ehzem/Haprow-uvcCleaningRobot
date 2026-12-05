#!/usr/bin/env bash
# CPU profile of the SLAM pipeline. Run inside the container while the launch is running.
#   bash cpu_profile.sh SECONDS OUT_DIR
# Samples every process once per second with top. 100 % = one full core.
SECS=${1:-70}; OUT=${2:-/home/itadmin/cpu_profile}; mkdir -p "$OUT"
# Stops early (and still writes the summary) on SIGTERM/SIGINT, e.g. from run_slam_trial.sh
top -b -d 1 -n "$SECS" -w 512 -c > "$OUT/top_raw.txt" &
TOP_PID=$!
trap 'kill "$TOP_PID" 2>/dev/null' TERM INT
wait "$TOP_PID"; wait "$TOP_PID" 2>/dev/null
trap - TERM INT
SECS=$(grep -c '^top -' "$OUT/top_raw.txt")   # samples actually taken
[ "$SECS" -gt 0 ] || { echo "No samples recorded"; exit 1; }
CORES=$(nproc)
{
echo "Logical cores on this machine: $CORES   samples: $SECS s   (100 % = 1 core)"
printf "%-7s %8s %8s %8s %8s  %s\n" PID AVG_% PEAK_% CORES THREADS COMMAND
awk -v N="$SECS" '$1 ~ /^[0-9]+$/ && NF >= 12 {
    p=$1; s[p]+=$9; if ($9>m[p]) m[p]=$9
    cmd=""; for (i=12; i<=NF && i<=16; i++) cmd=cmd" "$i; c[p]=cmd }
  END { for (p in s) if (s[p]/N >= 0.5) printf "%s %.1f %.1f %s\n", p, s[p]/N, m[p], c[p] }' "$OUT/top_raw.txt" |
  sort -k2 -nr | while read -r p avg pk cmd; do
    thr=$(ps -o nlwp= -p "$p" 2>/dev/null | tr -d ' '); [ -z "$thr" ] && thr="ended"
    printf "%-7s %8s %8s %8.2f %8s  %s\n" "$p" "$avg" "$pk" "$(awk -v a="$avg" 'BEGIN{print a/100}')" "$thr" "${cmd:0:90}"
  done
awk '/^%Cpu/ {gsub(",", " "); for (i=1;i<=NF;i++) if ($(i+1)=="id") {idle+=$i; n++}} END {
  printf "\nWhole machine: average %.1f %% busy = %.2f of %d cores\n", 100-idle/n, (100-idle/n)/100*'"$CORES"', '"$CORES"' }' "$OUT/top_raw.txt"
} | tee "$OUT/cpu_summary.txt"
