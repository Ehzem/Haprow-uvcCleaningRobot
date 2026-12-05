#!/usr/bin/env python3
"""Metrics and map for a monocular ORB-SLAM3 run recorded by slam_eval_recorder.py.

usage: python3 analyse_slam_run.py RUN_DIR [--map-id N] [--delta 1.0]

Method (as in Campos et al., ORB-SLAM3, IEEE T-RO 2021, Sec. VII): the estimated camera
trajectory is aligned to the reference with a Sim(3) transformation (rotation, translation
and scale, Umeyama method) because pure monocular SLAM has no metric scale; accuracy is the
RMS absolute trajectory error (ATE) of the camera position after alignment.

Also reported: relative position error over a fixed travelled distance (drift), tracking
robustness from /orb_slam3/slam_status, and the ORB-SLAM3 map transformed to metres.

Outputs in RUN_DIR: metrics.json, metrics.txt, map_metric_map<N>.ply and, if matplotlib is
installed, trajectory_map.png and ate_over_time.png.
"""

import argparse
import csv
import json
import os
import sys

import numpy as np

TRACKING_OK = {2, 5}


def load_csv(path):
    with open(path, newline='') as f:
        rows = list(csv.DictReader(f))
    if not rows:
        return {}
    return {k: np.array([float(r[k]) for r in rows]) for k in rows[0]}


def load_ply(path):
    with open(path) as f:
        n = 0
        for line in f:
            if line.startswith('element vertex'):
                n = int(line.split()[-1])
            if line.strip() == 'end_header':
                break
        pts = [list(map(float, f.readline().split()[:3])) for _ in range(n)]
    return np.array(pts).reshape(-1, 3)


def save_ply(path, pts, comment):
    with open(path, 'w') as f:
        f.write(f'ply\nformat ascii 1.0\ncomment {comment}\nelement vertex {len(pts)}\n')
        f.write('property float x\nproperty float y\nproperty float z\nend_header\n')
        for p in pts:
            f.write(f'{p[0]:.4f} {p[1]:.4f} {p[2]:.4f}\n')


def umeyama(src, dst):
    """Sim(3) s, R, t minimising sum ||dst - (s R src + t)||^2 (Umeyama 1991)."""
    mu_s, mu_d = src.mean(0), dst.mean(0)
    X, Y = src - mu_s, dst - mu_d
    U, D, Vt = np.linalg.svd(Y.T @ X / len(src))
    S = np.eye(3)
    if np.linalg.det(U) * np.linalg.det(Vt) < 0:
        S[2, 2] = -1
    R = U @ S @ Vt
    s = np.trace(np.diag(D) @ S) / ((X ** 2).sum() / len(src))
    t = mu_d - s * R @ mu_s
    return s, R, t


def segment_pairs(gt, delta):
    """Index pairs (i, j) where j is the first pose at least `delta` metres of reference travel after i."""
    dist = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(gt, axis=0), axis=1))])
    pairs, j = [], 0
    for i in range(len(gt)):
        while j < len(gt) and dist[j] - dist[i] < delta:
            j += 1
        if j >= len(gt):
            break
        pairs.append((i, j))
    return pairs


def relative_errors(gt, est, pairs):
    """Translational RPE: error of each displacement over the segment pairs."""
    return np.array([np.linalg.norm((est[j] - est[i]) - (gt[j] - gt[i])) for i, j in pairs])


def quat_to_rot(q):
    x, y, z, w = q / np.linalg.norm(q)
    return np.array([[1 - 2*(y*y + z*z), 2*(x*y - z*w), 2*(x*z + y*w)],
                     [2*(x*y + z*w), 1 - 2*(x*x + z*z), 2*(y*z - x*w)],
                     [2*(x*z - y*w), 2*(y*z + x*w), 1 - 2*(x*x + y*y)]])


def rot_log(Rm):
    """Rotation vector (axis * angle) of a rotation matrix."""
    ang = np.arccos(np.clip((np.trace(Rm) - 1) / 2, -1.0, 1.0))
    if ang < 1e-9:
        return np.zeros(3)
    v = np.array([Rm[2, 1] - Rm[1, 2], Rm[0, 2] - Rm[2, 0], Rm[1, 0] - Rm[0, 1]])
    return v * ang / (2 * np.sin(ang))


def wrap(a):
    return (a + np.pi) % (2 * np.pi) - np.pi


