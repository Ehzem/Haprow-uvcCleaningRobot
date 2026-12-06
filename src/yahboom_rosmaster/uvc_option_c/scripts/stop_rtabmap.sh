#!/usr/bin/env bash
# Safely stop the SLAM side (saves the map). Gazebo and RViz keep running.
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$HERE/uvc_env.sh"; source "$HERE/uvc_common.sh"
stop_rtabmap
