#!/usr/bin/env bash
set -u

usage() {
    echo "Usage: $0 RUN_NAME [--auto] [--seconds N]" >&2
}

if (($# < 1)); then
    usage
    exit 2
fi

RUN_NAME=$1
shift
AUTO=false
PROFILE_SECONDS=3600
SECONDS_SET=false
while (($#)); do
    case $1 in
        --auto)
            AUTO=true
            shift
            ;;
        --seconds)
            (($# >= 2)) || { usage; exit 2; }
            PROFILE_SECONDS=$2
            SECONDS_SET=true
            shift 2
            ;;
        *)
            usage
            exit 2
            ;;
    esac
done

if $AUTO && ! $SECONDS_SET; then
    PROFILE_SECONDS=62
fi

[[ $RUN_NAME != */* && $RUN_NAME != .* && -n $RUN_NAME ]] || {
    echo "RUN_NAME must be a non-empty directory name without '/' or a leading '.'" >&2
    exit 2
}
[[ $PROFILE_SECONDS =~ ^[1-9][0-9]*$ ]] || {
    echo "--seconds must be a positive integer" >&2
    exit 2
}

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
RUN_DIR="$HOME/$RUN_NAME"
if [[ -e $RUN_DIR ]]; then
    echo "Refusing to overwrite existing run directory: $RUN_DIR" >&2
    exit 1
fi

if ! ros2 topic list 2>/dev/null | grep -Fxq '/orb_slam3/slam_status'; then
    echo "ORB-SLAM3 is not running: /orb_slam3/slam_status was not found." >&2
    exit 1
fi

mkdir -p "$RUN_DIR/cpu"
RECORDER_PID=''
CPU_PID=''
CMD_PID=''
CLEANED=0

publish_zero() {
    ros2 topic pub --once /cmd_vel geometry_msgs/msg/Twist \
        "{}" \
        >/dev/null 2>&1 || true
}

cleanup() {
    ((CLEANED)) && return
    CLEANED=1
    set +e
    if [[ -n $CMD_PID ]]; then
        kill -TERM "$CMD_PID" 2>/dev/null
        wait "$CMD_PID" 2>/dev/null
        CMD_PID=''
    fi
    publish_zero
    if [[ -n $CPU_PID ]]; then
        kill -TERM "$CPU_PID" 2>/dev/null
    fi
    if [[ -n $RECORDER_PID ]] && kill -0 "$RECORDER_PID" 2>/dev/null; then
        kill -INT "$RECORDER_PID" 2>/dev/null
        for _ in {1..100}; do
            kill -0 "$RECORDER_PID" 2>/dev/null || break
            sleep 0.1
        done
        if kill -0 "$RECORDER_PID" 2>/dev/null; then
            kill -TERM "$RECORDER_PID" 2>/dev/null
        fi
        wait "$RECORDER_PID" 2>/dev/null
    fi
    if [[ -n $CPU_PID ]]; then
        wait "$CPU_PID" 2>/dev/null
    fi
}
trap cleanup EXIT INT TERM

python3 "$SCRIPT_DIR/slam_eval_recorder.py" --ros-args \
    -p use_sim_time:=true -p "out_dir:=$RUN_DIR" &
RECORDER_PID=$!
bash "$SCRIPT_DIR/cpu_profile.sh" "$PROFILE_SECONDS" "$RUN_DIR/cpu" &
CPU_PID=$!

publish_for() {
    local linear_x=$1
    local angular_z=$2
    local duration=$3
    timeout "$duration" ros2 topic pub -r 5 /cmd_vel geometry_msgs/msg/Twist \
        "{linear: {x: $linear_x, y: 0.0, z: 0.0}, angular: {x: 0.0, y: 0.0, z: $angular_z}}" \
        >/dev/null 2>&1 &
    CMD_PID=$!
    sleep "$duration"
    wait "$CMD_PID" 2>/dev/null || true
    CMD_PID=''
}

if $AUTO; then
    echo "WARNING: --auto is valid only for the default theatre spawn pose x=0, y=0, z=0.02, yaw=0."
    publish_for 0.1 0.0 6
    publish_for 0.1 0.1 6
    publish_for 0.1 -0.1 12
    publish_for 0.1 0.1 6
    publish_for -0.1 0.0 20
else
    cat <<'EOF'
Manual mode: drive the robot in the launch terminal using another container tab.
Drive command:
  ros2 run teleop_twist_keyboard teleop_twist_keyboard

Press Ctrl+C here when the trial is complete. The script will publish a zero
Twist and stop the recorder cleanly.
EOF
    wait "$RECORDER_PID"
fi

echo "Trial output files:"
find "$RUN_DIR" -maxdepth 2 -type f -printf '  %p\n' | sort
CONTAINER_ID=$(hostname)
cat <<EOF

Run these exact commands on the laptop after leaving the container:
  docker cp ${CONTAINER_ID}:${RUN_DIR} ./${RUN_NAME}
  python3 scripts/analyse_slam_run.py ./${RUN_NAME}

The container is disposable (--rm); copy the results before exiting.
EOF
