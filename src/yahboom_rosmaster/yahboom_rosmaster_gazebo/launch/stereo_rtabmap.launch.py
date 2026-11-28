#!/usr/bin/env python3
"""Run RTAB-Map stereo SLAM against the UVC robot camera topics.

Start operating_theatre.launch.py first. The simulator publishes the stereo
images, camera calibration, odometry, and TF tree consumed here.
"""

from pathlib import Path

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.conditions import IfCondition
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    default_database = str(Path.home() / ".ros" / "rtabmap_stereo.db")

    return LaunchDescription([
        DeclareLaunchArgument(
            "database_path",
            default_value=default_database,
            description="RTAB-Map database file",
        ),
        DeclareLaunchArgument(
            "visualization",
            default_value="true",
            description="Start the RTAB-Map visualization window",
        ),
        Node(
            package="rtabmap_slam",
            executable="rtabmap",
            name="rtabmap",
            output="screen",
            parameters=[{
                "use_sim_time": True,
                "frame_id": "base_link",
                "odom_frame_id": "odom",
                "map_frame_id": "map",
                "subscribe_stereo": True,
                "subscribe_rgb": False,
                "subscribe_depth": False,
                "approx_sync": True,
                "approx_sync_max_interval": 0.10,
                "queue_size": 30,
                "wait_for_transform": 0.20,
                "database_path": LaunchConfiguration("database_path"),
                "publish_tf": True,
                "Mem/IncrementalMemory": "true",
                "Mem/InitWMWithAllNodes": "false",
                "RGBD/NeighborLinkRefining": "true",
                "RGBD/ProximityBySpace": "true",
                "RGBD/ProximityPathMaxNeighbors": "10",
                "Vis/MaxFeatures": "1000",
                "Reg/Strategy": "0",
                "Optimizer/Strategy": "0",
                # Build the 2D occupancy grid from the stereo-derived depth.
                "Grid/FromDepth": "true",
                "Grid/MapFrameProjection": "true",
                "Grid/CellSize": "0.05",
                "Grid/RangeMax": "5.0",
                "Grid/MinGroundHeight": "-0.10",
                "Grid/MaxGroundHeight": "0.30",
                "Grid/MaxObstacleHeight": "2.0",
            }],
            remappings=[
                ("left/image_rect", "/stereo/left/image"),
                ("right/image_rect", "/stereo/right/image"),
                ("left/camera_info", "/stereo/left/camera_info"),
                ("right/camera_info", "/stereo/right/camera_info"),
                ("odom", "/odom"),
            ],
        ),
        Node(
            package="rtabmap_viz",
            executable="rtabmap_viz",
            name="rtabmapviz",
            output="screen",
            condition=IfCondition(LaunchConfiguration("visualization")),
            parameters=[{
                "use_sim_time": True,
                "frame_id": "base_link",
                "subscribe_stereo": True,
                "subscribe_rgb": False,
                "subscribe_depth": False,
                "approx_sync": True,
                "queue_size": 30,
            }],
            remappings=[
                ("left/image_rect", "/stereo/left/image"),
                ("right/image_rect", "/stereo/right/image"),
                ("left/camera_info", "/stereo/left/camera_info"),
                ("right/camera_info", "/stereo/right/camera_info"),
            ],
        ),
    ])
