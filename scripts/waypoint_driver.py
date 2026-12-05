#!/usr/bin/env python3
"""Drive the robot autonomously through a list of waypoints using /odom.

Waypoints are WORLD coordinates (as shown in the Gazebo GUI). Gazebo's /odom starts at the
spawn pose, so pass the same spawn pose you gave the launch file (x, y, yaw).

Run inside the container while monocular_slam.launch.py is running:
  python3 waypoint_driver.py --ros-args -p use_sim_time:=false \
      -p waypoints:="1.5,-1.5; 3.0,-1.5; 3.0,1.5; 1.5,1.5" -p loops:=1

Use use_sim_time:=false: monocular_slam.launch.py does not bridge /clock, so a sim-time timer never fires.

Parameters
  waypoints   "x1,y1; x2,y2; ..." world frame [m]            (required)
  loops       times to go round the list                    (default 1)
  return_home also drive back to the spawn point at the end (default true)
  spawn_x, spawn_y, spawn_yaw   spawn pose used in the launch (default 0, 0, 0)
  max_speed   forward speed on straight segments [m/s]      (default 0.10)
  max_turn    turn rate limit [rad/s]                       (default 0.30)
  tolerance   distance at which a waypoint counts as reached [m] (default 0.15)
  waypoint_timeout   give up on a waypoint after this many seconds (default 90)

Choose waypoints so the straight line between consecutive points is clear of furniture,
with at least 0.6 m clearance from walls and objects. The robot never turns fully on the
spot: large heading errors are corrected with a slow forward creep, because pure rotation
gives monocular SLAM no parallax. A zero Twist is always sent on exit.
"""
import math

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.signals import SignalHandlerOptions
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry


def wrap(a):
    return (a + math.pi) % (2 * math.pi) - math.pi


def parse_waypoints(text):
    pts = []
    for chunk in text.replace('\n', ';').split(';'):
        chunk = chunk.strip()
        if chunk:
            x, y = (float(v) for v in chunk.split(','))
            pts.append((x, y))
    return pts


def control(pose, goal, max_speed, max_turn):
    """Pure function: (x, y, yaw) and goal (x, y) -> (v, w). Tested offline."""
    x, y, yaw = pose
    dx, dy = goal[0] - x, goal[1] - y
    dist = math.hypot(dx, dy)
    err = wrap(math.atan2(dy, dx) - yaw)
    w = max(-max_turn, min(max_turn, 1.2 * err))
    if abs(err) > math.radians(45):
        v = 0.03                                   # creep while turning: arcs, never a pure spin
    else:
        v = max_speed * math.cos(err) * min(1.0, dist / 0.5)
        v = max(v, 0.04)
    return v, w


class WaypointDriver(Node):
    def __init__(self):
        super().__init__('waypoint_driver')
        p = self.declare_parameter
        wps = parse_waypoints(p('waypoints', '').value)
        loops = int(p('loops', 1).value)
        home = bool(p('return_home', True).value)
        sx, sy, syaw = (float(p('spawn_x', 0.0).value), float(p('spawn_y', 0.0).value),
                        float(p('spawn_yaw', 0.0).value))
        self.max_speed = float(p('max_speed', 0.10).value)
        self.max_turn = float(p('max_turn', 0.30).value)
        self.tol = float(p('tolerance', 0.15).value)
        self.wp_timeout = float(p('waypoint_timeout', 90.0).value)
        if not wps:
            raise SystemExit('No waypoints given: -p waypoints:="x1,y1; x2,y2"')

        # world -> odom (odom frame = spawn pose)
        c, s = math.cos(-syaw), math.sin(-syaw)
        to_odom = lambda wx, wy: (c * (wx - sx) - s * (wy - sy), s * (wx - sx) + c * (wy - sy))
        self.route = [to_odom(*w) for w in wps] * max(1, loops)
        if home:
            self.route.append((0.0, 0.0))
        self.idx = 0
        self.pose = None
        self.wp_start = None
        self.done = False

        self.pub = self.create_publisher(Twist, '/cmd_vel', 10)
        self.create_subscription(Odometry, '/odom', self.on_odom, 10)
        self.create_timer(0.1, self.step)
        self.get_logger().info(f'{len(self.route)} waypoints (odom frame): '
                               + ', '.join(f'({a:.2f},{b:.2f})' for a, b in self.route))

    def on_odom(self, msg):
        q = msg.pose.pose.orientation
        yaw = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))
        self.pose = (msg.pose.pose.position.x, msg.pose.pose.position.y, yaw)

    def now(self):
        return self.get_clock().now().nanoseconds * 1e-9

    def stop(self):
        self.pub.publish(Twist())

    def step(self):
        if self.done or self.pose is None:
            return
        if self.wp_start is None:
            self.wp_start = self.now()
        goal = self.route[self.idx]
        dist = math.hypot(goal[0] - self.pose[0], goal[1] - self.pose[1])
        timed_out = self.now() - self.wp_start > self.wp_timeout
        if dist < self.tol or timed_out:
            if timed_out:
                self.get_logger().warn(f'Waypoint {self.idx + 1} not reached in {self.wp_timeout:.0f} s, skipping')
            else:
                self.get_logger().info(f'Reached waypoint {self.idx + 1}/{len(self.route)}')
            self.idx += 1
            self.wp_start = self.now()
            if self.idx >= len(self.route):
                self.stop()
                self.done = True
                self.get_logger().info('Route complete, robot stopped.')
                raise SystemExit
            return
        v, w = control(self.pose, goal, self.max_speed, self.max_turn)
        t = Twist()
        t.linear.x, t.angular.z = v, w
        self.pub.publish(t)


def main():
    # Keep the ROS context alive on Ctrl+C so the final zero Twist can still be published
    rclpy.init(signal_handler_options=SignalHandlerOptions.NO)
    node = WaypointDriver()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException, SystemExit):
        pass
    finally:
        try:
            for _ in range(3):
                node.stop()
        except Exception:
            pass
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
