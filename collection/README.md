# 데이터 수집 (Cyclo Intelligence + Docker)

리더-팔로워 OMX로 시연 에피소드를 모으는 방법입니다. 다른 컴퓨터, 다른 로봇 세트에서도 이 폴더의 스크립트로 같은 방식으로 수집할 수 있습니다.
이 PC(Ubuntu 24.04, RTX 4050)와 새 리더/팔로워 세트로 2026-12-07에 실제로 수집하며 정리했습니다.

> 저장소 맨 위 README의 "재현 순서"는 원래 수집 방식(네이티브 ROS + `physical_ai_server`)입니다. 이 폴더는 ROBOTIS 도커 이미지와 Cyclo Intelligence 웹 UI로 수집하는 방식입니다.

## 1. 한 번만: 설치

필요한 것: Docker(현재 사용자가 `docker` 그룹), git, 인터넷. GPU는 수집에 필요 없습니다.

```bash
cd ~
git clone https://github.com/ha3l1m/omx-ornament-imitation.git
# ROBOTIS 저장소는 검증한 커밋으로 고정합니다 (최신 main은 패치나 컨테이너 이미지가 다를 수 있음)
git clone https://github.com/ROBOTIS-GIT/open_manipulator.git
git -C open_manipulator checkout cb94689            # 5.1.4-11, 이미지 robotis/open-manipulator:5.1.4
git clone https://github.com/ROBOTIS-GIT/cyclo_intelligence.git
git -C cyclo_intelligence checkout 9d6fa54          # 이미지 robotis/cyclo-intelligence:1.5.1
git -C cyclo_intelligence submodule update --init --recursive
```

컨테이너를 처음 만듭니다 (이미지를 받느라 오래 걸립니다).

```bash
~/open_manipulator/docker/container.sh start     # robotis/open-manipulator 컨테이너
~/cyclo_intelligence/docker/container.sh start   # robotis/cyclo-intelligence 컨테이너 (웹 UI)
```

경로가 다르면 `collection/device.env`의 `OM_DIR`, `CYCLO_DIR`을 고칩니다.

## 2. 로봇 세트마다 한 번: 기기 설정

보드 2개(리더는 노트북 직결 권장)와 고정 카메라를 꽂고, **텔레오퍼레이션은 끈 상태**에서:

```bash
cd ~/omx-ornament-imitation
collection/run.sh up                  # 컨테이너 켜기
python3 collection/setup_device.py    # 보드·카메라 찾기 + 손목 오프셋 측정 -> collection/device.env
collection/run.sh apply               # open_manipulator에 포트 인자 패치 + 오프셋 기록
```

- 리더와 팔로워는 모터 ID로 자동 구분합니다(리더 1~6, 팔로워 11~16). 모터는 읽기만 하고 움직이지 않습니다.
- 손목 오프셋: 두 팔을 손으로 같은 자세로 맞춘 뒤 Enter. 이 세트는 joint5만 약 -87°(-1.5140 rad) 차이가 났습니다. 다른 관절은 눈대중 오차 수준이라 0으로 둡니다.
- 오프셋만 다시 재려면 `python3 collection/setup_device.py --offset` 후 `collection/run.sh apply`.
- 보드 LED가 안 켜지면 케이블부터 의심하세요(충전 전용 케이블은 인식 안 됨).

## 3. 매번: 수집 시작 (터미널 5개)

| 터미널 | 명령 | 정상 |
|---|---|---|
| 0 | `collection/run.sh up` | 두 컨테이너 running |
| 1 | `collection/run.sh router` | 몇 줄 출력 후 멈춰 있음. **항상 제일 먼저** |
| 2 | `collection/run.sh teleop` | 리더를 움직이면 팔로워가 따라옴 |
| 3 | `collection/run.sh camera` | `Device ... not available` 오류 없음 |
| 4 | `collection/run.sh server` 다음 `collection/run.sh check` | `{"ok":true...}` 두 번, 카메라 ~30Hz, 관절 ~100Hz |
| 5 | `collection/run.sh recorder` | 대기 화면(파랑) |

텔레오퍼레이션 전에는 리더를 팔로워와 비슷한 자세로, 손목은 중립 근처에 둡니다.

`server`는 **라우터가 켜진 뒤** 실행해야 합니다. 수집 서버(Cyclo)가 라우터보다 먼저 켜지면 로봇 토픽을 못 받고, `orchestrator`/`cyclo_data` 서비스는 자동으로 켜지지 않아서 웹 UI에서 로봇 선택이 안 됩니다. `server`가 둘 다 처리합니다.

