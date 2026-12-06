#!/usr/bin/env python3
"""SIMULATION ONLY. Survey route for run 1 (mapping), steered by Gazebo ground truth.
Not for the physical robot: it has no ground truth; use Nav2/coverage planner there.
Waypoint driver steered by Gazebo ground truth (uvc_robot model pose).
SLAM does not see GT; this only makes the route reliable.
Limits: 0.08 m/s, 0.20 rad/s. Aborts (zero Twist) on tilt > 8 deg, stall > 5 s,
or a second /cmd_vel publisher."""
import math, sys, time, threading
import rclpy
from rclpy.node import Node
from geometry_msgs.msg import Twist
from rosgraph_msgs.msg import Clock
from rclpy.qos import qos_profile_sensor_data
from gz.transport13 import Node as GzNode
from gz.msgs10.pose_v_pb2 import Pose_V

VMAX, WMAX = 0.08, 0.20
WAYPOINTS = [(0.0, 0.0), (-0.6, 1.3), (1.2, 2.0), (3.2, 2.0), (3.2, 0.0), (3.2, -2.3),
             (1.2, -2.5), (-0.6, -2.5), (-0.6, -1.0), (-0.6, 0.5), (0.0, 0.0),
             (2.0, 0.8), (2.0, -1.2), (0.0, 0.0)]
LOG = sys.argv[1] if len(sys.argv) > 1 else '/tmp/uvc_option_c_run/survey_drive.log'
GTLOG = sys.argv[2] if len(sys.argv) > 2 else '/tmp/uvc_option_c_run/survey_gt_track.log'


class Abort(Exception):
    pass


def wrap(a):
    return math.atan2(math.sin(a), math.cos(a))


