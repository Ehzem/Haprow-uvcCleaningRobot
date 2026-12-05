# Haprow-uvcCleaningRobot

ROS 2 Jazzy workspace for a CAD-based UVC cleaning robot in a Gazebo operating
theatre. Includes the hospital environment, a level floor, differential-drive
robot simulation, odometry, lidar and IMU, plus a Docker environment with tmux.

## Workspace layout

The GitHub repository root represents `addison_ws` itself. The tracked layout is:

```text
addison_ws/
├── .dockerignore                      Docker build-context exclusions
├── .gitignore                         Local/credential exclusions
├── Dockerfile                         Workspace image definition
├── README.md                          This guide
├── compose.yaml                       Base container configuration
├── build/                             Uploaded host build snapshot
├── install/                           Uploaded host install snapshot
├── log/                               Uploaded host colcon logs
├── matlab_kinematics/                  URDF-backed equations and MATLAB examples
├── docker/
│   ├── README.md                      Detailed Docker guide
│   ├── compose.dev.yaml                Persistent workspace/login volumes
│   ├── compose.dri.yaml                Intel/AMD GPU overlay
│   ├── compose.gui.yaml                X11 GUI overlay
│   ├── compose.nvidia.yaml             NVIDIA GPU overlay
│   ├── connect-github.py               Git connection helper
│   ├── entrypoint.sh                   Container entrypoint
│   ├── environment.bash                ROS/workspace environment
│   ├── smoke-test.py                   Simulation verification
│   ├── smoke-test.sh                   Isolated smoke-test launcher
│   ├── tests/
│   │   └── test_connect_github.py      Git connection regression tests
│   └── tmux.sh                        Simulation/terminal tmux session
└── src/
    └── yahboom_rosmaster/
        ├── README.md                  Source-package overview
        ├── mecanum_drive_controller/
        ├── uvc_robot_description/     UVC URDF, meshes, launch and RViz
        ├── yahboom_rosmaster/          Original ROSMASTER metapackage
        ├── yahboom_rosmaster_bringup/
        ├── yahboom_rosmaster_description/
        ├── yahboom_rosmaster_docking/
        ├── yahboom_rosmaster_gazebo/   Theatre world, models and ROS bridge
        ├── yahboom_rosmaster_localization/
        ├── yahboom_rosmaster_msgs/
        ├── yahboom_rosmaster_navigation/
        └── yahboom_rosmaster_system_tests/
```

`build/`, `install/`, and `log/` are included on GitHub as the requested host
snapshot. Docker builds fresh outputs instead of copying those working files.
Machine-local `.native-build/`, `.native-install/`, and `.native-log/` are ignored,
as are credentials and the local `.upstream-git/` backup. They are not part of
the uploaded layout. Docker images, containers and volumes are stored separately
by Docker, not as directories in this repository.

## Team setup with Docker

These steps are for a fresh **Ubuntu 24.04** PC. ROS and Gazebo do not need to
be installed on the host; the Docker image supplies them. Commands are marked
as **host terminal** or **inside Docker** so you know where to run them.

### 1. Install Docker and Git — host terminal

```bash
sudo apt-get update
sudo apt-get install -y git docker.io docker-compose-v2
sudo systemctl enable --now docker
```

### 2. Clone the public repository and build — host terminal

```bash
git clone https://github.com/Ehzem/Haprow-uvcCleaningRobot.git ~/addison_ws
cd ~/addison_ws

sudo env LOCAL_UID="$(id -u)" LOCAL_GID="$(id -g)" docker compose build
```

The first build downloads the dependencies and compiles the workspace. No
GitHub login is needed to clone this public repository or build the image.

### 3. Open the development container — host terminal

```bash
cd ~/addison_ws
sudo docker compose -f compose.yaml -f docker/compose.dev.yaml run --rm workspace bash
```

