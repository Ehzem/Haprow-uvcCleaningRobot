# uvc_option_c: wheel + stereo F2M EKF -> RTAB-Map

No IMU, no lidar. Original packages and launch files are unchanged; this package
adds a parallel pipeline.

```
wheel odometry (Gazebo DiffDrive, r=0.08 m, L=0.32044 m) -> /wheel/odom_raw
  -> wheel_odom_covariance.py -> /wheel/odom ------------------------+
stereo 640x360 @15 Hz -> rtabmap_odom/stereo_odometry (F2M) -> /stereo/vo
                                                                     +-> robot_localization EKF
                                                                         -> /odometry/filtered + TF odom->base_footprint
stereo + /odometry/filtered -> rtabmap_slam -> TF map->odom, /cloud_map, /map, /localization_pose
```

## Two-run workflow (simulation)

Run the scripts from the source folder (they find everything themselves):

```bash
cd ~/addison_ws/src/yahboom_rosmaster/uvc_option_c/scripts
./run1_mapping.sh --auto     # RUN 1: build the map + export the 3D cloud (auto survey route)
./run1_mapping.sh            # ... or drive yourself with the keyboard, press Enter when done
./run2_localization.sh       # RUN 2: localization only, on the map from run 1
./stop_rtabmap.sh            # stop SLAM safely (Gazebo/RViz keep running)
```

- Run 1 writes `~/.ros/uvc_map_<timestamp>.db` (never overwrites) and the cloud to
  `~/addison_ws/coverage_backup/uvc_map_<timestamp>/`.
- Run 2 works on a copy `<map>_loc_<timestamp>.db`, so the saved map never changes.
- Always stop with `stop_rtabmap.sh`: it signals the rtabmap process itself and waits
  for the save. Ctrl-C on `ros2 launch` kills it after 5 s and can corrupt the save.
- Logs: `/tmp/uvc_option_c_run/`.
- `--auto` and `survey_driver_gt.py` are SIMULATION ONLY (they steer with Gazebo's true pose).
  `yaw_scale=0.842` in `wheel_odom_covariance.py` is also a sim-only correction.

## Run manually (native build)

```bash
cd ~/addison_ws
source /opt/ros/jazzy/setup.bash
colcon --log-base .native-log build --build-base .native-build --install-base .native-install \
  --packages-select uvc_option_c uvc_robot_description --symlink-install
source .native-install/setup.bash
export ROS_DOMAIN_ID=78 GZ_PARTITION=uvc_option_c

# Terminal 1: simulation (textured theatre)
ros2 launch uvc_option_c sim_option_c.launch.py
# Terminal 2: VO + EKF + RTAB-Map (new database ~/.ros/rtabmap_option_c.db)
ros2 launch uvc_option_c slam_option_c.launch.py
# Terminal 3: drive slowly
ros2 run uvc_robot_description uvc_keyboard --linear-speed 0.10 --angular-speed 0.20
```

In RViz set Fixed Frame `map` and add PointCloud2 `/cloud_map` and Map `/map`.
Localization against a saved map: `slam_option_c.launch.py localization:=true`.

## Checks
- `ros2 topic hz /stereo/left/image` ~15 Hz
- `ros2 topic echo /stereo/vo --once` (twist with finite covariance)
- `ros2 topic echo /odometry/filtered --once`
- `ros2 run tf2_ros tf2_echo odom base_footprint` (published only by the EKF)

## Why the walls bent before
Plain grey walls give stereo no texture to match, so disparity was wrong or missing
and the cloud smeared into curved fans. `models/operating_theatre_textures` adds
visual-only textured panels in front of the walls and on the floor (no collisions).
