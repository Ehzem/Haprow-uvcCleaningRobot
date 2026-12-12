#!/usr/bin/env python3
"""Measure planar SLAM pose and wall geometry against the simulated theatre."""
import argparse
import csv
import json
import math
import threading
from pathlib import Path
from xml.etree import ElementTree

import numpy as np
import rclpy
from ament_index_python.packages import get_package_share_directory
from geometry_msgs.msg import PoseWithCovarianceStamped
from gz.msgs10.pose_v_pb2 import Pose_V
from gz.transport13 import Node as GazeboNode
from nav_msgs.msg import OccupancyGrid, Odometry
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, qos_profile_sensor_data
from scipy.spatial import cKDTree


def seconds(stamp):
    return stamp.sec + stamp.nanosec * 1e-9


def planar(position, q):
    yaw = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y**2 + q.z**2))
    return position.x, position.y, yaw


def wrap(angle):
    return np.arctan2(np.sin(angle), np.cos(angle))


def transform(poses, offset):
    x, y, yaw = offset
    c, s = np.cos(yaw), np.sin(yaw)
    return poses @ np.array([[c, s, 0], [-s, c, 0], [0, 0, 1]]) + [x, y, yaw]


def anchor(estimate, truth):
    yaw = wrap(truth[2] - estimate[2])
    x, y, _ = truth - transform(estimate, (0, 0, yaw))
    return [float(x), float(y), float(yaw)]


def match(samples, truth, max_gap=0.10):
    estimates = np.asarray(sorted(samples), dtype=float).reshape(-1, 4)
    gt = np.unique(np.asarray(sorted(truth), dtype=float).reshape(-1, 4), axis=0)
    if len(gt) < 2:
        return estimates[:0], estimates[:0, 1:]
    stamps = gt[:, 0]
    right = np.searchsorted(stamps, estimates[:, 0], side='right')
    inside = (right > 0) & (right < len(gt))
    right = right[inside]
    estimates = estimates[inside]
    estimates = estimates[(stamps[right] - stamps[right - 1]) <= max_gap]
    interpolated = np.column_stack([
        np.interp(estimates[:, 0], stamps, values)
        for values in (gt[:, 1], gt[:, 2], np.unwrap(gt[:, 3]))
    ])
    return estimates, interpolated


def wall_scores(grid, offset, tolerance):
    info = grid.info
    row, col = np.where(np.asarray(grid.data).reshape(info.height, info.width) >= 65)
    local = np.column_stack(((col + 0.5) * info.resolution, (row + 0.5) * info.resolution,
                             np.zeros(len(row))))
    world_xy = transform(transform(local, planar(info.origin.position, info.origin.orientation)),
                         offset)[:, :2]
    if not len(world_xy):
        return {'occupied_cells': 0, 'walls': {}}
    tree = cKDTree(world_xy)
    model = Path(get_package_share_directory('uvc_option_c')) / (
        'models/operating_theatre_textures/model.sdf')
    results = {}
    for wall in ElementTree.parse(model).findall('.//visual'):
        name = wall.attrib['name']
        if name == 'floor_panel':
            continue
        center = np.array(wall.findtext('pose').split()[:2], dtype=float)
        size = np.array(wall.findtext('geometry/box/size').split()[:2], dtype=float)
        length_axis = int(np.argmax(size))
        normal_axis = 1 - length_axis
        center[normal_axis] -= np.sign(center[normal_axis]) * size[normal_axis] / 2
        length = size[length_axis]
        reference = np.tile(center, (math.ceil(length / info.resolution), 1))
        reference[:, length_axis] += np.linspace(-length / 2, length / 2, len(reference))
        distance, _ = tree.query(reference)
        results[name] = {
            'reference_samples': len(reference),
            'coverage_pct': float(100 * np.mean(distance <= tolerance)),
            'nearest_occupied_median_m': float(np.median(distance)),
            'nearest_occupied_p95_m': float(np.percentile(distance, 95)),
        }
    return {'occupied_cells': len(world_xy), 'tolerance_m': tolerance, 'walls': results}


def save_grid(grid, output):
    info = grid.info
    cells = np.asarray(grid.data).reshape(info.height, info.width)
    pixels = np.full(cells.shape, 205, dtype=np.uint8)
    pixels[(cells >= 0) & (cells <= 25)] = 254
    pixels[cells >= 65] = 0
    header = f'P5\n{info.width} {info.height}\n255\n'.encode('ascii')
    (output / 'theatre.pgm').write_bytes(header + pixels[::-1].tobytes())
    origin = planar(info.origin.position, info.origin.orientation)
    (output / 'theatre.yaml').write_text(
        f'image: theatre.pgm\nmode: trinary\nresolution: {info.resolution}\n'
        f'origin: {list(origin)}\nnegate: 0\noccupied_thresh: 0.65\nfree_thresh: 0.196\n'
    )


