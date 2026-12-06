#!/usr/bin/env bash
# RUN 2 - LOCALIZATION ONLY on a saved map (no new map is built).
#   run2_localization.sh                 use the map from the last run 1
#   run2_localization.sh /path/map.db    use a specific map
# Works on a copy (<map>_loc_<timestamp>.db) so the saved map is never changed.
set -eo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$HERE/uvc_env.sh"; source "$HERE/uvc_common.sh"
MAP="${1:-$(cat "$UVC_LATEST_MAP_FILE" 2>/dev/null || true)}"
[ -f "$MAP" ] || { echo "[uvc] no map given and none recorded by run 1"; exit 1; }
if rtabmap_running; then echo "[uvc] RTAB-Map is already running. Stop it first: $HERE/stop_rtabmap.sh"; exit 1; fi
COPY="${MAP%.db}_loc_$(date +%Y%m%d_%H%M%S).db"
cp "$MAP" "$COPY"
start_sim
echo "[uvc] RUN 2 localization on $COPY  (log $UVC_RUN_DIR/slam_localization.log)"
setsid nohup ros2 launch uvc_option_c slam_option_c.launch.py localization:=true \
  database_path:="$COPY" >"$UVC_RUN_DIR/slam_localization.log" 2>&1 &
for i in $(seq 1 60); do timeout 3 ros2 topic echo /localization_pose --once >/dev/null 2>&1 && break; sleep 2; done
echo
echo "Localization running. In RViz: Fixed Frame map, PointCloud2 /cloud_map, Map /map."
echo "Drive: source $HERE/uvc_env.sh && ros2 run uvc_robot_description uvc_keyboard --linear-speed 0.10 --angular-speed 0.20"
echo "Stop:  $HERE/stop_rtabmap.sh"
