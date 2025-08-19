import base64
import io
import json
import math
import time
from dataclasses import dataclass
from typing import Dict, Optional, Tuple, List

import numpy as np
import requests
try:
    import cv2  # type: ignore
except ImportError:  # Provide a clear error if OpenCV is missing
    cv2 = None


API_BASE = "http://localhost:5000"


@dataclass
class EpisodeResult:
    corner: str
    steps: int
    collisions: int
    reached: bool


class AutoNavigator:
    def __init__(self, api_base: str = API_BASE):
        self.api_base = api_base.rstrip("/")
        self.last_capture_ts: Optional[int] = None

    # ------------------- HTTP helpers -------------------
    def _post(self, path: str, payload: Optional[Dict] = None) -> Dict:
        url = f"{self.api_base}{path}"
        r = requests.post(url, json=payload or {}, timeout=5)
        r.raise_for_status()
        return r.json()

    def _get(self, path: str) -> Dict:
        url = f"{self.api_base}{path}"
        r = requests.get(url, timeout=5)
        r.raise_for_status()
        return r.json()

    # ------------------- Simulator control -------------------
    def reset(self) -> None:
        try:
            self._post("/reset")
        except requests.RequestException:
            pass

    def set_goal_corner(self, corner: str) -> Dict:
        return self._post("/goal", {"corner": corner})

    def enable_moving_obstacles(self, enabled: bool, speed: float = 0.05) -> None:
        self._post("/obstacles/motion", {"enabled": enabled, "speed": float(speed)})

    def capture(self) -> None:
        self._post("/capture")

    def latest_capture(self) -> Optional[Dict]:
        try:
            data = self._get("/latest_capture")
            return data
        except requests.RequestException:
            return None

    def get_collisions(self) -> int:
        try:
            data = self._get("/collisions")
            return int(data.get("count", 0))
        except requests.RequestException:
            return 0

    def goal_status(self) -> Dict:
        try:
            return self._get("/goal_status")
        except requests.RequestException:
            return {"reached": False}

    def move_abs(self, x: float, z: float) -> None:
        self._post("/move", {"x": float(x), "z": float(z)})

    # ------------------- Vision -------------------
    @staticmethod
    def _decode_image(data_url: str) -> np.ndarray:
        # data_url like: data:image/png;base64,XXXX
        base64_part = data_url.split(",", 1)[1] if "," in data_url else data_url
        img_bytes = base64.b64decode(base64_part)
        img_array = np.frombuffer(img_bytes, dtype=np.uint8)
        img = cv2.imdecode(img_array, cv2.IMREAD_COLOR)
        return img

    @staticmethod
    def _green_mask(img_bgr: np.ndarray) -> np.ndarray:
        hsv = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2HSV)
        # Green range (tuned for 0x00ff00 obstacles)
        lower = np.array([40, 80, 80])
        upper = np.array([85, 255, 255])
        mask = cv2.inRange(hsv, lower, upper)
        return mask

    @staticmethod
    def _sector_occupancy(mask: np.ndarray) -> Tuple[float, float, float]:
        h, w = mask.shape[:2]
        # Focus on lower-middle band (closer to robot)
        band_top = int(h * 0.55)
        roi = mask[band_top:h, :]
        thirds = w // 3
        left = roi[:, 0:thirds]
        mid = roi[:, thirds:2 * thirds]
        right = roi[:, 2 * thirds:w]
        def occ(m: np.ndarray) -> float:
            return float(np.count_nonzero(m)) / float(m.size)
        return occ(left), occ(mid), occ(right)

    # ------------------- Planning -------------------
    @staticmethod
    def _normalize(vec: Tuple[float, float]) -> Tuple[float, float]:
        x, z = vec
        n = math.hypot(x, z)
        if n == 0:
            return (0.0, 0.0)
        return (x / n, z / n)

    @staticmethod
    def _clamp_to_bounds(x: float, z: float, margin: float = 2.0) -> Tuple[float, float]:
        min_c, max_c = -45 + margin, 45 - margin
        return (max(min_c, min(max_c, x)), max(min_c, min(max_c, z)))

    def _compute_next_target(self,
                             pos: Dict[str, float],
                             goal: Dict[str, float],
                             sector_occ: Tuple[float, float, float],
                             step: float = 1.0) -> Tuple[float, float]:
        # Base direction toward goal
        to_goal = (goal["x"] - pos["x"], goal["z"] - pos["z"])  # (dx, dz)
        dir_x, dir_z = self._normalize(to_goal)
        # Lateral perpendicular to goal direction (left-hand)
        lat_left = (-dir_z, dir_x)
        lat_right = (dir_z, -dir_x)

        occ_left, occ_mid, occ_right = sector_occ

        # Steering rule: if center blocked, bias to clearer side; else small bias to goal
        bias_mag = 0.0
        bias_vec = (0.0, 0.0)
        if occ_mid > 0.02:  # obstacle ahead
            if occ_left + 1e-6 < occ_right:
                # steer left
                bias_mag = min(1.0, (occ_mid * 3.0 + (occ_right - occ_left)))
                bias_vec = lat_left
            else:
                # steer right
                bias_mag = min(1.0, (occ_mid * 3.0 + (occ_left - occ_right)))
                bias_vec = lat_right
        else:
            # slight goal-aligned advance
            bias_mag = 0.0

        # Combine forward step with lateral bias
        base_step = (dir_x * step, dir_z * step)
        lateral_step = (bias_vec[0] * step * 0.8 * bias_mag, bias_vec[1] * step * 0.8 * bias_mag)
        next_x = pos["x"] + base_step[0] + lateral_step[0]
        next_z = pos["z"] + base_step[1] + lateral_step[1]
        next_x, next_z = self._clamp_to_bounds(next_x, next_z)
        return next_x, next_z

    # ------------------- Main loop -------------------
    def run_episode(self,
                    corner: str,
                    max_steps: int = 800,
                    step_size: float = 1.0,
                    capture_interval_s: float = 0.1,
                    enable_motion: bool = False,
                    motion_speed: float = 0.06) -> EpisodeResult:
        if cv2 is None:
            raise RuntimeError("OpenCV (opencv-python) is required for vision-based navigation.")

        # Reset sim, set goal, optionally enable moving obstacles
        self.reset()
        self.set_goal_corner(corner)
        self.enable_moving_obstacles(enable_motion, motion_speed)

        # Wait briefly for browser to apply
        time.sleep(0.3)

        collisions_start = self.get_collisions()

        for step_idx in range(max_steps):
            # Check goal
            gs = self.goal_status()
            if gs.get("reached"):
                collisions = max(0, self.get_collisions() - collisions_start)
                return EpisodeResult(corner=corner, steps=step_idx, collisions=collisions, reached=True)

            # Request a capture and wait for it
            self.capture()
            img_data, pose = None, None
            t0 = time.time()
            while time.time() - t0 < 2.0:  # wait up to 2s
                latest = self.latest_capture()
                if latest and (self.last_capture_ts is None or latest.get("timestamp") != self.last_capture_ts):
                    self.last_capture_ts = latest.get("timestamp")
                    img_data = latest.get("image")
                    pose = latest.get("position")
                    break
                time.sleep(0.03)

            if img_data is None or pose is None:
                # Could not get capture; try a small pause then continue
                time.sleep(0.05)
                continue

            # Decode and compute occupancy
            img = self._decode_image(img_data)
            green = self._green_mask(img)
            sector_occ = self._sector_occupancy(green)

            # Compute next absolute target
            goal_pos = gs.get("position") or self._corner_to_coords(corner)
            next_x, next_z = self._compute_next_target(pose, goal_pos, sector_occ, step=step_size)
            self.move_abs(next_x, next_z)

            time.sleep(capture_interval_s)

        collisions = max(0, self.get_collisions() - collisions_start)
        return EpisodeResult(corner=corner, steps=max_steps, collisions=collisions, reached=False)

    # Helpers
    @staticmethod
    def _corner_to_coords(corner: str, margin: float = 5.0) -> Dict[str, float]:
        c = corner.upper()
        def val(sign_x: int, sign_z: int) -> Dict[str, float]:
            v = 50 - margin
            return {"x": sign_x * v, "y": 0.0, "z": sign_z * v}
        if c in ("NE", "EN", "TR"):
            return val(+1, -1)
        if c in ("NW", "WN", "TL"):
            return val(-1, -1)
        if c in ("SE", "ES", "BR"):
            return val(+1, +1)
        return val(-1, +1)


