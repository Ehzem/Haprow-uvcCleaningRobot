#!/usr/bin/env bash
# RUN 1 - MAPPING: build a new map + export the 3D point cloud.
#   run1_mapping.sh            drive yourself with the keyboard, then press Enter here
#   run1_mapping.sh --auto     SIMULATION ONLY: drive the survey route automatically
#   run1_mapping.sh --live-grid  also show the live 2-D occupancy grid (LiDAR-style view) in RViz;
#                                combine with --auto if wanted (any order)
# Creates ~/.ros/uvc_map_<timestamp>.db (never overwrites) and exports the cloud to
# ~/addison_ws/coverage_backup/uvc_map_<timestamp>/.
set -eo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$HERE/uvc_env.sh"; source "$HERE/uvc_common.sh"
AUTO=false; LIVE_GRID=false
for a in "$@"; do
  case "$a" in
    --auto) AUTO=true ;;
    --live-grid) LIVE_GRID=true ;;
    *) echo "[uvc] unknown option $a (use --auto and/or --live-grid)"; exit 1 ;;
  esac
done
LIVE_RVIZ="$HERE/../config/uvc_option_c_live_grid.rviz"

if rtabmap_running; then echo "[uvc] RTAB-Map is already running. Stop it first: $HERE/stop_rtabmap.sh"; exit 1; fi
STAMP=$(date +%Y%m%d_%H%M%S)
DB="$HOME/.ros/uvc_map_${STAMP}.db"
OUT="$HOME/addison_ws/coverage_backup/uvc_map_${STAMP}"
[ -e "$DB" ] && { echo "[uvc] $DB exists, refusing to overwrite"; exit 1; }

if $LIVE_GRID; then
  start_sim use_rviz:=false   # the live-grid RViz below replaces the default one (if the sim is already up, it is kept)
else
  start_sim
fi
echo "[uvc] RUN 1 mapping into $DB  (log $UVC_RUN_DIR/slam_mapping.log, live_grid=$LIVE_GRID)"
setsid nohup ros2 launch uvc_option_c slam_option_c.launch.py database_path:="$DB" live_grid:=$LIVE_GRID \
  >"$UVC_RUN_DIR/slam_mapping.log" 2>&1 &
if $LIVE_GRID; then
  echo "[uvc] opening live 2-D grid view: $LIVE_RVIZ"
  setsid nohup rviz2 -d "$LIVE_RVIZ" --ros-args -p use_sim_time:=true >"$UVC_RUN_DIR/rviz_live_grid.log" 2>&1 &
fi
for i in $(seq 1 60); do timeout 3 ros2 topic echo /info --once >/dev/null 2>&1 && break; sleep 2; done

if $AUTO; then
  if [ "$(ros2 topic info /cmd_vel | awk '/Publisher count/{print $3}')" != "0" ]; then
    echo "[uvc] another /cmd_vel publisher is running (keyboard?). Close it and rerun."; stop_rtabmap; exit 1
  fi
  echo "[uvc] driving the survey route (SIMULATION ONLY, ground-truth steering)..."
  python3 "$HERE/survey_driver_gt.py" "$UVC_RUN_DIR/survey_drive.log" "$UVC_RUN_DIR/survey_gt_track.log" || \
    echo "[uvc] survey driver stopped early, see $UVC_RUN_DIR/survey_drive.log (map so far is kept)"
else
  echo
  echo "Drive the robot around the whole theatre in another terminal:"
  echo "  source $HERE/uvc_env.sh && ros2 run uvc_robot_description uvc_keyboard --linear-speed 0.10 --angular-speed 0.20"
  echo "Go slowly, spin 360 deg at several spots, and return to the start for a loop closure."
  read -r -p "Press Enter here when you have finished driving (close the keyboard first)... " _
fi

stop_rtabmap
echo "$DB" > "$UVC_LATEST_MAP_FILE"
echo "[uvc] map saved: $DB  ($(du -h "$DB" | cut -f1))"

mkdir -p "$OUT"
echo "[uvc] exporting the 3D point cloud to $OUT (works on a copy of the map)..."
cp "$DB" "$UVC_RUN_DIR/export_copy.db"
# Note: rtabmap-export --noise_radius crashes on NaN points, so it is not used.
rtabmap-export --cloud --voxel 0.01 --max_range 3.0 \
  --output_dir "$OUT" --output uvc_cloud "$UVC_RUN_DIR/export_copy.db" >"$OUT/export.log" 2>&1 \
  && echo "[uvc] cloud exported: $(ls "$OUT"/*.ply 2>/dev/null | tr '\n' ' ')" \
  || echo "[uvc] export failed, see $OUT/export.log (the map itself is safe)"
rm -f "$UVC_RUN_DIR/export_copy.db"
echo "[uvc] RUN 1 done. Next: $HERE/run2_localization.sh"
