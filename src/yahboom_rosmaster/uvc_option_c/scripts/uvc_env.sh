# Shared environment for the two-run workflow (source, do not execute).
set +u
source /opt/ros/jazzy/setup.bash
source "$HOME/addison_ws/.native-install/setup.bash"
export ROS_DOMAIN_ID="${ROS_DOMAIN_ID:-78}"
export ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST
export GZ_PARTITION="${GZ_PARTITION:-uvc_operating_theatre}"
export UVC_RUN_DIR="${UVC_RUN_DIR:-/tmp/uvc_option_c_run}"
export UVC_LATEST_MAP_FILE="$HOME/.ros/uvc_option_c_latest_map.txt"
mkdir -p "$UVC_RUN_DIR"
