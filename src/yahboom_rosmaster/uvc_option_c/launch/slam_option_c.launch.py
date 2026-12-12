#!/usr/bin/env python3
"""Option C: wheel odometry + stereo F2M visual odometry -> EKF -> RTAB-Map.

    wheel (/wheel/odom_raw) -> wheel_odom_covariance -> /wheel/odom  --+
                                                                       +--> EKF -> /odometry/filtered
    stereo images -> stereo_odometry (F2M, no TF) -> /stereo/vo   ------+        + TF odom->base_footprint
    stereo images + /odometry/filtered -> rtabmap -> map->odom TF, /cloud_map, /map, /localization_pose

Start sim_option_c.launch.py first. A new database is created if database_path does
not exist; an existing one is reopened (never deleted by this launch).
  mapping:       ros2 launch uvc_option_c slam_option_c.launch.py
  localization:  ros2 launch uvc_option_c slam_option_c.launch.py localization:=true
"""
import os
from pathlib import Path
from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction
from launch.conditions import IfCondition
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node

STEREO_REMAPS = [
    ('left/image_rect', '/stereo/left/image'),
    ('right/image_rect', '/stereo/right/image'),
    ('left/camera_info', '/stereo/left/camera_info'),
    ('right/camera_info', '/stereo/right/camera_info'),
]

# Shared stereo settings. Simulation images have no distortion, so they are
# already "rectified". 15 cm baseline, 640x360 @ 15 Hz.
COMMON = {
    'use_sim_time': True,
    'frame_id': 'base_footprint',
    'approx_sync': True,
    'approx_sync_max_interval': 0.02,
    'wait_for_transform': 0.2,
    'Reg/Force3DoF': 'true',          # ground robot: x, y, yaw only
    'Vis/MaxFeatures': '1000',
    'Vis/MinInliers': '15',
    'GFTT/MinDistance': '5',
    'GFTT/QualityLevel': '0.001',
}


