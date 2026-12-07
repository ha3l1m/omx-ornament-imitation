#!/usr/bin/env bash
# One entry point for leader-follower data collection with ROBOTIS Cyclo Intelligence.
# Open one terminal per long-running step, in this order:
#
#   collection/run.sh up         # once: start both containers
#   collection/run.sh router     # terminal 1: Zenoh router            (keep open)
#   collection/run.sh teleop     # terminal 2: leader -> follower       (keep open)
#   collection/run.sh camera     # terminal 3: fixed camera             (keep open)
#   collection/run.sh server     # terminal 4: restart recorder + start its services (returns)
#   collection/run.sh check      # terminal 4: topic rates (camera ~30 Hz, joints ~100 Hz)
#   collection/run.sh recorder   # terminal 5: step display + Enter/r keys (web UI also works)
#
# Other: apply (write ports + wrist offset into open_manipulator), stop (fold the arm first!).
# Settings come from collection/device.env (make it with: python3 collection/setup_device.py).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(dirname "$HERE")"
ENV_FILE="${DEVICE_ENV:-$HERE/device.env}"
[ -f "$ENV_FILE" ] || { echo "missing $ENV_FILE - run: python3 collection/setup_device.py"; exit 1; }
# shellcheck disable=SC1090
source "$ENV_FILE"
OM=open_manipulator
CY=cyclo_intelligence
LEADER_PORT="/dev/serial/by-id/usb-ROBOTIS_OpenRB-150_${LEADER_SERIAL}-if00"
FOLLOWER_PORT="/dev/serial/by-id/usb-ROBOTIS_OpenRB-150_${FOLLOWER_SERIAL}-if00"
# 'bash -ic' so the container's .bashrc sets RMW_IMPLEMENTATION=rmw_zenoh_cpp and ROS_DOMAIN_ID=30
om() { docker exec -it "$OM" bash -ic "$1"; }

running() { [ "$(docker inspect -f '{{.State.Running}}' "$1" 2>/dev/null)" = "true" ]; }

case "${1:-help}" in
  up)
    for c in "$OM" "$CY"; do
      if running "$c"; then echo "$c: already running"
      elif docker inspect "$c" >/dev/null 2>&1; then docker start "$c" >/dev/null && echo "$c: started"
      elif [ "$c" = "$OM" ]; then "$OM_DIR/docker/container.sh" start
      else "$CYCLO_DIR/docker/container.sh" start
      fi
    done ;;

  apply)
    # 1) omx_ai.launch.py takes follower_port/leader_port arguments (run.sh teleop passes them)
    P="$REPO/patches/open_manipulator_omx_ai_ports.patch"
    if git -C "$OM_DIR" apply --check "$P" 2>/dev/null; then git -C "$OM_DIR" apply "$P"; echo "ports patch applied"
    elif grep -q "follower_port" "$OM_DIR/open_manipulator_bringup/launch/omx_ai.launch.py"; then echo "ports patch already applied"
    else echo "ports patch does not apply - check $OM_DIR"; exit 1; fi
    # 2) leader joint5 offset (5th entry of joint_trajectory_command_broadcaster.offsets)
    python3 - "$OM_DIR/open_manipulator_bringup/config/omx_l_leader_ai/hardware_controller_manager.yaml" "$WRIST_OFFSET" <<'PY'
import re, sys
path, off = sys.argv[1], float(sys.argv[2])
s = open(path).read()
m = re.search(r"(joint_trajectory_command_broadcaster:.*?offsets:\n)((?:\s+- .*\n){6})", s, re.S)
if not m:
    sys.exit("offsets block not found in " + path)
lines = m.group(2).splitlines(keepends=True)
indent = re.match(r"(\s+)-", lines[4]).group(1)
lines[4] = f"{indent}- {off:.4f}  # joint5 wrist offset (collection/device.env)\n"
open(path, "w").write(s[:m.start(2)] + "".join(lines) + s[m.end(2):])
print(f"leader joint5 offset = {off:.4f} rad")
PY
    ;;

  router)  om 'ros2 run rmw_zenoh_cpp rmw_zenohd' ;;

  teleop)
    echo "Leader wrist near neutral, follower area clear. Ctrl+C stops (fold the arm first)."
    om "ros2 launch open_manipulator_bringup omx_ai.launch.py follower_port:=$FOLLOWER_PORT leader_port:=$LEADER_PORT" ;;

  camera)
    # usb_cam does not follow the relative by-id symlink: pass the resolved /dev/videoN
    DEV="$(readlink -f "/dev/v4l/by-id/$CAMERA_ID")"
    [ -e "$DEV" ] || { echo "camera /dev/v4l/by-id/$CAMERA_ID not found"; exit 1; }
    om "ros2 launch open_manipulator_bringup camera_usb_cam.launch.py name:=camera1 video_device:=$DEV" ;;

  server)
    # must run after the router is up, otherwise the recorder never connects to the robot
    docker restart "$CY" >/dev/null && echo "restarted $CY, waiting for its API ..."
    for _ in $(seq 30); do curl -sf http://127.0.0.1:7100/services >/dev/null && break; sleep 1; done
    for s in orchestrator cyclo_data; do
      printf '%s: ' "$s"; curl -s -X POST "http://127.0.0.1:7100/services/$s/start"; echo
    done
    echo "web UI: http://localhost:7080  (robot: omx_f)" ;;

  check)
    for t in /camera1/image_raw/compressed /joint_states /leader/joint_trajectory; do
      printf '%-32s ' "$t"
      docker exec "$OM" bash -ic "timeout -s INT 4 ros2 topic hz $t 2>/dev/null | grep average | tail -1" 2>/dev/null || true
      echo
    done ;;

  recorder)
    docker cp "$HERE/phase_beep_cyclo.py" "$CY:/workspace/phase_beep_cyclo.py" >/dev/null
    docker exec -it -e TASK_NUM="$TASK_NUM" -e TASK_NAME="$TASK_NAME" -e TASK_INSTRUCTION="$TASK_INSTRUCTION" \
      -e ORN="${ORN:-4}" -e RESET_S="${RESET_S:-30}" "$CY" bash -ic 'python3 /workspace/phase_beep_cyclo.py' ;;

  stop)
    read -r -p "Is the follower folded/resting? Torque turns off. [y/N] " a
    [ "$a" = "y" ] || exit 1
    docker exec "$OM" pkill -INT -f "ros2 launch|usb_cam|rmw_zenohd" || true ;;

  *) sed -n '2,15p' "$0" ;;
esac