class Benchmark(Node):
    def __init__(self, mode):
        super().__init__('theatre_slam_benchmark')
        self.mode = mode
        self.lock = threading.Lock()
        self.truth = []
        self.estimates = {'slam': [], 'wheel': [], 'ekf': []}
        self.unlocalized = 0
        self.grid = None
        self.gz = GazeboNode()
        if not self.gz.subscribe(Pose_V, '/world/default/pose/info', self.on_truth):
            raise RuntimeError('Could not subscribe to Gazebo world poses')
        self.create_subscription(PoseWithCovarianceStamped, '/localization_pose',
                                 self.on_slam, qos_profile_sensor_data)
        self.create_subscription(Odometry, '/wheel/odom_raw',
                                 self.on_wheel, qos_profile_sensor_data)
        self.create_subscription(Odometry, '/odometry/filtered',
                                 self.on_ekf, qos_profile_sensor_data)
        if mode == 'mapping':
            self.create_subscription(OccupancyGrid, '/map', self.on_grid,
                                     QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))

    def on_truth(self, message):
        for pose in message.pose:
            if pose.name == 'uvc_robot':
                with self.lock:
                    stamp = message.header.stamp
                    self.truth.append((stamp.sec + stamp.nsec * 1e-9,
                                       *planar(pose.position, pose.orientation)))
                break

    def add_pose(self, source, message):
        pose = message.pose.pose
        self.estimates[source].append((seconds(message.header.stamp),
                                      *planar(pose.position, pose.orientation)))

    def on_slam(self, message):
        if self.mode == 'localization' and message.pose.covariance[0] >= 9999:
            self.unlocalized += 1
            return
        self.add_pose('slam', message)

    def on_wheel(self, message):
        self.add_pose('wheel', message)

    def on_ekf(self, message):
        self.add_pose('ekf', message)

    def on_grid(self, message):
        self.grid = message

    def report(self, args):
        with self.lock:
            truth = self.truth.copy()
        estimates, reference = match(self.estimates['slam'], truth)
        if len(estimates) < 2:
            raise RuntimeError(f'Need at least two matched SLAM poses. Received {len(truth)} ground '
                               f'truth and {len(self.estimates["slam"])} usable SLAM poses')
        offset = (anchor(estimates[0, 1:], reference[0]) if args.mode == 'mapping'
                  else json.loads(args.mapping_report.read_text())['map_to_world_xy_yaw_rad'])
        result = {
            'mode': args.mode,
            'map_to_world_xy_yaw_rad': offset,
            'ground_truth_samples': len(truth),
            'pre_localization_updates': self.unlocalized,
            'pose': {},
        }
        with (args.output / 'pose_errors.csv').open('w', newline='') as stream:
            writer = csv.writer(stream)
            writer.writerow(['source', 'sim_s', 'estimate_x_m', 'estimate_y_m', 'truth_x_m',
                             'truth_y_m', 'position_error_m', 'yaw_error_deg'])
            for source, samples in self.estimates.items():
                # Compare all streams over the same interval, retaining their native rates.
                paired, target = match([p for p in samples if estimates[0, 0] <= p[0]
                                       <= estimates[-1, 0]], truth)
                if not len(paired):
                    continue
                alignment = offset if source == 'slam' else anchor(paired[0, 1:], target[0])
                aligned = transform(paired[:, 1:], alignment)
                error = np.linalg.norm(aligned[:, :2] - target[:, :2], axis=1)
                heading = np.degrees(wrap(aligned[:, 2] - target[:, 2]))
                result['pose'][source] = {
                    'matched_samples': len(error),
                    'received_samples': len(samples),
                    'first_sim_s': float(paired[0, 0]),
                    'last_sim_s': float(paired[-1, 0]),
                    'position_rmse_m': float(np.sqrt(np.mean(error**2))),
                    'position_p95_m': float(np.percentile(error, 95)),
                    'position_max_m': float(np.max(error)),
                    'yaw_rmse_deg': float(np.sqrt(np.mean(heading**2))),
                }
                writer.writerows(zip([source] * len(error), paired[:, 0], aligned[:, 0],
                                     aligned[:, 1], target[:, 0], target[:, 1], error, heading,
                                     strict=True))
        if args.mode == 'mapping':
            if self.grid is not None:
                save_grid(self.grid, args.output)
            result['map'] = (wall_scores(self.grid, offset, args.wall_tolerance)
                             if self.grid is not None else {'error': 'No occupancy grid received'})
        (args.output / 'report.json').write_text(json.dumps(result, indent=2) + '\n')
        print(f'Wrote {args.output / "report.json"}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['mapping', 'localization'])
    parser.add_argument('output', type=Path, help='New directory for the JSON and CSV')
    parser.add_argument('--mapping-report', type=Path)
    parser.add_argument('--wall-tolerance', type=float, default=0.15)
    args = parser.parse_args()
    if args.mode == 'localization' and not args.mapping_report:
        parser.error('localization requires --mapping-report from the mapping run')
    if args.wall_tolerance <= 0:
        parser.error('--wall-tolerance must be positive')
    args.output.mkdir(parents=True, exist_ok=False)
    rclpy.init()
    node = Benchmark(args.mode)
    try:
        print('Recording. Press Ctrl-C after the run to write the report.', flush=True)
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.gz.unsubscribe('/world/default/pose/info')
        node.destroy_node()
        rclpy.try_shutdown()
    try:
        node.report(args)
    except RuntimeError as exc:
        parser.exit(1, f'{exc}\n')


if __name__ == '__main__':
    main()