def rotational_errors(est_q, gt_yaw, pairs):
    """Rotational RPE [deg]: heading change over each segment, ORB-SLAM3 vs reference.
    ORB-SLAM3 poses are camera-to-world in optical axes (y down), so heading change is
    minus the y component of the relative rotation vector."""
    Rs = [quat_to_rot(q) for q in est_q]
    errs = []
    for i, j in pairs:
        d_est = -rot_log(Rs[i].T @ Rs[j])[1]
        d_gt = wrap(gt_yaw[j] - gt_yaw[i])
        errs.append(abs(wrap(d_est - d_gt)))
    return np.degrees(np.array(errs))


def tracking_stats(status):
    t, st, mid = status['t'], status['tracking_state'].astype(int), status['map_id'].astype(int)
    ok = np.isin(st, list(TRACKING_OK))
    first_ok = t[ok][0] - t[0] if ok.any() else None
    losses = int(np.sum(ok[:-1] & ~ok[1:]))
    after = ok[np.argmax(ok):] if ok.any() else ok
    return {
        'status_messages': int(len(t)),
        'duration_s': round(float(t[-1] - t[0]), 2),
        'frames_tracking_ok_pct': round(100.0 * float(ok.mean()), 1),
        'frames_tracking_ok_after_init_pct': round(100.0 * float(after.mean()), 1) if ok.any() else 0.0,
        'time_to_first_tracking_s': None if first_ok is None else round(float(first_ok), 2),
        'tracking_losses': losses,
        'map_resets': int(np.sum(mid[1:] != mid[:-1])),
        'maps_used': sorted(set(int(m) for m in mid)),
    }