## 4. 에피소드 찍기

흐름: **대기 → 시연 → 저장 → 리셋 → 대기 …**

| 단계 | 터미널 5 (`recorder`) | 웹 UI (http://localhost:7080, Record 페이지) |
|---|---|---|
| 대기 → 시연 | `Enter` | Record Start (`Space`) |
| 시연 → 저장 | `Enter` | Save Episode (`Space`) |
| 시연 중 버리기 | `r` + `Enter` | Discard |
| 리셋 → 대기 | 30초 뒤 자동 (`Enter` = 바로) | - |
| 장신구 구성 바꾸기 | `4`/`6` + `Enter` | - |

- 둘 다 같은 명령을 보내므로 섞어 써도 됩니다(웹 UI에서 저장하면 리셋 타이머만 없이 바로 대기).
- 웹 UI를 쓸 때는 Task Information 세 칸을 `device.env`와 **똑같이** 맞춥니다(`Use server info` 버튼을 눌러도 됨). 다르면 다른 폴더에 저장됩니다.
- Task Num + Task Name이 데이터셋 폴더 하나입니다. 같은 값이면 에피소드가 0, 1, 2 …로 이어서 쌓입니다.
- `recorder`가 켜져 있으면 저장된 에피소드마다 장신구 구성(4개/6개)을 `ornament_config.csv`에 기록합니다(웹 UI로 저장해도 기록).

**여러 사람이 각자 모을 때**
- 로봇 세트마다 관절 영점과 움직임이 달라서, 세트별로 **Task Num을 다르게** 해 주세요(예: 세트 A는 `TASK_NUM=1`, 세트 B는 `TASK_NUM=2`). 같은 Task Name이라도 폴더가 나뉘어 나중에 어느 로봇 데이터인지 구분됩니다.
- 수집 데이터는 각자 PC에만 쌓입니다(git 대상 아님). 합칠 때는 폴더째 모아서 변환합니다.

**이 PC에서 모은 데이터셋의 규칙**
- `omx_f_ornament_hang_blue2`: 에피소드 0~43, **맨 오른쪽 파란 티**, 원형 2 + 하트 2 (0은 시험용).
- `omx_f_ornament_hang_blue2_middle`: 그 뒤부터 **가운데 파란 티**. 화면이 같고 거는 곳만 다르면 ACT가 구분하지 못하므로 거는 곳마다 데이터셋(Task Name)을 나눕니다.
- 장신구 위치는 매번 바꿉니다. 구성(4개/6개)은 `recorder`가 에피소드별로 기록합니다.
- 카메라, 트리, 흰 판, 매트는 수집 내내 움직이지 않습니다.

## 5. 저장 위치와 변환

에피소드는 `~/cyclo_intelligence/docker/workspace/rosbag2/Task_<num>_<name>_MCAP/<에피소드>/`에 쌓입니다(rosbag MCAP + camera1.mp4 + episode_info.json). git에는 올라가지 않습니다.

학습용 LeRobot 데이터셋으로 바꿀 때는 웹 UI의 변환에서 **fps 30, v2.1**을 고릅니다. fps를 안 정하면 15fps로 변환되는데, 이 저장소의 학습 스크립트와 기존 데이터는 30fps / v2.1입니다.

## 끄기

리더로 팔로워를 접힌 자세로 내린 뒤 `collection/run.sh stop` (또는 터미널 3 → 2 → 1 순서로 Ctrl+C). 끄면 팔로워 토크가 풀립니다.

## 검증한 범위

- 확인함: 이 PC에서 라우터·텔레오퍼레이션·카메라·수집 서버를 위 순서로 켜고, 터미널과 웹 UI 양쪽으로 에피소드 저장(카메라 30fps 프레임 손실 0, 관절 ~100Hz). `run.sh apply`는 깨끗한 open_manipulator(cb94689) 사본에서 두 번 실행해 결과가 같음.
- **확인하지 못함**: `setup_device.py`와 `run.sh`의 `up`/`teleop`/`camera`/`server`/`recorder`는 스크립트로 묶은 뒤 아직 실제 로봇에서 처음부터 돌려 보지 않았습니다(같은 명령을 손으로 실행해서는 확인함). 다른 컴퓨터에서 컨테이너를 처음 만드는 과정도 시험하지 않았습니다.
