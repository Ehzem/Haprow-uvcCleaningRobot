#!/usr/bin/env python3
"""Record monocular ORB-SLAM3 output against Gazebo wheel odometry for offline evaluation.

Run inside the container while monocular_slam.launch.py is running:

  python3 slam_eval_recorder.py --ros-args -p use_sim_time:=true -p out_dir:=/home/itadmin/slam_run1

Drive the robot, then stop with Ctrl+C. Output files in out_dir:
  pairs.csv              one row per ORB-SLAM3 pose, paired with the wheel-odometry pose
                         at the same time (reference camera position computed from /odom)
  status.csv             every /orb_slam3/slam_status message (tracking state, map id)
  map_points_map<N>.ply  latest ORB-SLAM3 map points for each map id (unscaled ORB units)

Reference trajectory: Gazebo DiffDrive /odom on a flat floor with no wheel slip, shifted to
the mono camera position (camera offset from base_footprint, parameters cam_x/cam_y/cam_z).
"""

import csv
import math
import os

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.clock import Clock
from geometry_msgs.msg import PoseStamped
from nav_msgs.msg import Odometry
from sensor_msgs.msg import PointCloud2
from sensor_msgs_py import point_cloud2
from orb_slam3_msgs.msg import SlamStatus


def stamp_to_sec(stamp):
    return stamp.sec + stamp.nanosec * 1e-9


def yaw_from_quaternion(q):
    return math.atan2(2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z))


class SlamEvalRecorder(Node):

    def __init__(self):
        super().__init__('slam_eval_recorder')
        self.declare_parameter('out_dir', '/home/itadmin/slam_run')
        self.declare_parameter('cam_x', 0.270)
        self.declare_parameter('cam_y', 0.0)
        self.declare_parameter('cam_z', 1.940)
        self.declare_parameter('max_odom_age', 0.1)

        self.out_dir = str(self.get_parameter('out_dir').value)
        self.cam = (float(self.get_parameter('cam_x').value),
                    float(self.get_parameter('cam_y').value),
                    float(self.get_parameter('cam_z').value))
        self.max_odom_age = float(self.get_parameter('max_odom_age').value)
        os.makedirs(self.out_dir, exist_ok=True)

        self.pairs_file = open(os.path.join(self.out_dir, 'pairs.csv'), 'w', newline='')
        self.pairs = csv.writer(self.pairs_file)
        self.pairs.writerow(['t', 'map_id', 'tracking_state',
                             'est_x', 'est_y', 'est_z', 'est_qx', 'est_qy', 'est_qz', 'est_qw',
                             'gt_x', 'gt_y', 'gt_z', 'gt_yaw', 'odom_age'])
        self.status_file = open(os.path.join(self.out_dir, 'status.csv'), 'w', newline='')
        self.status = csv.writer(self.status_file)
        self.status.writerow(['t', 'tracking_state', 'map_id'])

        self.latest_odom = None
        self.state = None
        self.map_id = None
        self.latest_cloud = None
        self.cloud_map_id = None
        self.cloud_dirty = False
        self.n_pairs = 0
        self.n_skipped = 0
        self.closed = False

        self.create_subscription(Odometry, '/odom', self.on_odom, 50)
        self.create_subscription(SlamStatus, '/orb_slam3/slam_status', self.on_status, 50)
        self.create_subscription(PoseStamped, '/orb_slam3/camera_pose', self.on_pose, 50)
        self.create_subscription(PointCloud2, '/orb_slam3/map_points', self.on_cloud, 5)
        # Wall-clock timer: the launch does not bridge /clock, so a sim-time timer never fires
        self.create_timer(5.0, self.periodic_save, clock=Clock())
        self.get_logger().info(f'Recording to {self.out_dir}. Drive the robot, Ctrl+C to stop.')

    def on_odom(self, msg):
        self.latest_odom = msg

    def on_status(self, msg):
        # Wall clock: with no /clock bridged, sim time stays at 0 and every status row would read t=0
        t = Clock().now().nanoseconds * 1e-9
        self.state = int(msg.tracking_state)
        self.map_id = int(msg.map_id)
        self.status.writerow([f'{t:.3f}', self.state, self.map_id])

    def on_pose(self, msg):
        if self.latest_odom is None or self.state is None:
            return
        t = stamp_to_sec(msg.header.stamp)
        age = abs(t - stamp_to_sec(self.latest_odom.header.stamp))
        if age > self.max_odom_age:
            self.n_skipped += 1
            return
        base = self.latest_odom.pose.pose
        yaw = yaw_from_quaternion(base.orientation)
        c, s = math.cos(yaw), math.sin(yaw)
        gt_x = base.position.x + c * self.cam[0] - s * self.cam[1]
        gt_y = base.position.y + s * self.cam[0] + c * self.cam[1]
        gt_z = base.position.z + self.cam[2]
        p, q = msg.pose.position, msg.pose.orientation
        self.pairs.writerow([f'{t:.4f}', self.map_id, self.state,
                             f'{p.x:.6f}', f'{p.y:.6f}', f'{p.z:.6f}',
                             f'{q.x:.6f}', f'{q.y:.6f}', f'{q.z:.6f}', f'{q.w:.6f}',
                             f'{gt_x:.6f}', f'{gt_y:.6f}', f'{gt_z:.6f}', f'{yaw:.6f}',
                             f'{age:.4f}'])
        self.n_pairs += 1

    def on_cloud(self, msg):
        # Before a map reset replaces the cloud, write the old map so its points are not lost
        if self.cloud_dirty and self.cloud_map_id is not None and self.map_id != self.cloud_map_id:
            self.save_map()
        if msg.width * msg.height == 0 and self.cloud_map_id == self.map_id and self.latest_cloud is not None:
            return  # never overwrite a saved map with an empty cloud
        self.latest_cloud = msg
        self.cloud_map_id = self.map_id
        self.cloud_dirty = True

    def save_map(self):
        if self.latest_cloud is None or not self.cloud_dirty:
            return
        pts = point_cloud2.read_points(self.latest_cloud, field_names=('x', 'y', 'z'), skip_nans=True)
        rows = [(float(p[0]), float(p[1]), float(p[2])) for p in pts]
        if not rows:
            self.cloud_dirty = False
            return
        name = f'map_points_map{self.cloud_map_id}.ply'
        with open(os.path.join(self.out_dir, name), 'w') as f:
            f.write('ply\nformat ascii 1.0\n')
            f.write(f'comment ORB-SLAM3 map points, map_id {self.cloud_map_id}, unscaled ORB units\n')
            f.write(f'element vertex {len(rows)}\n')
            f.write('property float x\nproperty float y\nproperty float z\nend_header\n')
            for x, y, z in rows:
                f.write(f'{x:.6f} {y:.6f} {z:.6f}\n')
        self.cloud_dirty = False

    def periodic_save(self):
        self.save_map()
        self.pairs_file.flush()
        self.status_file.flush()

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.save_map()
        self.pairs_file.close()
        self.status_file.close()
        print(f'Saved {self.n_pairs} pose pairs to {self.out_dir} '
              f'({self.n_skipped} skipped: odometry older than {self.max_odom_age} s)')


def main():
    rclpy.init()
    node = SlamEvalRecorder()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.close()
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