This opens a normal shell without automatically starting tmux, Gazebo or RViz.
The development configuration preserves the container workspace and GitHub CLI
login in local Docker volumes between sessions. These volumes use host disk
space and are separate from the host's `~/addison_ws` checkout. Reopening uses
the same volumes rather than making another workspace copy.

System packages installed manually with `apt` inside a temporary container
are not in these volumes. Add permanent package dependencies to the Dockerfile
and rebuild the image. Do not remove the development volumes until their work
has been pushed or backed up.

### 4. Verify the workspace — inside Docker

```bash
if [ -f /.dockerenv ]; then
    echo "You are inside Docker"
else
    echo "You are on the host"
fi

cd /home/itadmin/addison_ws
ls src
git remote -v
gh --version
```

The Git origin should be
`https://github.com/Ehzem/Haprow-uvcCleaningRobot.git`. New images initialize
this connection automatically and include GitHub CLI. The image uses the source
from the local build context; opening a container does not automatically pull
new commits from GitHub. The shell prompt can
look similar to the host prompt; the `/.dockerenv` check confirms the container.

Run the simulation check if you want to verify robot spawning, sensor topics
and forward motion without opening desktop windows:

```bash
workspace-smoke-test
```

A successful check prints `"result": "PASS"`.

### 5. Sign in to push changes — inside Docker

Before a teammate can push to this repository, the owner must invite them
through **GitHub repository → Settings → Collaborators**, and they must accept.
Public access allows cloning and fetching, but does not grant push permission.
Alternatively, a teammate can push to their own fork and open a pull request.

Each teammate signs in with their own account. Run these commands **without
sudo** inside Docker, and follow the device-code browser login instructions:

```bash
gh auth login --hostname github.com --git-protocol https --web
gh auth setup-git

read -r -p "Your commit author name: " commit_author_name
read -r -p "Your commit author email: " commit_author_email

git config --local user.name "$commit_author_name"
git config --local user.email "$commit_author_email"
```

The author email can be a GitHub noreply address. No GitHub login or credentials
are bundled in the image or shared automatically between teammates.

### 6. Create a branch, edit and push — inside Docker

Use a separate branch for each task. Replace `branch-name`, `teammate-branch`
and the commit message below with your own values. Branch names cannot contain
spaces; use names such as `sensor-update` or `feature/navigation`.

**Create your branch, work, commit and push it:**

```bash
git checkout -b <branch-name>

# Make your changes, then review what you are about to commit.
git status
git add .
git commit -m "message"
git push -u origin <branch-name>
```

`git add .` stages all changes, including generated `build/`, `install/`, and
`log/` files in this repository. Review `git status` before committing.
Pushing publishes your branch on GitHub; it does not merge it into `main`.
Keep shared work on its own branch rather than merging it into `main`.

**Find and use work published on another branch:**

```bash
git fetch origin
git branch -a
git checkout <teammate-branch>
```

If the branch exists only on `origin`, `git checkout "teammate-branch"` normally
creates a local branch tracking it. You can now inspect or run that work.
`git fetch origin` refreshes remote branch information; the `git pull` command
updates the checked-out local branch without creating an automatic merge commit.
Commit your current work before switching branches. If Git reports conflicting
local changes, resolve or save them before continuing.

**Merge that work locally into your own working branch and continue:**

```bash
git checkout <branch-name>
git merge <teammate-branch>

# Resolve merge conflicts if Git reports any, then continue your work.
git add .
git commit -m "message"
# When ready, publish your updated working branch:
git push -u origin <branch-name>
```

If the merge has conflicts, resolve the files and use `git add .` followed by
`git commit -m "Resolve merge conflicts"` to complete it before continuing.
A successful merge may already create its merge commit or fast-forward the
branch; make another commit only after you have additional changes to save.
This integration happens on your local working branch. It does not update
GitHub until you push, and it does not merge anything into `main`.

### 7. Exit and reopen

To return to the host, run **inside Docker**:

```bash
exit
```

To reopen the same persistent workspace later, run in the **host terminal**:

