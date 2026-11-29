#!/usr/bin/env bash
set -e
source /etc/addison_ws.bash
export LIBGL_ALWAYS_SOFTWARE=1
export QT_QPA_PLATFORM=xcb
export ROS_DOMAIN_ID="${SMOKE_ROS_DOMAIN_ID:-79}"
export GZ_PARTITION="addison_monocular_slam_$$"
exec xvfb-run -a python3 /usr/local/lib/addison-monocular-slam-test.py
