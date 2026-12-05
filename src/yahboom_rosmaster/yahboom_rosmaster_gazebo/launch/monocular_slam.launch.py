#!/usr/bin/env python3
"""Launch the UVC Gazebo scene with live monocular ORB-SLAM3."""

import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import AppendEnvironmentVariable, DeclareLaunchArgument, IncludeLaunchDescription, OpaqueFunction
from launch.conditions import UnlessCondition
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    gazebo_share = get_package_share_directory('yahboom_rosmaster_gazebo')
    gz_package = get_package_share_directory('ros_gz_sim')
    description_package = get_package_share_directory('uvc_robot_description')
    orb_share = get_package_share_directory('orb_slam3_ros')
    settings_file = os.path.join(gazebo_share, 'config', 'orbslam3_mono.yaml')
    vocabulary_file = os.path.join(orb_share, 'Vocabulary', 'ORBvoc.txt')

    args = [
        DeclareLaunchArgument('headless', default_value='false'),
        DeclareLaunchArgument('use_rviz', default_value='true'),
        DeclareLaunchArgument('x', default_value='0.0'),
        DeclareLaunchArgument('y', default_value='0.0'),
        DeclareLaunchArgument('z', default_value='0.02'),
        DeclareLaunchArgument('yaw', default_value='0.0'),
        DeclareLaunchArgument(
            'world',
            default_value='operating_theatre_textured.world'),
    ]

    def start_gazebo_with_resolved_world(context):
        world_value = LaunchConfiguration('world').perform(context)
        world_path = (world_value if os.path.isabs(world_value) else
                      os.path.join(gazebo_share, 'worlds', world_value))
        return [IncludeLaunchDescription(
            PythonLaunchDescriptionSource(os.path.join(gz_package, 'launch/gz_sim.launch.py')),
            launch_arguments={
                'gz_args': ['-r -s -v 3 ', world_path],
            }.items(),
        )]

    # Copied from operating_theatre.launch.py (a05e0b7...); keep in sync.
    gazebo_actions = [
        AppendEnvironmentVariable('GZ_SIM_RESOURCE_PATH', os.path.join(gazebo_share, 'models')),
        OpaqueFunction(function=start_gazebo_with_resolved_world),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(os.path.join(gz_package, 'launch/gz_sim.launch.py')),
            launch_arguments={'gz_args': '-g'}.items(),
            condition=UnlessCondition(LaunchConfiguration('headless')),
        ),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(os.path.join(
                description_package, 'launch/robot_state_publisher.launch.py')),
            launch_arguments={
                'use_sim_time': 'true',
                'use_rviz': LaunchConfiguration('use_rviz'),
            }.items(),
        ),
        Node(
            package='ros_gz_sim', executable='create', output='screen',
            arguments=[
                '-topic', '/robot_description', '-name', 'uvc_robot',
                '-x', LaunchConfiguration('x'), '-y', LaunchConfiguration('y'),
                '-z', LaunchConfiguration('z'), '-Y', LaunchConfiguration('yaw'),
            ]),
        Node(
            package='ros_gz_bridge', executable='parameter_bridge', output='screen',
            parameters=[{
                'config_file': os.path.join(
                    gazebo_share, 'config/uvc_robot_bridge.yaml'),
            }]),
        Node(
            package='ros_gz_bridge',
            executable='parameter_bridge',
            name='mono_camera_info_bridge',
            arguments=['/mono/rgbd/camera_info@sensor_msgs/msg/CameraInfo[gz.msgs.CameraInfo'],
            output='screen',
        ),
        Node(
            package='ros_gz_image',
            executable='image_bridge',
            name='mono_rgb_image_bridge',
            arguments=['/mono/rgbd/image'],
            parameters=[{'use_sim_time': True}],
            output='screen',
        ),
        Node(
            package='ros_gz_image',
            executable='image_bridge',
            name='mono_ground_truth_depth_bridge',
            arguments=['/mono/rgbd/depth_image'],
            parameters=[{'use_sim_time': True}],
            output='screen',
        ),
    ]

    return LaunchDescription(args + gazebo_actions + [
        Node(
            package='orb_slam3_ros',
            executable='orb_slam3_ros_mono',
            name='orb_slam3_mono',
            namespace='orb_slam3',
            output='screen',
            parameters=[{
                'voc_file': vocabulary_file,
                'settings_file': settings_file,
                'world_frame_id': 'map',
            }],
            remappings=[('image_raw', '/mono/rgbd/image')],
        ),
    ])
