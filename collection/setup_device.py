#!/usr/bin/env python3
"""Detect this machine's leader/follower boards and camera, measure the leader wrist offset,
and write collection/device.env.

  python3 collection/setup_device.py            # detect boards + camera, ask to measure the offset
  python3 collection/setup_device.py --offset   # only re-measure the wrist offset

Needs the open_manipulator container running (`collection/run.sh up`) and teleoperation STOPPED:
the boards are opened directly, which fails or disturbs a running ros2_control.
Motors are only read (ping / present position); nothing moves and torque is not touched.
"""
import argparse
import glob
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ENV = os.path.join(HERE, "device.env")
EXAMPLE = os.path.join(HERE, "device.env.example")
CONTAINER = "open_manipulator"

# Runs inside the container (has dynamixel_sdk). Prints "<serial> <ids>" or "<serial> pos <id>=<rad> ...".
PROBE = r'''
import math, sys
from dynamixel_sdk import PortHandler, PacketHandler
mode, serials = sys.argv[1], sys.argv[2:]
for s in serials:
    p = PortHandler(f"/dev/serial/by-id/usb-ROBOTIS_OpenRB-150_{s}-if00"); ph = PacketHandler(2.0)
    if not (p.openPort() and p.setBaudRate(1000000)):
        print(s, "OPEN_FAIL"); continue
    if mode == "ping":
        ids = [i for i in list(range(1, 7)) + list(range(11, 17)) if ph.ping(p, i)[1] == 0]
        print(s, ",".join(map(str, ids)) or "-")
    else:
        out = []
        for i in (5, 15):
            v, r, _ = ph.read4ByteTxRx(p, i, 132)
            if r == 0:
                v = v - 2**32 if v > 2**31 else v
                out.append(f"{i}={(v - 2048) * 2 * math.pi / 4096:.4f}")
        print(s, "pos", *out)
    p.closePort()
'''


def sh(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def in_container(mode, serials):
    if sh(["docker", "inspect", "-f", "{{.State.Running}}", CONTAINER]).stdout.strip() != "true":
        sys.exit(f"'{CONTAINER}' container is not running: run `collection/run.sh up` first")
    if sh(["docker", "exec", CONTAINER, "python3", "-c", "import serial"]).returncode != 0:
        print("installing pyserial in the container (needed by dynamixel_sdk) ...")
        sh(["docker", "exec", CONTAINER, "pip", "install", "-q", "--break-system-packages", "pyserial"])
    r = sh(["docker", "exec", CONTAINER, "bash", "-c",
            'source /root/ros2_ws/install/setup.bash && python3 -c "$0" "$@"', PROBE, mode, *serials])
    if r.returncode != 0:
        sys.exit("probe failed:\n" + r.stderr[-2000:])
    return [line.split() for line in r.stdout.splitlines() if line.strip()]


def read_env():
    src = ENV if os.path.exists(ENV) else EXAMPLE
    return open(src).read()


def set_key(text, key, value):
    line = f"{key}={value}"
    if re.search(rf"^{key}=.*$", text, flags=re.M):
        return re.sub(rf"^{key}=.*$", line, text, flags=re.M)
    return text.rstrip("\n") + "\n" + line + "\n"


def detect_boards():
    serials = [re.search(r"OpenRB-150_([0-9A-F]+)-if00", p).group(1)
               for p in sorted(glob.glob("/dev/serial/by-id/usb-ROBOTIS_OpenRB-150_*-if00"))]
    print(f"OpenRB-150 boards: {serials or 'none'}")
    if len(serials) != 2:
        sys.exit("need exactly 2 boards (leader + follower). Check cables: the board LED must be on.")
    leader = follower = None
    for s, ids in in_container("ping", serials):
        print(f"  {s[:8]}: motor IDs {ids}")
        found = set(ids.split(",")) if ids not in ("-", "OPEN_FAIL") else set()
        if found >= {str(i) for i in range(1, 7)}:
            leader = s
        elif found >= {str(i) for i in range(11, 17)}:
            follower = s
    if not (leader and follower):
        sys.exit("could not tell leader (IDs 1-6) from follower (IDs 11-16). Is teleop stopped? Power on?")
    print(f"leader = {leader[:8]}   follower = {follower[:8]}")
    return leader, follower


def detect_camera():
    cams = [os.path.basename(p) for p in sorted(glob.glob("/dev/v4l/by-id/*-video-index0"))
            if "Integrated" not in p]
    if not cams:
        sys.exit("no external camera under /dev/v4l/by-id/")
    if len(cams) == 1:
        choice = cams[0]
    else:
        for i, c in enumerate(cams):
            print(f"  [{i}] {c}")
        default = next((i for i, c in enumerate(cams) if "SNAP_U2" in c), 0)
        ans = input(f"fixed camera to record [{default}]: ").strip()
        choice = cams[int(ans) if ans else default]
    print(f"camera = {choice}")
    return choice


def measure_offset(leader, follower):
    input("\nPut the leader and the follower in the SAME pose by hand (wrists facing the same way), "
          "then press Enter ...")
    pos = {}
    for row in in_container("pos", [leader, follower]):
        for kv in row[2:]:
            k, v = kv.split("=")
            pos[int(k)] = float(v)
    if 5 not in pos or 15 not in pos:
        sys.exit(f"could not read joint5 positions: {pos}")
    off = pos[15] - pos[5]
    print(f"leader joint5 {pos[5]:+.4f}  follower joint5 {pos[15]:+.4f}  ->  offset {off:+.4f} rad "
          f"({off * 57.2958:+.1f} deg)")
    return f"{off:.4f}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--offset", action="store_true", help="only re-measure the wrist offset")
    a = ap.parse_args()
    text = read_env()
    if a.offset:
        env = dict(re.findall(r"^(\w+)=(.*)$", text, flags=re.M))
        leader, follower = env["LEADER_SERIAL"], env["FOLLOWER_SERIAL"]
    else:
        leader, follower = detect_boards()
        text = set_key(text, "LEADER_SERIAL", leader)
        text = set_key(text, "FOLLOWER_SERIAL", follower)
        text = set_key(text, "CAMERA_ID", detect_camera())
    if a.offset or input("\nmeasure the wrist offset now? [Y/n] ").strip().lower() != "n":
        text = set_key(text, "WRIST_OFFSET", measure_offset(leader, follower))
    open(ENV, "w").write(text)
    print(f"\nwrote {ENV}\nnext: collection/run.sh apply   (writes ports + offset into open_manipulator)")


if __name__ == "__main__":
    main()
