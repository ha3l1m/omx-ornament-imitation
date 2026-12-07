#!/usr/bin/env python3
"""Terminal recorder for Cyclo Intelligence (OMX ornament task): big step display, beeps,
and keyboard control. Works alongside the web UI (both send the same commands).

Run inside the cyclo_intelligence container:
  docker exec -it cyclo_intelligence bash -ic 'python3 /workspace/phase_beep_cyclo.py'

Flow:  대기 -> 시연 -> 저장 (automatic) -> 리셋 (RESET_S s, then automatic) -> 대기 -> ...
  [Enter]      대기 -> start recording (시연)
               시연 -> save the episode
               리셋 -> end the reset early (go to 대기)
  r + [Enter]  시연      -> discard the current episode
  q + [Enter]  quit this tool (recording server keeps running)

It sends the same command sequence as the web UI's Rosbag Recorder panel in single-task mode:
start = START_SEGMENT(0), save = STOP_SEGMENT(0) + FINISH_EPISODE, discard = CANCEL_SEGMENT(0).
Task info below is sent with every command (SET_TASK_INFO once at startup).
"""
import os
import sys
import threading
import time

import rclpy
from rclpy.node import Node
from interfaces.msg import RecordingStatus, TaskInfo
from interfaces.srv import SendCommand

TASK_NUM = os.environ.get("TASK_NUM", "1")
TASK_NAME = os.environ.get("TASK_NAME", "omx_f_ornament_hang_blue2")
TASK_INSTRUCTION = os.environ.get(
    "TASK_INSTRUCTION",
    "pick up the ornament from the mat and hang it on the rightmost blue peg of the tree")
# Korean name of the target peg, taken from the instruction so the on-screen text always matches it
PEG_KO = next((ko for en, ko in (("rightmost", "맨 오른쪽"), ("leftmost", "맨 왼쪽"), ("middle", "가운데"))
               if en in TASK_INSTRUCTION), "지시문의")
# ornament setups on the mat; pick with "4"/"6" + Enter. Logged per saved episode.
CONFIGS = {"4": "원형 2 + 하트 2", "6": "원형 3 + 하트 3"}
DATASET_DIR = f"/workspace/rosbag2/Task_{TASK_NUM}_{TASK_NAME}_MCAP"
CONFIG_LOG = os.path.join(DATASET_DIR, "ornament_config.csv")  # episode_index,ornaments,setup,saved_at
RESET_S = int(os.environ.get("RESET_S", "30"))  # same reset time as the original collection

R, B = "\033[0m", "\033[1m"
GREEN, YELLOW, RED, BLUE, GREY = ("\033[1;97;42m", "\033[1;30;103m", "\033[1;97;41m",
                                  "\033[1;97;44m", "\033[1;97;100m")
CLEAR = "\033[2J\033[H"
Req = SendCommand.Request

# step: (color, title, instruction, beeps)
STEPS = {
    "대기": (BLUE, "대기",
             f"매트에 {{setup}}, 팔로워는 접힌 자세. 준비되면 [Enter] = 시연(녹화) 시작", 2),
    "시연": (GREEN, "시연 (녹화 중)",
             f"리더로 장신구를 집어 {PEG_KO} 파란 티에 거세요. 팔을 접은 뒤 [Enter] = 저장   r+[Enter] = 버리기", 1),
    "저장": (RED, "저장 중", "움직이지 말고 기다리세요 (끝나면 자동으로 리셋)", 1),
    "리셋": (YELLOW, "리셋",
             f"리더는 가만히. 건 장신구를 빼서 매트의 새 위치에 ({{setup}}). {RESET_S}초 뒤 자동으로 대기 (Enter = 바로 대기)", 2),
    "일시정지": (GREY, "일시정지", "", 1),
}
FLOW = ["대기", "시연", "저장", "리셋"]

