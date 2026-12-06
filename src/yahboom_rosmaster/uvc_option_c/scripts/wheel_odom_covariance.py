#!/usr/bin/env python3
"""Republish Gazebo DiffDrive wheel odometry with a usable covariance.

Gazebo's DiffDrive system computes /odom from the wheel joint motion using the
wheel radius (0.08 m) and separation (0.32044 m), but the bridged message has an
all-zero covariance. robot_localization needs non-zero variances for the fused
fields, so this node fills them in and republishes on /wheel/odom.

Yaw-rate correction (measured 2026-12-05 against Gazebo ground truth): commanding
0.30 rad/s in place, the wheels report 0.300 rad/s but the robot turns only ~0.246
rad/s (wheel odom 167.1 deg vs true 140.7 deg over the same spin, two runs; stereo
VO 137-138 deg). Linear speed is correct. The geometry matches the URDF, so this
is wheel scrub/slip in simulation. yaw_scale multiplies the reported yaw rate, and
vyaw_var is kept large so the EKF takes its yaw rate mainly from stereo VO.

Parameters (ROS): vx_var, vy_var, vyaw_var, yaw_scale, input_topic, output_topic.
"""
import rclpy
from nav_msgs.msg import Odometry
from rclpy.node import Node

BIG = 1e6  # fields the EKF does not fuse


class WheelOdomCovariance(Node):
    def __init__(self):
        super().__init__('wheel_odom_covariance')
        self.declare_parameter('input_topic', '/wheel/odom_raw')
        self.declare_parameter('output_topic', '/wheel/odom')
        self.declare_parameter('odom_frame', 'odom')
        self.declare_parameter('base_frame', 'base_footprint')
        # Standard deviations: 0.03 m/s forward, 0.01 m/s sideways, 0.30 rad/s yaw
        # (yaw deliberately loose: wheel yaw rate is biased, see module docstring).
        self.declare_parameter('vx_var', 0.03 ** 2)
        self.declare_parameter('vy_var', 0.01 ** 2)
        self.declare_parameter('vyaw_var', 0.30 ** 2)
        self.declare_parameter('yaw_scale', 0.842)  # 140.7 / 167.1, measured
        p = lambda n: self.get_parameter(n).value
        self.frames = (p('odom_frame'), p('base_frame'))
        self.yaw_scale = float(p('yaw_scale'))
        twist = [0.0] * 36
        for i in range(6):
            twist[i * 7] = BIG
        twist[0], twist[7], twist[35] = p('vx_var'), p('vy_var'), p('vyaw_var')
        self.twist_cov = twist
        pose = [0.0] * 36
        for i in range(6):
            pose[i * 7] = BIG
        self.pose_cov = pose
        self.pub = self.create_publisher(Odometry, p('output_topic'), 20)
        self.create_subscription(Odometry, p('input_topic'), self.cb, 20)
        self.get_logger().info(
            f"{p('input_topic')} -> {p('output_topic')} "
            f"(frames {self.frames[0]} -> {self.frames[1]}, yaw_scale {self.yaw_scale})")

    def cb(self, msg: Odometry):
        msg.header.frame_id, msg.child_frame_id = self.frames
        msg.pose.covariance = self.pose_cov
        msg.twist.covariance = self.twist_cov
        msg.twist.twist.angular.z *= self.yaw_scale
        self.pub.publish(msg)


def main():
    rclpy.init()
    node = WheelOdomCovariance()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
