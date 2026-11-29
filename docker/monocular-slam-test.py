#!/usr/bin/env python3
"""Run the theatre and verify that monocular ORB-SLAM3 tracks camera frames."""

import json
import os
from pathlib import Path
import signal
import subprocess
import time

import rclpy
from geometry_msgs.msg import Twist
from orb_slam3_msgs.msg import SlamStatus
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Image


def main():
    log_path = '/tmp/addison-monocular-slam-test.log'
    timeout_s = float(os.environ.get('MONO_SLAM_TEST_TIMEOUT', '30'))
    if timeout_s <= 0:
        raise ValueError('MONO_SLAM_TEST_TIMEOUT must be greater than zero')
    startup_timeout_s = float(os.environ.get('MONO_SLAM_STARTUP_TIMEOUT', '60'))
    if startup_timeout_s <= 0:
        raise ValueError('MONO_SLAM_STARTUP_TIMEOUT must be greater than zero')

    rclpy.init()
    node = rclpy.create_node('monocular_slam_smoke_test')
    command_pub = node.create_publisher(Twist, '/cmd_vel', 10)
    statuses = []
    image_count = 0
    status_topic = '/orb_slam3/slam_status'
    image_topic = '/mono/rgbd/image'

    def status_callback(msg):
        statuses.append({
            'stamp': msg.header.stamp.sec + msg.header.stamp.nanosec * 1e-9,
            'tracking_state': int(msg.tracking_state),
            'map_id': int(msg.map_id),
            'map_changed': bool(msg.map_changed),
        })

    def image_callback(_msg):
        nonlocal image_count
        image_count += 1

    node.create_subscription(SlamStatus, status_topic, status_callback, 10)
    node.create_subscription(
        Image, image_topic, image_callback, qos_profile_sensor_data)
    command = Twist()
    command.linear.x = 0.10
    startup_deadline = time.monotonic() + startup_timeout_s
    last_report = 0.0
    log = None
    process = None

    def node_ready():
        try:
            return 'ORB_SLAM3 mono node ready' in Path(log_path).read_text()
        except OSError:
            return False

    def report_waiting():
        nonlocal last_report
        now = time.monotonic()
        if now - last_report >= 5.0:
            print(
                f'[INFO] waiting for status topic {status_topic}; '
                f'{image_topic} messages received: {image_count}',
                flush=True)
            last_report = now

    try:
        log = open(log_path, 'w')
        process = subprocess.Popen(
            ['ros2', 'launch', 'yahboom_rosmaster_gazebo', 'monocular_slam.launch.py',
             'headless:=true', 'use_rviz:=false'],
            stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
            env={**os.environ, 'PYTHONUNBUFFERED': '1',
                 'RCUTILS_LOGGING_BUFFERED_STREAM': '0'})
        # The tracking timeout starts only after the node's ready log line,
        # so vocabulary loading does not consume the tracking window.
        while not node_ready() and time.monotonic() < startup_deadline:
            rclpy.spin_once(node, timeout_sec=0.1)
            report_waiting()
            if process.poll() is not None:
                raise RuntimeError('SLAM launch exited before the mono node became ready')
        if not node_ready():
            raise RuntimeError(
                f'ORB-SLAM3 mono node did not become ready; '
                f'{image_topic} messages received: {image_count}')

        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            command_pub.publish(command)
            rclpy.spin_once(node, timeout_sec=0.1)
            report_waiting()
            if sum(s['tracking_state'] in (2, 5) for s in statuses) >= 5:
                break
            if process.poll() is not None:
                raise RuntimeError('SLAM launch exited before tracking was established')
        command_pub.publish(Twist())
        if not statuses:
            raise RuntimeError(
                f'No ORB-SLAM3 status messages received on {status_topic} after '
                f'{image_count} {image_topic} messages')
        tracked = sum(s['tracking_state'] in (2, 5) for s in statuses)
        losses = sum(s['tracking_state'] in (3, 4) for s in statuses)
        if tracked == 0:
            raise RuntimeError(f'ORB-SLAM3 never reached a tracking state: {statuses[-10:]}')
        print(json.dumps({
            'result': 'PASS',
            'status_topic': status_topic,
            'status_messages': len(statuses),
            'camera_frames_received': image_count,
            'tracked_messages': tracked,
            'tracking_loss_messages': losses,
            'states_seen': sorted({s['tracking_state'] for s in statuses}),
        }, indent=2))
    except Exception:
        if log is not None:
            log.flush()
            log.close()
            print(log_path, file=os.sys.stderr)
            with open(log_path, 'r') as saved_log:
                print(saved_log.read()[-12000:], file=os.sys.stderr)
        raise
    finally:
        command_pub.publish(Twist())
        node.destroy_node()
        rclpy.shutdown()
        if process is not None and process.poll() is None:
            os.killpg(process.pid, signal.SIGINT)
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
        if log is not None:
            log.close()


if __name__ == '__main__':
    main()