```bash
cd ~/addison_ws
sudo docker compose -f compose.yaml -f docker/compose.dev.yaml run --rm workspace bash
```

The existing development volume keeps its files, commits and branch. Image
rebuilds do not overwrite an existing volume's workspace; use Git to update its
source and rebuild it with colcon as needed. Keep source changes synchronized
between the separate host and container checkouts through GitHub.

See [Docker instructions](docker/README.md) for GUI access, tmux, GPU options,
source mounts, image updates and additional persistence details.

## Run the operating theatre and RViz inside Docker

These commands assume the image has already been built and you are using an
Ubuntu X11/XWayland desktop. Gazebo shows the operating theatre with the UVC
robot; RViz shows the robot and its live laser scan. A theatre occupancy map is
not included in RViz yet.

### 1. Open a GUI-enabled container — host terminal

If you are already inside a shell opened without the GUI overlay, run `exit`
first. Reopen with both the development and GUI configurations:

```bash
cd ~/addison_ws
# If xhost is missing: sudo apt-get install -y x11-xserver-utils
xhost +si:localuser:"$(id -un)"
sudo env DISPLAY="$DISPLAY" docker compose \
  -f compose.yaml -f docker/compose.dev.yaml -f docker/compose.gui.yaml \
  run --rm workspace bash
```

