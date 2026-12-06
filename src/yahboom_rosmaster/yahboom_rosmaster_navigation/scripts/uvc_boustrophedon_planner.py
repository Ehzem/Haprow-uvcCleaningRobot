#!/usr/bin/env python3
"""Boustrophedon-style coverage planning for the UVC robot.

The planner consumes a 2D OccupancyGrid, inflates occupied/unknown cells by
the robot footprint, creates alternating horizontal free-space lanes, connects
lane segments with A*, and publishes the result as nav_msgs/Path. Set
execute:=true to send the generated poses to Nav2.
"""

import heapq
import math
from typing import Dict, List, Optional, Tuple

import rclpy
from geometry_msgs.msg import PoseStamped
from nav_msgs.msg import OccupancyGrid, Path
from rclpy.node import Node
from tf2_ros import Buffer, TransformException, TransformListener


Cell = Tuple[int, int]


class UvcBoustrophedonPlanner(Node):
    def __init__(self) -> None:
        super().__init__('uvc_boustrophedon_planner')
        self.declare_parameter('map_topic', '/map')
        self.declare_parameter('path_topic', '/coverage_path')
        self.declare_parameter('base_frame', 'base_link')
        self.declare_parameter('lane_spacing', 0.50)
        self.declare_parameter('robot_radius', 0.32)
        self.declare_parameter('occupied_threshold', 50)
        self.declare_parameter('unknown_is_obstacle', True)
        self.declare_parameter('execute', False)
        self.declare_parameter('publish_once', True)

        self.map: Optional[OccupancyGrid] = None
        self.path_pub = self.create_publisher(
            Path, str(self.get_parameter('path_topic').value), 1)
        self.map_sub = self.create_subscription(
            OccupancyGrid, str(self.get_parameter('map_topic').value),
            self.map_callback, 1)
        self.tf_buffer = Buffer()
        self.tf_listener = TransformListener(self.tf_buffer, self)
        self.published = False

        self.get_logger().info(
            f"Waiting for {self.get_parameter('map_topic').value}; "
            f"publish the generated path on "
            f"{self.get_parameter('path_topic').value}")

    def map_callback(self, msg: OccupancyGrid) -> None:
        self.map = msg
        if self.published and bool(self.get_parameter('publish_once').value):
            return
        try:
            path = self.make_path(msg)
        except (RuntimeError, ValueError) as exc:
            self.get_logger().error(f'Coverage planning failed: {exc}')
            return

        self.path_pub.publish(path)
        self.published = True
        self.get_logger().info(
            f'Published {len(path.poses)} coverage poses in frame '
            f'{path.header.frame_id} on '
            f'{self.get_parameter("path_topic").value}')

        if bool(self.get_parameter('execute').value):
            self.execute_path(path)

    def make_path(self, grid: OccupancyGrid) -> Path:
        width = grid.info.width
        height = grid.info.height
        if width == 0 or height == 0 or grid.info.resolution <= 0:
            raise ValueError('received an empty or invalid occupancy grid')

        raw_free = sum(0 <= value < 50 for value in grid.data)
        unknown = sum(value < 0 for value in grid.data)
        occupied = len(grid.data) - raw_free - unknown
        self.get_logger().info(
            f'Raw map cells: free={raw_free}, occupied={occupied}, '
            f'unknown={unknown}')
        free = self.build_inflated_free_grid(grid)
        free_cells = sum(free)
        self.get_logger().info(
            f'Received map {width}x{height} at {grid.info.resolution:.3f} m/cell; '
            f'{free_cells} collision-free cells after inflation')
        lanes = self.build_lanes(free, width, height, grid.info.resolution)
        if not lanes:
            raise RuntimeError(
                'no collision-free coverage lanes found; map the room more '
                'completely or reduce robot_radius')

        start = self.robot_cell(grid, free)
        route: List[Cell] = []
        if start is not None:
            route.extend(self.astar(start, lanes[0][0], free, width, height))
        else:
            route.append(lanes[0][0])

        for lane_index, lane in enumerate(lanes):
            if lane_index % 2:
                lane = list(reversed(lane))
            if route[-1] != lane[0]:
                route.extend(self.astar(route[-1], lane[0], free, width, height)[1:])
            route.extend(lane[1:])
            if lane_index + 1 < len(lanes):
                next_lane = lanes[lane_index + 1]
                next_start = list(reversed(next_lane))[0] if (lane_index + 1) % 2 else next_lane[0]
                route.extend(self.astar(route[-1], next_start, free, width, height)[1:])

        route = self.compress_collinear_cells(
            self.remove_duplicate_cells(route))
        return self.cells_to_path(grid, route)

    def build_inflated_free_grid(self, grid: OccupancyGrid) -> List[bool]:
        width = grid.info.width
        height = grid.info.height
        threshold = int(self.get_parameter('occupied_threshold').value)
        unknown_blocked = bool(self.get_parameter('unknown_is_obstacle').value)
        source = [
            value >= 0 and value < threshold
            if value >= 0 else not unknown_blocked
            for value in grid.data
        ]

        radius_cells = int(math.ceil(
            float(self.get_parameter('robot_radius').value) / grid.info.resolution))
        free = source[:]
        occupied = [i for i, is_free in enumerate(source) if not is_free]
        for index in occupied:
            ox, oy = index % width, index // width
            for dy in range(-radius_cells, radius_cells + 1):
                for dx in range(-radius_cells, radius_cells + 1):
                    if dx * dx + dy * dy > radius_cells * radius_cells:
                        continue
                    x, y = ox + dx, oy + dy
                    if 0 <= x < width and 0 <= y < height:
                        free[y * width + x] = False
        return free

    def build_lanes(self, free: List[bool], width: int, height: int,
                    resolution: float) -> List[List[Cell]]:
        stride = max(1, int(round(
            float(self.get_parameter('lane_spacing').value) / resolution)))
        lanes: List[List[Cell]] = []
        for y in range(0, height, stride):
            runs: List[List[Cell]] = []
            x = 0
            while x < width:
                while x < width and not free[y * width + x]:
                    x += 1
                run: List[Cell] = []
                while x < width and free[y * width + x]:
                    run.append((x, y))
                    x += 1
                if run:
                    runs.append(run)
            if len(runs) > 1:
                # Keep separate segments; obstacles can split a lane.
                for run in runs:
                    lanes.append(run)
            elif runs:
                lanes.append(runs[0])
        return lanes

    def robot_cell(self, grid: OccupancyGrid, free: List[bool]) -> Optional[Cell]:
        try:
            transform = self.tf_buffer.lookup_transform(
                grid.header.frame_id,
                str(self.get_parameter('base_frame').value),
                rclpy.time.Time())
        except TransformException:
            self.get_logger().warning(
                f'Could not find robot pose in {grid.header.frame_id}; '
                'starting at the first lane')
            return None

        x = transform.transform.translation.x
        y = transform.transform.translation.y
        gx = int((x - grid.info.origin.position.x) / grid.info.resolution)
        gy = int((y - grid.info.origin.position.y) / grid.info.resolution)
        if 0 <= gx < grid.info.width and 0 <= gy < grid.info.height:
            if free[gy * grid.info.width + gx]:
                return gx, gy
        return self.nearest_free((gx, gy), free, grid.info.width, grid.info.height)

    @staticmethod
    def nearest_free(start: Cell, free: List[bool], width: int,
                     height: int) -> Optional[Cell]:
        candidates = [
            (x, y) for y in range(height) for x in range(width)
            if free[y * width + x]
        ]
        if not candidates:
            return None
        return min(candidates, key=lambda cell:
                   (cell[0] - start[0]) ** 2 + (cell[1] - start[1]) ** 2)

    @staticmethod
    def astar(start: Cell, goal: Cell, free: List[bool], width: int,
              height: int) -> List[Cell]:
        if start == goal:
            return [start]
        frontier: List[Tuple[float, Cell]] = [(0.0, start)]
        parent: Dict[Cell, Optional[Cell]] = {start: None}
        cost: Dict[Cell, float] = {start: 0.0}
        while frontier:
            _, current = heapq.heappop(frontier)
            if current == goal:
                path = [current]
                while parent[path[-1]] is not None:
                    path.append(parent[path[-1]])  # type: ignore[arg-type]
                return list(reversed(path))
            cx, cy = current
            for nx, ny in ((cx + 1, cy), (cx - 1, cy),
                           (cx, cy + 1), (cx, cy - 1)):
                if not (0 <= nx < width and 0 <= ny < height):
                    continue
                if not free[ny * width + nx]:
                    continue
                new_cost = cost[current] + 1.0
                neighbor = (nx, ny)
                if new_cost < cost.get(neighbor, float('inf')):
                    cost[neighbor] = new_cost
                    heuristic = abs(nx - goal[0]) + abs(ny - goal[1])
                    heapq.heappush(frontier, (new_cost + heuristic, neighbor))
                    parent[neighbor] = current
        raise RuntimeError(f'no free-space connection from {start} to {goal}')

    @staticmethod
    def remove_duplicate_cells(cells: List[Cell]) -> List[Cell]:
        result: List[Cell] = []
        for cell in cells:
            if not result or cell != result[-1]:
                result.append(cell)
        return result

    @staticmethod
    def compress_collinear_cells(cells: List[Cell]) -> List[Cell]:
        """Keep lane endpoints and turns instead of every grid cell."""
        if len(cells) < 3:
            return cells
        result = [cells[0]]
        for index in range(1, len(cells) - 1):
            previous = cells[index - 1]
            current = cells[index]
            following = cells[index + 1]
            incoming = (current[0] - previous[0], current[1] - previous[1])
            outgoing = (following[0] - current[0], following[1] - current[1])
            if incoming != outgoing:
                result.append(current)
        result.append(cells[-1])
        return result

    def cells_to_path(self, grid: OccupancyGrid, cells: List[Cell]) -> Path:
        path = Path()
        path.header.frame_id = grid.header.frame_id
        path.header.stamp = self.get_clock().now().to_msg()
        for index, (gx, gy) in enumerate(cells):
            pose = PoseStamped()
            pose.header = path.header
            pose.pose.position.x = grid.info.origin.position.x + (gx + 0.5) * grid.info.resolution
            pose.pose.position.y = grid.info.origin.position.y + (gy + 0.5) * grid.info.resolution
            if index + 1 < len(cells):
                nx, ny = cells[index + 1]
            elif index:
                nx, ny = cells[index - 1]
            else:
                nx, ny = gx + 1, gy
            yaw = math.atan2(ny - gy, nx - gx)
            pose.pose.orientation.z = math.sin(yaw / 2.0)
            pose.pose.orientation.w = math.cos(yaw / 2.0)
            path.poses.append(pose)
        return path

    def execute_path(self, path: Path) -> None:
        try:
            from nav2_simple_commander.robot_navigator import BasicNavigator
        except ImportError as exc:
            self.get_logger().error(
                f'Nav2 Python API is unavailable: {exc}')
            return
        navigator = BasicNavigator()
        navigator.waitUntilNav2Active()
        navigator.goThroughPoses(path.poses)
        while not navigator.isTaskComplete():
            rclpy.spin_once(self, timeout_sec=0.1)
        self.get_logger().info(
            f'Coverage navigation finished: {navigator.getResult()}')


def main() -> None:
    rclpy.init()
    node = UvcBoustrophedonPlanner()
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
