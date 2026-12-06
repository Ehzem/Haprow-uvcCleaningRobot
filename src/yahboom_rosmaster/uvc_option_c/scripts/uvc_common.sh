# Helpers for run1/run2 (sourced).
sim_running() { pgrep -f 'sim_option_c.launch.py' >/dev/null; }
rtabmap_running() { pgrep -f 'rtabmap_slam/rtabmap' >/dev/null; }

start_sim() {
  if sim_running; then echo "[uvc] simulation already running"; return; fi
  echo "[uvc] starting simulation (Gazebo + RViz), log $UVC_RUN_DIR/sim.log"
  setsid nohup ros2 launch uvc_option_c sim_option_c.launch.py "$@" >"$UVC_RUN_DIR/sim.log" 2>&1 &
  for i in $(seq 1 120); do
    if timeout 3 ros2 topic echo /clock --once >/dev/null 2>&1 \
       && timeout 5 ros2 topic echo /stereo/left/image --once --no-arr >/dev/null 2>&1; then
      echo "[uvc] simulation ready"; return; fi
    sleep 2
  done
  echo "[uvc] WARNING: simulation not ready after 4 min, check $UVC_RUN_DIR/sim.log"
}

# Save RTAB-Map safely: SIGINT to the rtabmap process itself (ros2 launch would
# kill it 5 s after Ctrl-C and cut the save short), then stop the rest.
stop_rtabmap() {
  local pids; pids=$(pgrep -f 'rtabmap_slam/rtabmap' || true)
  if [ -z "$pids" ]; then echo "[uvc] rtabmap not running"; else
    echo "[uvc] saving map (SIGINT to rtabmap $pids), please wait..."
    kill -INT $pids
    for i in $(seq 1 600); do rtabmap_running || break; sleep 1; done
    if rtabmap_running; then echo "[uvc] ERROR: rtabmap still saving after 10 min; NOT killing it"; return 1; fi
    echo "[uvc] rtabmap exited"
  fi
  pkill -INT -f 'slam_option_c.launch.py' 2>/dev/null || true
  sleep 3
  pkill -INT -f 'ekf_node|stereo_odometry|wheel_odom_covariance|rtabmap_viz' 2>/dev/null || true
}