HELP = (f"{B}키{R}  [Enter] 대기=시연 시작 / 시연=저장 / 리셋=바로 대기    r+[Enter] 시연=버리기    q+[Enter] 도구 종료\n"
        f"{B}구성{R}  4+[Enter] = 원형 2 + 하트 2    6+[Enter] = 원형 3 + 하트 3   (저장할 때 에피소드별로 기록)\n"
        f"{B}작업{R}  Task {TASK_NUM} / {TASK_NAME}\n"
        f"      \"{TASK_INSTRUCTION}\"")


def flow_line(active):
    parts = [f"{STEPS[n][0]} ▶ {n} {R}" if n == active else f" {n} " for n in FLOW]
    return "  →  ".join(parts) + "  →  (대기 → 시연 → 저장 → 리셋 반복)"


def bell(n):
    for _ in range(n):
        sys.stdout.write("\a")
        sys.stdout.flush()
        time.sleep(0.25)


def task_info():
    ti = TaskInfo()
    ti.task_num = TASK_NUM
    ti.task_name = TASK_NAME
    ti.task_type = "record"
    ti.task_instruction = [TASK_INSTRUCTION]
    ti.subtask_instruction = []
    ti.tags = ["inference_mode:simulation"]
    ti.control_hz = 100
    ti.inference_hz = 15
    ti.chunk_align_window_s = 0.3
    ti.inference_mode = "simulation"
    ti.action_request_mode = "async"
    ti.acceleration_mode = "pytorch"
    return ti