class Driver(Node):
    def __init__(self):
        super().__init__('gt_waypoint_driver')
        self.pub = self.create_publisher(Twist, '/cmd_vel', 10)
        self.sim = 0.0
        self.create_subscription(Clock, '/clock', self._on_clock, qos_profile_sensor_data)
        self.lock = threading.Lock()
        self.gt = None  # x, y, yaw, roll, pitch, wall_t
        self.gz = GzNode()
        self.gz.subscribe(Pose_V, '/world/default/pose/info', self._pose)
        self.log = open(LOG, 'a', buffering=1)
        self.gtlog = open(GTLOG, 'a', buffering=1)
        self.last_gtlog = 0.0
        self.hist = []  # (wall, x, y, yaw)
        self.cmd_active_since = None

    def _on_clock(self, m):
        self.sim = m.clock.sec + m.clock.nanosec * 1e-9

    def _pose(self, msg):
        for p in msg.pose:
            if p.name == 'uvc_robot':
                q = p.orientation
                yaw = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))
                roll = math.atan2(2 * (q.w * q.x + q.y * q.z), 1 - 2 * (q.x * q.x + q.y * q.y))
                pitch = math.asin(max(-1.0, min(1.0, 2 * (q.w * q.y - q.z * q.x))))
                now = time.time()
                with self.lock:
                    self.gt = (p.position.x, p.position.y, yaw, roll, pitch, now)
                if now - self.last_gtlog > 0.5:
                    self.last_gtlog = now
                    self.gtlog.write('%s sim=%.1f x=%.3f y=%.3f z=%.3f roll=%.1f pitch=%.1f yaw=%.1f\n' % (
                        time.strftime('%H:%M:%S'), self.sim, p.position.x, p.position.y, p.position.z,
                        math.degrees(roll), math.degrees(pitch), math.degrees(yaw)))
                return

    def pose(self):
        with self.lock:
            return self.gt

    def say(self, s):
        g = self.pose()
        line = '[%s sim=%.1f] %s | gt=(%.3f, %.3f, %.1f deg)' % (
            time.strftime('%H:%M:%S'), self.sim, s, g[0], g[1], math.degrees(g[2]))
        print(line, flush=True)
        self.log.write(line + '\n')

    def send(self, v, w):
        v = max(-VMAX, min(VMAX, v)); w = max(-WMAX, min(WMAX, w))
        t = Twist(); t.linear.x = v; t.angular.z = w
        self.check(v, w)
        self.pub.publish(t)

    def stop(self):
        for _ in range(5):
            self.pub.publish(Twist()); time.sleep(0.05)

    def check(self, v, w):
        g = self.pose()
        now = time.time()
        if g is None or now - g[5] > 2.0:
            raise Abort('ground truth stale')
        if abs(math.degrees(g[3])) > 8 or abs(math.degrees(g[4])) > 8:
            raise Abort('tilt roll=%.1f pitch=%.1f' % (math.degrees(g[3]), math.degrees(g[4])))
        if self.count_publishers('/cmd_vel') > 1:
            raise Abort('second /cmd_vel publisher appeared')
        moving = abs(v) > 0.01 or abs(w) > 0.02
        if moving:
            if self.cmd_active_since is None:
                self.cmd_active_since = now; self.hist = []
            self.hist.append((now, g[0], g[1], g[2]))
            self.hist = [h for h in self.hist if now - h[0] <= 5.0]
            if now - self.cmd_active_since > 5.0 and self.hist and now - self.hist[0][0] > 4.5:
                h = self.hist[0]
                if math.hypot(g[0] - h[1], g[1] - h[2]) < 0.01 and abs(wrap(g[2] - h[3])) < math.radians(1.0):
                    raise Abort('stall: commanded motion but no GT change for 5 s')
        else:
            self.cmd_active_since = None

    def tick(self, dt=0.05):
        rclpy.spin_once(self, timeout_sec=0.0)
        time.sleep(dt)

    def turn_to(self, yaw_goal, tol=math.radians(3)):
        while True:
            e = wrap(yaw_goal - self.pose()[2])
            if abs(e) < tol:
                break
            w = max(0.06, min(WMAX, 1.2 * abs(e))) * (1 if e > 0 else -1)
            self.send(0.0, w); self.tick()
        self.stop(); self.cmd_active_since = None

    def goto(self, x, y):
        self.say('goto (%.2f, %.2f)' % (x, y))
        g = self.pose()
        if math.hypot(x - g[0], y - g[1]) > 0.05:
            self.turn_to(math.atan2(y - g[1], x - g[0]))
        while True:
            g = self.pose()
            dx, dy = x - g[0], y - g[1]
            d = math.hypot(dx, dy)
            if d < 0.04:
                break
            e = wrap(math.atan2(dy, dx) - g[2])
            if abs(e) > math.radians(30):
                self.stop(); self.turn_to(math.atan2(dy, dx)); continue
            v = min(VMAX, 0.5 * d + 0.02) * max(0.0, math.cos(e))
            self.send(v, 1.5 * e); self.tick()
        self.stop(); self.cmd_active_since = None
        self.say('done goto')

    def spin360(self):
        self.say('spin 360')
        acc, last = 0.0, self.pose()[2]
        while acc < 2 * math.pi:
            self.send(0.0, WMAX); self.tick()
            y = self.pose()[2]; acc += wrap(y - last); last = y
        self.stop(); self.cmd_active_since = None
        self.say('done spin (%.0f deg)' % math.degrees(acc))


def main():
    rclpy.init()
    d = Driver()
    t0 = time.time()
    while d.pose() is None or d.sim == 0.0:
        rclpy.spin_once(d, timeout_sec=0.1)
        if time.time() - t0 > 20:
            print('no GT / clock', flush=True); sys.exit(2)
    rc = 0
    try:
        d.say('start; %d waypoints' % len(WAYPOINTS))
        for (x, y) in WAYPOINTS:
            d.goto(x, y)
            d.spin360()
        d.say('route complete')
    except Abort as a:
        d.stop(); d.say('ABORT: %s' % a); rc = 1
    except KeyboardInterrupt:
        d.stop(); d.say('interrupted'); rc = 130
    finally:
        d.stop()
    d.destroy_node(); rclpy.shutdown()
    sys.exit(rc)


if __name__ == '__main__':
    main()