def setup(context):
    localization = LaunchConfiguration('localization').perform(context).lower() == 'true'
    live_grid = LaunchConfiguration('live_grid').perform(context).lower() == 'true'
    db = os.path.expanduser(LaunchConfiguration('database_path').perform(context))
    if localization and not Path(db).is_file():
        raise RuntimeError(f'Localization requires an existing mapping database: {db}')
    Path(db).parent.mkdir(parents=True, exist_ok=True)
    pkg = get_package_share_directory('uvc_option_c')

    wheel = Node(
        package='uvc_option_c', executable='wheel_odom_covariance.py',
        name='wheel_odom_covariance', output='screen',
        parameters=[{'use_sim_time': True}])

    stereo_vo = Node(
        package='rtabmap_odom', executable='stereo_odometry', name='stereo_odometry',
        output='screen',
        parameters=[COMMON, {
            'odom_frame_id': 'odom',
            'approx_sync': False,             # pair only the same simulated exposure
            'publish_tf': False,               # the EKF owns odom -> base_footprint
            'publish_null_when_lost': False,   # do not feed zero motion to the EKF
            'Odom/Strategy': '0',              # 0 = Frame-to-Map (F2M)
            'Odom/Holonomic': 'false',
            'Odom/ResetCountdown': '1',        # recover automatically if tracking is lost
            'Odom/KeyFrameThr': '0.3',
            'OdomF2M/MaxSize': '2000',
        }],
        remappings=STEREO_REMAPS + [('odom', '/stereo/vo')])

    ekf = Node(
        package='robot_localization', executable='ekf_node', name='ekf_filter_node',
        output='screen',
        parameters=[os.path.join(pkg, 'config', 'ekf_option_c.yaml')])

    # Exact left/right pairing. The rtabmap node ignores approx_sync_max_interval, so with
    # approx_sync it paired left/right images up to one frame (1/15 s) apart when the bridges
    # dropped frames; while turning that skews disparity by ~5 px and bends walls into arcs.
    # stereo_sync pairs only identical stamps and publishes one rtabmap_msgs/RGBDImage.
    stereo_sync = Node(
        package='rtabmap_sync', executable='stereo_sync', name='stereo_sync', output='screen',
        parameters=[{'use_sim_time': True, 'approx_sync': False, 'topic_queue_size': 10, 'sync_queue_size': 30}],
        remappings=STEREO_REMAPS + [('rgbd_image', '/stereo/rgbd_image')])

    slam = {
        'subscribe_stereo': False,
        'subscribe_depth': False,
        'subscribe_rgbd': True,          # synced stereo pair from stereo_sync (left + right)
        'rgbd_cameras': 1,
        'subscribe_odom': True,
        'odom_frame_id': '',          # read odometry (with EKF covariance) from the topic
        'map_frame_id': 'map',
        'publish_tf': True,
        'database_path': db,
        'sync_queue_size': 30,
        'topic_queue_size': 10,
        'approx_sync_max_interval': 0.05,
        # Graph / memory
        'Rtabmap/DetectionRate': '2',
        'RGBD/LinearUpdate': '0.05',     # add a node only after 5 cm ...
        'RGBD/AngularUpdate': '0.05',    # ... or ~3 degrees of motion
        'RGBD/NeighborLinkRefining': 'true',
        'RGBD/ProximityBySpace': 'true',
        'RGBD/OptimizeMaxError': '3',
        'Kp/MaxFeatures': '500',
        'Mem/IncrementalMemory': 'false' if localization else 'true',
        'Mem/InitWMWithAllNodes': 'true' if localization else 'false',
        # Dense stereo for the 3D cloud / grid
        'Stereo/DenseStrategy': '1',     # SGBM
        'StereoSGBM/NumDisparities': '128',   # nearest depth ~0.55 m
        'StereoSGBM/BlockSize': '5',
        'StereoSGBM/UniquenessRatio': '10',
        'StereoSGBM/SpeckleWindowSize': '100',
        'StereoSGBM/SpeckleRange': '2',
        'StereoSGBM/Disp12MaxDiff': '1',
        # Occupancy grid + 3D cloud
        'Grid/Sensor': '1',
        'Grid/3D': 'true',
        'Grid/RayTracing': 'true',
        'Grid/CellSize': '0.05',
        'Grid/RangeMax': '3.5',          # stereo depth error grows with distance squared
        'Grid/DepthDecimation': '2',
        'Grid/MaxGroundHeight': '0.05',
        'Grid/MaxObstacleHeight': '2.6',
        'Grid/NoiseFilteringRadius': '0.1',
        'Grid/NoiseFilteringMinNeighbors': '5',
    }
    if live_grid:
        # Live 2-D occupancy grid (LiDAR-style view): flat 2-D projection of the robot's height band
        # with ray tracing so the floor between robot and walls fills in as free space.
        slam.update({
            'Grid/3D': 'false',
            'Grid/RayTracing': 'true',
            'Grid/RangeMax': '3.0',
            'Grid/CellSize': '0.05',
            'Grid/MinGroundHeight': '-0.10',   # ignore everything below: removes the false floor (~-0.35 m)
            'Grid/MaxGroundHeight': '0.05',    # floor band -> free space
            'Grid/MaxObstacleHeight': '1.95',  # robot height; ceiling lamps etc. ignored
            'Grid/NormalsSegmentation': 'false',
        })

    rtabmap = Node(
        package='rtabmap_slam', executable='rtabmap', name='rtabmap', output='screen',
        parameters=[COMMON, slam],
        remappings=[('rgbd_image', '/stereo/rgbd_image'), ('odom', '/odometry/filtered')])

    viz = Node(
        package='rtabmap_viz', executable='rtabmap_viz', name='rtabmap_viz', output='screen',
        parameters=[COMMON, {'subscribe_stereo': True, 'subscribe_odom': True,
                             'odom_frame_id': ''}],
        remappings=STEREO_REMAPS + [('odom', '/odometry/filtered')],
        condition=IfCondition(LaunchConfiguration('rtabmap_viz')))

    print(f"[uvc_option_c] live_grid={live_grid}")
    print(f"[uvc_option_c] {'LOCALIZATION' if localization else 'MAPPING'} "
          f"database: {db} ({'exists' if Path(db).exists() else 'new'})")
    return [wheel, stereo_vo, ekf, stereo_sync, rtabmap, viz]


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument('database_path', default_value='~/.ros/rtabmap_option_c.db'),
        DeclareLaunchArgument('localization', default_value='false'),
        DeclareLaunchArgument('rtabmap_viz', default_value='false'),
        DeclareLaunchArgument('live_grid', default_value='false',
                              description='2-D ray-traced grid in the robot height band (for the live grid view)'),
        OpaqueFunction(function=setup),
    ])
