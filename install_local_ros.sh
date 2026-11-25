#!/usr/bin/env bash
set -euo pipefail

WORKSPACE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [[ "$(id -u)" -eq 0 ]]; then
  SUDO=()
else
  SUDO=(sudo)
fi

if ! command -v apt-get >/dev/null 2>&1; then
  echo "This script requires Ubuntu/Debian apt packages." >&2
  exit 1
fi

"${SUDO[@]}" apt-get update
"${SUDO[@]}" apt-get install -y --no-install-recommends \
  build-essential \
  cmake \
  git \
  less \
  nano \
  ninja-build \
  pkg-config \
  python3-colcon-common-extensions \
  python3-matplotlib \
  python3-rosdep \
  python3-vcstool \
  tmux \
  tini \
  xauth \
  xvfb \
  libegl1 \
  libgl1 \
  libgl1-mesa-dri \
  libglx-mesa0 \
  libxkbcommon-x11-0 \
  mesa-utils \
  mesa-vulkan-drivers \
  ros-jazzy-desktop \
  ros-jazzy-ros-gz \
  ros-jazzy-rmw-cyclonedds-cpp \
  ros-jazzy-teleop-twist-keyboard \
  ros-jazzy-rtabmap-ros

if [[ ! -f /etc/ros/rosdep/sources.list.d/20-default.list ]]; then
  "${SUDO[@]}" rosdep init
fi
rosdep update

# ROS setup files intentionally read some optional variables before defining
# them. Disable nounset only while sourcing the ROS environment.
set +u
source /opt/ros/jazzy/setup.bash
set -u
rosdep install \
  --from-paths "${WORKSPACE}/src" \
  --ignore-src \
  --rosdistro jazzy \
  -y

cd "${WORKSPACE}"
# Do not let the old Docker-generated install tree become an underlay.
unset AMENT_PREFIX_PATH COLCON_PREFIX_PATH CMAKE_PREFIX_PATH
rm -rf "${WORKSPACE}/.native-build" \
       "${WORKSPACE}/.native-install" \
       "${WORKSPACE}/.native-log"

set +u
source /opt/ros/jazzy/setup.bash
set -u
colcon \
  --log-base "${WORKSPACE}/.native-log" \
  build \
  --build-base "${WORKSPACE}/.native-build" \
  --install-base "${WORKSPACE}/.native-install" \
  --symlink-install \
  --executor sequential \
  --cmake-args -DCMAKE_BUILD_TYPE=Release

echo
echo "Local ROS workspace build completed."
echo "Run: source /opt/ros/jazzy/setup.bash"
echo "Then: source ${WORKSPACE}/.native-install/setup.bash"