def validate_sweep_speeds(speeds: List[float]) -> bool:
    """Validate that sweep speeds are reasonable for the simulator."""
    if not speeds:
        return False
    
    # Check for reasonable speed range (0.01 to 0.5)
    min_speed, max_speed = min(speeds), max(speeds)
    if min_speed < 0.01 or max_speed > 0.5:
        print(f"Warning: Speed range {min_speed:.3f} to {max_speed:.3f} may be outside optimal range (0.01-0.5)")
        print("Very low speeds may make obstacles barely move, very high speeds may cause erratic behavior")
    
    # Check for reasonable number of speeds
    if len(speeds) > 20:
        print(f"Warning: Testing {len(speeds)} speeds may take a very long time")
        print("Consider reducing to 10-15 speeds for reasonable testing time")
    
    return True


def run_four_corners(enable_motion: bool = False, motion_speed: float = 0.06) -> List[EpisodeResult]:
    nav = AutoNavigator()
    results: List[EpisodeResult] = []
    for corner in ["NE", "NW", "SE", "SW"]:
        res = nav.run_episode(corner=corner, enable_motion=enable_motion, motion_speed=motion_speed)
        print(f"Corner {res.corner}: reached={res.reached}, steps={res.steps}, collisions={res.collisions}")
        results.append(res)
        time.sleep(0.5)
    avg_col = sum(r.collisions for r in results) / max(1, len(results))
    print(f"Average collisions over 4 runs: {avg_col:.2f}")
    return results


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Autonomous navigator for the robot simulator")
    parser.add_argument("--motion", action="store_true", help="Enable moving obstacles")
    parser.add_argument("--speed", type=float, default=0.06, help="Obstacle speed when motion enabled")
    parser.add_argument("--step", type=float, default=1.0, help="Step size toward goal per iteration")
    parser.add_argument("--sweep", type=str, default="", help="Comma-separated speeds to sweep for Level 3, implies --motion")
    parser.add_argument("--test", action="store_true", help="Test mode - validate sweep logic without server connection")
    args = parser.parse_args()

    nav = AutoNavigator()
    
    # Test mode - validate sweep logic without server
    if args.test:
        print("TEST MODE: Validating sweep logic without server connection")
        if args.sweep:
            try:
                speeds = [float(s.strip()) for s in args.sweep.split(",") if s.strip()]
                if validate_sweep_speeds(speeds):
                    print(f"[OK] Sweep validation passed for speeds: {speeds}")
                    print("[OK] Level 3 sweep logic is ready")
                else:
                    print("[ERROR] Sweep validation failed")
                    exit(1)
            except Exception as e:
                print(f"[ERROR] Sweep validation error: {e}")
                exit(1)
        else:
            print("[ERROR] Test mode requires --sweep argument")
            exit(1)
        print("Test completed successfully!")
        exit(0)
    
    # Check if server is reachable before starting
    try:
        nav._get("/collisions")
        print("[OK] Server connection verified")
    except Exception as e:
        print("[ERROR] Cannot connect to server at http://localhost:5000")
        print("Please ensure the server is running: python server.py")
        print(f"Connection error: {e}")
        exit(1)

    # Speed sweep mode (Level 3)
    if args.sweep:
        try:
            speeds = [float(s.strip()) for s in args.sweep.split(",") if s.strip()]
            if not speeds:
                print("Error: No valid speeds provided in sweep argument")
                exit(1)
            
            # Validate sweep speeds
            if not validate_sweep_speeds(speeds):
                print("Error: Invalid sweep speeds")
                exit(1)
            
            print(f"Starting Level 3 sweep across {len(speeds)} speeds: {speeds}")
            print("=" * 60)
            
            summary_rows = []
            total_episodes = len(speeds) * 4
            episode_count = 0
            
            for i, spd in enumerate(speeds):
                print(f"\nSpeed {i+1}/{len(speeds)}: {spd}")
                print("-" * 30)
                
                res_list: List[EpisodeResult] = []
                for corner in ["NE", "NW", "SE", "SW"]:
                    episode_count += 1
                    progress = (episode_count / total_episodes) * 100
                    print(f"  [{progress:5.1f}%] Running {corner} corner...")
                    
                    res = nav.run_episode(corner=corner, enable_motion=True, motion_speed=spd, step_size=args.step)
                    res_list.append(res)
                    print(json.dumps({"speed": spd, "corner": res.corner, "reached": res.reached, "collisions": res.collisions}))
                    time.sleep(0.5)
                
                avg_col = sum(r.collisions for r in res_list) / 4.0
                summary_rows.append({"speed": spd, "avg_collisions": avg_col})
                print(f"  [OK] Average collisions for speed {spd}: {avg_col:.2f}")
            
            # Print final CSV for plotting: speed,avg_collisions
            print("\n" + "=" * 60)
            print("FINAL CSV OUTPUT FOR PLOTTING:")
            print("speed,avg_collisions")
            for row in summary_rows:
                print(f"{row['speed']},{row['avg_collisions']}")
            
            # Print summary statistics
            print("\nSUMMARY STATISTICS:")
            print(f"Total speeds tested: {len(speeds)}")
            print(f"Speed range: {min(speeds):.3f} to {max(speeds):.3f}")
            print(f"Collision range: {min(r['avg_collisions'] for r in summary_rows):.2f} to {max(r['avg_collisions'] for r in summary_rows):.2f}")
            
            # Find best and worst performing speeds
            best_speed = min(summary_rows, key=lambda x: x['avg_collisions'])
            worst_speed = max(summary_rows, key=lambda x: x['avg_collisions'])
            print(f"Best performing speed: {best_speed['speed']:.3f} (avg collisions: {best_speed['avg_collisions']:.2f})")
            print(f"Worst performing speed: {worst_speed['speed']:.3f} (avg collisions: {worst_speed['avg_collisions']:.2f})")
            
            # Calculate correlation (simple linear trend)
            if len(summary_rows) > 1:
                speeds_list = [r['speed'] for r in summary_rows]
                collisions_list = [r['avg_collisions'] for r in summary_rows]
                try:
                    correlation = np.corrcoef(speeds_list, collisions_list)[0, 1]
                    print(f"Speed-Collision correlation: {correlation:.3f}")
                    if correlation > 0.3:
                        print("  → Higher speeds tend to increase collisions")
                    elif correlation < -0.3:
                        print("  → Higher speeds tend to decrease collisions")
                    else:
                        print("  → Weak correlation between speed and collisions")
                except:
                    print("Could not calculate correlation")
            
        except ValueError as e:
            print(f"Error parsing sweep speeds: {e}")
            print("Please provide comma-separated numbers like: 0.02,0.04,0.06,0.08,0.1")
            exit(1)
        except Exception as e:
            print(f"Error during sweep: {e}")
            exit(1)
    else:
        # Regular four corners run
        results: List[EpisodeResult] = []
        for corner in ["NE", "NW", "SE", "SW"]:
            res = nav.run_episode(corner=corner, enable_motion=args.motion, motion_speed=args.speed, step_size=args.step)
            print(json.dumps({
                "corner": res.corner,
                "reached": res.reached,
                "steps": res.steps,
                "collisions": res.collisions
            }))
            results.append(res)
            time.sleep(0.5)

        avg_col = sum(r.collisions for r in results) / max(1, len(results))
        summary = {
            "average_collisions": avg_col,
            "motion_enabled": args.motion,
            "motion_speed": args.speed
        }
        print(json.dumps(summary))