This reuses the persistent development workspace and enables desktop windows.
The default GUI configuration uses software rendering, so a GPU setup is not
required. See the [Docker guide](docker/README.md#gazebo-and-rviz-windows) for
optional hardware acceleration.

### 2. Start Gazebo, the UVC robot and RViz — inside Docker

```bash
cd /home/itadmin/addison_ws
source /opt/ros/jazzy/setup.bash
source install/setup.bash
ros2 launch yahboom_rosmaster_gazebo operating_theatre.launch.py \
  headless:=false use_rviz:=true
```

Gazebo and RViz open as separate windows. The theatre launcher spawns the UVC
robot, publishes its transforms, and starts the simulation/ROS bridges.

### 3. Stop and return to the host

Press **Ctrl+C** in the launch terminal, then run inside Docker:

```bash
exit
```

After returning to the host terminal, revoke the display-access grant:

```bash
xhost -si:localuser:"$(id -un)"
```

For running directly on Ubuntu without Docker, use the separate
[native host build guide](docker/README.md#native-host-build).
See the [theatre documentation](src/yahboom_rosmaster/yahboom_rosmaster_gazebo/OPERATING_THEATRE.md)
and [UVC description](src/yahboom_rosmaster/uvc_robot_description/README.md)
for robot details and driving commands.

## Check UVC motion equations with the keyboard

The calculations now read the actual URDF: **80 mm wheel radius, 320.44 mm
wheel separation, +X forward, +Z left yaw, and positive-forward wheel joints**.
The base origin is under the drive axle; no 135 mm planar correction is used.
See [kinematics and testing](matlab_kinematics/README.md) for the equations and
MATLAB examples. These examples are mathematical checks; Gazebo supplies the
measured motion feedback.

To test this checkout using the existing Docker image, run on the **host**:

```bash
./docker/test-motion.sh
```

This opens a temporary GUI-enabled container using this checkout's source,
rebuilds the UVC keyboard tool and starts the theatre and tmux. It leaves your
existing development volumes untouched and uses an isolated ROS/Gazebo test
namespace. Press **Ctrl+B**, release, then **2**
to focus the teleop window, then start exactly one controller:

```bash
ros2 run uvc_robot_description uvc_keyboard
```

Use **W/S** forward/reverse, **A/D** turn in place,
**Q/E** forward curves, **Space/X** stop, and **Esc/Ctrl+C** stop and exit.
Hold/repeat keys; the command stops after 0.4 seconds without a key.
The screen compares equation-predicted wheel RPM with measured wheel speeds
and odometry. Use `./docker/test-motion.sh --headless` to test without GUI windows.

For an already updated and sourced Docker/native workspace, use two terminals:

```bash
ros2 launch yahboom_rosmaster_gazebo operating_theatre.launch.py
# In a second terminal with the same ROS environment:
ros2 run uvc_robot_description uvc_keyboard
```

Existing Docker images/volumes do not gain the new executable automatically.
After updating source inside a development volume, rebuild there:

```bash
colcon build --packages-select uvc_robot_description --symlink-install
source install/setup.bash
```

The host helper above handles this in a disposable container without needing a
new image build. For future fresh images, the Dockerfile also includes the
`matlab_kinematics/` directory; MATLAB itself is not installed in the image.

## Running a monocular SLAM trial in your own theatre

The monocular launch accepts the existing spawn arguments `x`, `y`, `z` and
`yaw`, plus a `world` value. The default world is
`operating_theatre_textured.world`. A bare world filename is resolved from the
Gazebo package's `worlds/` directory; an absolute path is passed through.

### Start a GUI-enabled container — host terminal

Grant local Docker display access and start the workspace with the display and
GPU-device flags:

```bash
xhost +local:docker
sudo docker compose run --rm \
  -e DISPLAY="$DISPLAY" \
  -v /tmp/.X11-unix:/tmp/.X11-unix:rw \
  --device /dev/dri \
  workspace bash
```

If the theatre world or model is not in the image, either rebuild the image, or
copy the files into both the source and installed package-share locations:

```bash
docker cp my_world.world CONTAINER:/home/itadmin/addison_ws/src/yahboom_rosmaster/yahboom_rosmaster_gazebo/worlds/
docker cp my_world.world CONTAINER:/home/itadmin/addison_ws/install/yahboom_rosmaster_gazebo/share/yahboom_rosmaster_gazebo/worlds/
```

Inside the container, source the workspace and launch Gazebo and monocular
ORB-SLAM3. Replace the world path and spawn values as needed:

```bash
source /etc/addison_ws.bash
ros2 launch yahboom_rosmaster_gazebo monocular_slam.launch.py \
  world:=operating_theatre_realistic.world \
  x:=0.0 y:=0.0 z:=0.02 yaw:=0.0
```

Keep that launch running in one tab. In another tab, start a manual trial:

```bash
source /etc/addison_ws.bash
bash scripts/run_slam_trial.sh RUN_NAME
```

The script starts the recorder and CPU profiler together. In manual mode it
prints the teleoperation command and records until Ctrl+C. The `--auto` mode
runs the fixed 50-second pattern and is valid only for the default theatre
spawn pose:

Keep `run_slam_trial.sh`, `slam_eval_recorder.py` and `cpu_profile.sh` in the
same directory inside the container, for example `/home/itadmin/`.

```bash
bash scripts/run_slam_trial.sh RUN_NAME --auto
```

`--seconds N` sets the CPU-profile duration. The auto motion pattern itself is
fixed. The wrapper always sends a zero `/cmd_vel` on exit because Gazebo
DiffDrive retains the last command.

The recorder defaults assume the mono camera is offset from `base_footprint` by
`cam_x 0.270` and `cam_z 1.940`. If the camera is moved, override them when
starting the recorder with `-p cam_x:=... -p cam_z:=...`.

Operating theatre model credit: from GrabCAD, "Operation Theater" by Hassan Ali, https://grabcad.com/library/operation-theater-1

### Driving the robot

- **Teleop:** in a separate container tab, run
  `ros2 run teleop_twist_keyboard teleop_twist_keyboard` while
  `run_slam_trial.sh RUN_NAME` records in manual mode.
- **Autonomous waypoints:** while `run_slam_trial.sh RUN_NAME` records in
  manual mode, run:
  `python3 ~/waypoint_driver.py --ros-args -p use_sim_time:=false -p waypoints:="1.5,-1.5; 3.0,-1.5; 3.0,1.5; 1.5,1.5"`.
  Press Ctrl+C in the trial tab once the driver prints `Route complete`.

Waypoint coordinates are world coordinates. Keep the straight line between
points clear, maintain at least 0.6 m from walls and furniture, and pass
`spawn_x`, `spawn_y` and `spawn_yaw` if the robot is not spawned at the origin.
Copy `waypoint_driver.py` to `/home/itadmin/` with the other trial scripts.

Before leaving the disposable container, copy the results out. Because the
container is started with `--rm`, results left inside it are lost when it exits:

```bash
docker cp CONTAINER:/home/itadmin/RUN_NAME ./RUN_NAME
python3 scripts/analyse_slam_run.py ./RUN_NAME
```

The analysis produces ATE RMSE after Sim(3) alignment, translational RPE per
1 m, rotational RPE in degrees per 1 m, tracking statistics, map-point output,
and CPU usage per process.

Known limitations:

- Monocular SLAM needs texture and parallax. Untextured walls may never
  initialise; that is a valid result to record.
- Monocular scale is arbitrary until Sim(3) alignment.
- The smoke test currently fails on this branch because it expects `/imu/data`,
  which was intentionally removed.
- The reference trajectory is noise-free Gazebo wheel odometry.
- `/clock` is not bridged by `monocular_slam.launch.py`; nodes using sim-time
  timers must run with `use_sim_time:=false`.

## Building on a low-memory laptop

ORB-SLAM3 and its C++ dependencies can use several gigabytes of memory while
compiling. Close other applications before building, and ensure the host has
at least 8 GB of swap available. Monitor memory in another terminal with:

```bash
free -h -s 2
```

The default build parallelism is one job (`BUILD_JOBS=1`) to keep peak memory low.
On machines with 16 GB+ RAM, override it:
`sudo env BUILD_JOBS=4 docker compose build`

Editing files under `docker/` (test and helper scripts) reuses the cached build and
rebuilds in seconds. Editing anything under `src/` recompiles the whole workspace,
including ORB-SLAM3, so expect a long build.

## Record CPU utilization during the experiment

Start a CPU recorder in a third terminal **before** building/launching the
simulation. Keep Terminal 1 (Gazebo/RViz) and Terminal 2 (keyboard) running as
usual. In an updated Docker workspace, the third terminal can run:

```bash
cd /home/itadmin/addison_ws
python3 docker/record_cpu.py --interval 0.5
```

No ROS sourcing is required for this command. Stop recording with Ctrl+C.
Timestamped CSVs and JSON summaries are saved under `cpu_recordings/`, which is
ignored by Git. They include host-wide/per-core CPU, per-process utilization,
and the recorder cgroup's usage/throttling (the container when run inside it).

For an already running container that does not have this new script yet, use
[the copy-and-run commands](docker/CPU_RECORDING.md#existing-running-docker-container-no-image-rebuild-required).
That guide also explains saving results onto the host before a disposable
container is removed and interpreting percentages: process 100% means one core,
while whole-host usage uses a 0–100% scale. These are sampled kernel counters,
not an instantaneous execution trace.

## Simulation scope

The UVC robot uses imported CAD visual geometry with approximated mass, inertia,
collision shapes and caster contacts. Lidar and IMU are simulation additions.
UV dose/disinfection physics are not implemented. Navigation dependencies are
included; a theatre SLAM map and UVC Nav2 configuration are still needed for
autonomous navigation.

## Source and attribution

The original Yahboom support packages come from
[Automatic Addison's yahboom_rosmaster](https://github.com/automaticaddison/yahboom_rosmaster),
starting from commit `6f99244`. Existing package license files are preserved.
The hospital and UVC visuals were converted from the CAD exports supplied for
this project. Original Downloads files are not required to run the simulation.

The repository includes `build/`, `install/`, and `log/` as a snapshot of the
current host workspace, in addition to all source and Docker configuration.
Generated setup files, CMake caches, and symbolic links can contain absolute paths
to `/home/itadmin/addison_ws` and `/opt/ros/jazzy`, so another machine may need a
fresh build. Credentials and local upstream Git metadata remain excluded.
Docker images are built separately rather than committed here.