def stats(e):
    return {'rmse': float(np.sqrt(np.mean(e ** 2))), 'mean': float(np.mean(e)),
            'median': float(np.median(e)), 'max': float(np.max(e)), 'n': int(len(e))}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('run_dir')
    ap.add_argument('--map-id', type=int, default=None, help='map to evaluate (default: most poses)')
    ap.add_argument('--delta', type=float, default=1.0, help='travel distance for relative error [m]')
    a = ap.parse_args()

    pairs = load_csv(os.path.join(a.run_dir, 'pairs.csv'))
    status = load_csv(os.path.join(a.run_dir, 'status.csv'))
    if not pairs or not status:
        sys.exit('pairs.csv or status.csv is empty: did ORB-SLAM3 initialise during the recording?')

    ok = np.isin(pairs['tracking_state'].astype(int), list(TRACKING_OK))
    maps, counts = np.unique(pairs['map_id'][ok].astype(int), return_counts=True)
    if len(maps) == 0:
        sys.exit('No poses recorded while tracking was OK.')
    map_id = a.map_id if a.map_id is not None else int(maps[np.argmax(counts)])
    sel = ok & (pairs['map_id'].astype(int) == map_id)
    if sel.sum() < 10:
        sys.exit(f'Only {sel.sum()} tracked poses in map {map_id}: too few to evaluate.')

    t = pairs['t'][sel] - pairs['t'][sel][0]
    est = np.column_stack([pairs['est_x'], pairs['est_y'], pairs['est_z']])[sel]
    gt = np.column_stack([pairs['gt_x'], pairs['gt_y'], pairs['gt_z']])[sel]
    est_q = np.column_stack([pairs['est_qx'], pairs['est_qy'], pairs['est_qz'], pairs['est_qw']])[sel]
    gt_yaw = pairs['gt_yaw'][sel]

    s, R, tr = umeyama(est, gt)
    est_al = (s * (R @ est.T)).T + tr
    ate = np.linalg.norm(est_al - gt, axis=1)
    path = float(np.sum(np.linalg.norm(np.diff(gt, axis=0), axis=1)))
    seg = segment_pairs(gt, a.delta) if path > a.delta else []
    rpe = relative_errors(gt, est_al, seg) if seg else np.array([])
    rpe_rot = rotational_errors(est_q, gt_yaw, seg) if seg else np.array([])

    result = {
        'evaluated_map_id': map_id,
        'poses_evaluated': int(sel.sum()),
        'poses_per_map_when_tracking': {int(m): int(c) for m, c in zip(maps, counts)},
        'reference_path_length_m': round(path, 3),
        'alignment': 'Sim(3) Umeyama, camera positions',
        'sim3_scale_metres_per_orb_unit': float(s),
        'ate_m': {k: (round(v, 4) if isinstance(v, float) else v) for k, v in stats(ate).items()},
        'ate_rmse_pct_of_path': round(100.0 * float(np.sqrt(np.mean(ate ** 2))) / path, 2) if path > 0 else None,
        f'relative_error_per_{a.delta:g}m': ({k: (round(v, 4) if isinstance(v, float) else v)
                                              for k, v in stats(rpe).items()} if len(rpe) else 'path too short'),
        f'rpe_rotation_deg_per_{a.delta:g}m': ({k: (round(v, 3) if isinstance(v, float) else v)
                                               for k, v in stats(rpe_rot).items()} if len(rpe_rot) else 'path too short'),
        'tracking': tracking_stats(status),
    }

    # Map in metres: same Sim(3) applied to the map points of the evaluated map
    ply_in = os.path.join(a.run_dir, f'map_points_map{map_id}.ply')
    map_m = None
    if os.path.exists(ply_in):
        pts = load_ply(ply_in)
        if len(pts):
            map_m = (s * (R @ pts.T)).T + tr
            save_ply(os.path.join(a.run_dir, f'map_metric_map{map_id}.ply'), map_m,
                     f'ORB-SLAM3 map {map_id} in odom frame, metres (Sim3-aligned)')
            result['map_points'] = int(len(map_m))
    else:
        result['map_points'] = f'no {os.path.basename(ply_in)} found'

    with open(os.path.join(a.run_dir, 'metrics.json'), 'w') as f:
        json.dump(result, f, indent=2)
    lines = [f'Monocular ORB-SLAM3 evaluation: {a.run_dir}',
             f"Map evaluated: {map_id} ({result['poses_evaluated']} poses, reference path {path:.2f} m)",
             f"ATE RMSE: {result['ate_m']['rmse']:.3f} m ({result['ate_rmse_pct_of_path']} % of path), "
             f"mean {result['ate_m']['mean']:.3f}, median {result['ate_m']['median']:.3f}, max {result['ate_m']['max']:.3f} m",
             f"RPE translation per {a.delta:g} m: " + (f"RMSE {result[f'relative_error_per_{a.delta:g}m']['rmse']:.3f} m, "
                                                       f"median {result[f'relative_error_per_{a.delta:g}m']['median']:.3f} m"
                                                       if len(rpe) else 'path too short'),
             f"RPE rotation per {a.delta:g} m: " + (f"RMSE {result[f'rpe_rotation_deg_per_{a.delta:g}m']['rmse']:.2f} deg, "
                                                    f"median {result[f'rpe_rotation_deg_per_{a.delta:g}m']['median']:.2f} deg"
                                                    if len(rpe_rot) else 'path too short'),
             f"Sim(3) scale: {s:.4f} m per ORB unit",
             f"Tracking OK after initialisation: {result['tracking']['frames_tracking_ok_after_init_pct']} % of frames "
             f"(whole recording incl. idle time before driving: {result['tracking']['frames_tracking_ok_pct']} %)",
             f"Tracking losses {result['tracking']['tracking_losses']}, map resets {result['tracking']['map_resets']}, "
             f"time from recorder start to first tracking {result['tracking']['time_to_first_tracking_s']} s "
             f"(only meaningful if driving started with the recorder)",
             f"Map points: {result['map_points']}"]
    with open(os.path.join(a.run_dir, 'metrics.txt'), 'w') as f:
        f.write('\n'.join(lines) + '\n')
    print('\n'.join(lines))

    try:
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt
    except ImportError:
        print('matplotlib not installed: skipping plots (pip install matplotlib)')
        return

    fig, ax = plt.subplots(figsize=(7, 6))
    if map_m is not None:
        keep = (map_m[:, 2] > 0.05) & (map_m[:, 2] < 3.0)
        ax.scatter(map_m[keep, 0], map_m[keep, 1], s=2, c='0.6', label='ORB-SLAM3 map points (metric)')
    ax.plot(gt[:, 0], gt[:, 1], 'k-', lw=2, label='Reference (wheel odometry)')
    ax.plot(est_al[:, 0], est_al[:, 1], 'r--', lw=1.5, label='ORB-SLAM3 (Sim(3)-aligned)')
    ax.plot(gt[0, 0], gt[0, 1], 'go', label='Start')
    ax.set_xlabel('x [m]'); ax.set_ylabel('y [m]'); ax.axis('equal'); ax.grid(True); ax.legend(loc='best', fontsize=8)
    ax.set_title(f'Top-down view, ATE RMSE {result["ate_m"]["rmse"]:.3f} m')
    fig.tight_layout(); fig.savefig(os.path.join(a.run_dir, 'trajectory_map.png'), dpi=200)

    fig, ax = plt.subplots(figsize=(7, 3))
    ax.plot(t, ate, 'b-')
    ax.set_xlabel('time [s]'); ax.set_ylabel('position error [m]'); ax.grid(True)
    ax.set_title('Absolute trajectory error over time')
    fig.tight_layout(); fig.savefig(os.path.join(a.run_dir, 'ate_over_time.png'), dpi=200)
    print('Saved trajectory_map.png and ate_over_time.png')


if __name__ == '__main__':
    main()