class Recorder(Node):
    def __init__(self):
        super().__init__("phase_beep_cyclo")
        self.latest = None
        self.last_key = None
        self.busy = False
        self.reset_until = 0.0  # READY before this time = 리셋, after = 대기
        self.config = os.environ.get("ORN", "4")
        self.prev_ep = None
        self.cli = self.create_client(SendCommand, "/task/command")
        self.create_subscription(RecordingStatus, "/data/recording/status", self.cb, 10)
        self.create_timer(0.5, self.tick)
        self.create_timer(0.2, self.redraw_on_step_change)
        print(CLEAR + HELP + "\n", flush=True)
        threading.Thread(target=self.setup_then_keys, daemon=True).start()

    # ---------- commands ----------
    def call(self, command, name):
        if not self.cli.wait_for_service(timeout_sec=3.0):
            self.say("/task/command 서비스가 없습니다 (orchestrator 꺼짐?)")
            return False
        req = Req()
        req.command = command
        req.task_info = task_info()
        req.segment_index = 0
        done = threading.Event()
        box = {}
        fut = self.cli.call_async(req)
        fut.add_done_callback(lambda f: (box.update(r=f.result()), done.set()))
        if not done.wait(15.0):
            self.say(f"{name}: 응답 없음 (15초)")
            return False
        res = box["r"]
        self.say(f"{name}: {'성공' if res.success else '실패'} {res.message}")
        return res.success

    def say(self, text):
        sys.stdout.write("\r\033[K  -> " + text + "\n")
        sys.stdout.flush()

    def step(self, m):
        if m.record_phase == RecordingStatus.RECORDING:
            return "시연"
        if m.record_phase == RecordingStatus.SAVING:
            return "저장"
        if m.record_phase == RecordingStatus.PAUSED:
            return "일시정지"
        return "리셋" if time.time() < self.reset_until else "대기"

    def phase(self):
        if not self.latest or time.time() - self.latest[1] > 3.0:
            return None
        return self.latest[0].record_phase

    def setup_then_keys(self):
        self.call(Req.SET_TASK_INFO, "작업 정보 설정")
        for line in sys.stdin:
            s = line.strip().lower()
            if s in CONFIGS:
                self.config = s
                self.say(f"구성 변경: {s}개 ({CONFIGS[s]}). 다음 저장부터 이 구성으로 기록합니다")
                self.last_key = None  # force redraw
                continue
            if s == "q":
                self.say("도구를 종료합니다 (수집 서버는 계속 실행 중)")
                os._exit(0)
            if self.busy:
                self.say("이전 명령 처리 중입니다. 잠시 후 다시 누르세요")
                continue
            ph = self.phase()
            self.busy = True
            try:
                if ph is None:
                    self.say("수집 서버 상태가 안 들어옵니다. orchestrator/cyclo_data가 켜져 있는지 확인하세요")
                elif s == "" and ph == RecordingStatus.READY and time.time() < self.reset_until:
                    self.reset_until = 0.0
                    self.say("리셋을 끝내고 대기로 넘어갑니다")
                elif s == "" and ph == RecordingStatus.READY:
                    self.call(Req.START_SEGMENT, "시연(녹화) 시작")
                elif s == "" and ph == RecordingStatus.RECORDING:
                    if self.call(Req.STOP_SEGMENT, "녹화 정지"):
                        if self.call(Req.FINISH_EPISODE, "에피소드 저장"):
                            self.reset_until = time.time() + RESET_S
                elif s == "r" and ph == RecordingStatus.RECORDING:
                    self.call(Req.CANCEL_SEGMENT, "이번 에피소드 버리기")
                elif s == "r":
                    self.say("시연(녹화) 중일 때만 버릴 수 있습니다")
                elif ph == RecordingStatus.SAVING:
                    self.say("저장 중입니다. 끝날 때까지 기다리세요")
            finally:
                self.busy = False

    # ---------- display ----------
    def log_saved(self, ep):
        try:
            done = set()
            if os.path.exists(CONFIG_LOG):
                done = {line.split(",")[0] for line in open(CONFIG_LOG).read().splitlines()[1:]}
            if str(ep) in done:
                return
            new = not os.path.exists(CONFIG_LOG)
            with open(CONFIG_LOG, "a") as f:
                if new:
                    f.write("episode_index,ornaments,setup,saved_at\n")
                f.write(f"{ep},{self.config},{CONFIGS[self.config]},{time.strftime('%Y-%m-%d %H:%M:%S')}\n")
            self.say(f"에피소드 {ep} 기록: 장신구 {self.config}개 ({CONFIGS[self.config]})")
        except OSError as e:
            self.say(f"구성 기록 실패: {e}")

    def cb(self, m, refresh=True):
        if refresh:
            self.latest = (m, time.time())
            ep = m.current_episode_number
            if self.prev_ep is not None and ep == self.prev_ep + 1:
                self.log_saved(self.prev_ep)  # works for saves from the web UI too
            self.prev_ep = ep
        st = self.step(m)
        key = (st, m.current_episode_number, self.config)
        if key == self.last_key:
            return
        self.last_key = key
        c, title, instr, beeps = STEPS[st]
        instr = instr.format(setup=CONFIGS[self.config])
        bar = "=" * 78
        print(CLEAR + HELP + "\n\n" + flow_line(st) + "\n\n" +
              f"{bar}\n{c} 에피소드 {m.current_episode_number}  |  {title} {R}   {B}장신구 {self.config}개 ({CONFIGS[self.config]}){R}\n{B}{instr}{R}\n{bar}",
              flush=True)
        for w in m.recording_warnings:
            print(f"{YELLOW} 경고 {R} {w}", flush=True)
        threading.Thread(target=bell, args=(beeps,), daemon=True).start()

    def redraw_on_step_change(self):
        # 리셋 -> 대기 happens on our own timer, not on a server status change
        if self.phase() is not None:
            self.cb(self.latest[0], refresh=False)

    def tick(self):
        if self.phase() is None:
            line = f"{GREY} 연결 대기 {R} 수집 서버 상태를 기다리는 중"
        else:
            m = self.latest[0]
            c, title, _, _ = STEPS[self.step(m)]
            st = self.step(m)
            if st == "리셋":
                t = f"남은 {int(self.reset_until - time.time()) + 1:3d}초"
            elif st == "시연":
                t = f"{int(m.proceed_time):3d}초"
            else:
                t = ""
            line = f"{c} {title} {R} {t}  (에피소드 {m.current_episode_number})"
        sys.stdout.write("\r\033[K" + line)
        sys.stdout.flush()


def main():
    rclpy.init()
    rclpy.spin(Recorder())


if __name__ == "__main__":
    main()
