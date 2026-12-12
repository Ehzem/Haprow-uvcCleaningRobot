# Shared environment for the two-run workflow (source, do not execute).
set +u
source /opt/ros/jazzy/setup.bash
UVC_WORKSPACE="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
if [[ -f "$UVC_WORKSPACE/.native-install/uvc_option_c/share/uvc_option_c/package.xml" ]]; then
  source "$UVC_WORKSPACE/.native-install/setup.bash"
else
  source "$UVC_WORKSPACE/install/setup.bash"
fi
export ROS_DOMAIN_ID="${ROS_DOMAIN_ID:-78}"
export ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST
export GZ_PARTITION="${GZ_PARTITION:-uvc_operating_theatre}"
export UVC_RUN_DIR="${UVC_RUN_DIR:-/tmp/uvc_option_c_run}"
export UVC_LATEST_MAP_FILE="$HOME/.ros/uvc_option_c_latest_map.txt"
mkdir -p "$UVC_RUN_DIR"
