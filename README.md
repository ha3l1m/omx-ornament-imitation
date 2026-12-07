# OMX 리더-팔로워 텔레오퍼레이션 + 모방학습 (장신구 걸기)

ROBOTIS OpenMANIPULATOR-X(OMX) 리더 팔로 시연을 모아서, 팔로워가 바닥의 장신구를 집어 나무의 **맨 왼쪽 파란 티**에 거는 동작을 ACT 정책으로 학습시키는 실습 기록입니다.
ROS 2 Jazzy, Ubuntu 24.04, RTX 4050 Laptop(6GB)에서 진행했습니다.

> 이 저장소에는 원본 ROBOTIS 소스가 들어 있지 않습니다. 직접 만든 스크립트, 원본에 적용한 패치, 시연 데이터, 설정 기록만 있습니다.

## 빠른 시작: 다른 컴퓨터에서 학습하기

로봇이 없어도 이 저장소의 시연 데이터만으로 ACT 정책을 학습할 수 있습니다. ROS는 필요 없습니다.

요구사항: Linux, Python 3.12, git, NVIDIA GPU(CUDA 12.8용 PyTorch가 돌아가는 드라이버).

```bash
git clone https://github.com/SujinJi/omx-ornament-imitation.git
cd omx-ornament-imitation
bash train/setup_env.sh            # ~/omx_train 에 소스와 파이썬 환경을 만듭니다
STEPS=20000 bash train/train_act.sh
```

- 결과는 `outputs/act_omx_f_ornament_hang_blue1_20000/checkpoints/` 아래에 5,000스텝마다 저장되고, 로봇에 쓸 모델은 `last/pretrained_model` 폴더입니다. `outputs/`는 git에 올라가지 않습니다.
- 환경 변수로 조절할 수 있습니다: `STEPS`, `BATCH`(기본 8), `WORKERS`, `SAVE_FREQ`, `DEVICE`, `OUT`, `WORK`(설치 위치). 출력 폴더가 이미 있으면 LeRobot이 덮어쓰지 않고 멈추니 `OUT`을 바꿔 주세요.
- 참고 수치(RTX 4050 6GB, 배치 8): GPU 메모리 약 2.7GB, 약 0.25초/스텝. 20,000스텝은 약 1시간 20분으로 **예상**됩니다(3,000스텝만 실제로 측정했습니다).

**검증한 범위**
- 확인함: 소스 받기, 패치 적용, 이 저장소의 데이터로 20스텝 학습과 체크포인트 저장(기존에 만든 환경을 연결해서 실행).
- **확인하지 못함**: `setup_env.sh`의 pip 설치 단계를 완전히 새로운 컴퓨터에서 처음부터 돌려 보지는 않았습니다. 안 되면 `train/requirements-train.txt`의 버전 고정을 확인하고 이슈로 알려 주세요.
- **확인하지 못함**: 이 데이터로 학습한 정책이 실제 로봇에서 장신구를 거는지는 아직 시험하지 않았습니다. 이전에 16개 에피소드로 3,000스텝 학습한 시험 모델은 손실이 10.2에서 0.71까지 내려갔고, 로봇은 팔을 뻗는 동작까지만 보였습니다.

## 데이터 더 모으기 (Docker + Cyclo Intelligence)

새 로봇 세트나 다른 컴퓨터에서 리더-팔로워로 에피소드를 더 모으는 방법은 [`collection/README.md`](collection/README.md)에 있습니다. 보드·카메라 자동 감지, 손목 오프셋 측정, 터미널별 실행 스크립트(`collection/run.sh`), 단계 안내·녹화 도구를 포함합니다.

## 학습한 모델을 로봇에서 쓰기

1. 로봇 PC(ROS 2 Jazzy, `physical_ai_server` 빌드)로 `pretrained_model` 폴더를 복사합니다.
2. 리더를 끄고 **팔로워만** 켭니다. 리더도 켜져 있으면 같은 토픽에 명령이 겹칩니다.
3. 아래 "재현 순서"의 카메라와 서버를 켠 뒤 `/task/command`로 START_INFERENCE를 보내고 `policy_path`에 폴더를 지정합니다.
4. 이 설정에서는 `episode_time_s`가 적용되지 않으니 `FINISH` 명령으로 직접 종료합니다. 처음에는 주변을 비우고 짧게 확인하세요.
5. 카메라는 `camera_reference/camera1_reference.jpg`와 같은 구도여야 합니다.

## 구성

| 경로 | 내용 |
|---|---|
| `train/` | 학습 전용 설치(`setup_env.sh`), 학습 실행(`train_act.sh`), 버전 고정(`requirements-train.txt`) |
| `tools/phase_beep.py`, `run_phase_beep.sh` | 수집 중 단계(준비/시연/저장/리셋)를 큰 글씨와 소리로 알려 주고, 키로 에피소드를 제어하는 터미널 UI |
| `camera_reference/` | 고정 카메라 기준 사진(시작 상태)과 사용 규칙 |
| `patches/` | 원본 저장소에 적용한 수정분 (`git apply`) |
| `dataset/omx_f_ornament_hang_blue1/` | LeRobot v2.1 형식 시연 데이터: 46개 에피소드, 37,126프레임, 30fps, 640x480 |

## 데이터셋

- 작업: "pick up the ornament from the mat and hang it on the leftmost blue peg of the tree"
- 관측: `observation.images.camera1`(고정 카메라 영상), `observation.state`(6), 행동: `action`(6)
- 매 에피소드마다 장신구 종류와 위치를 바꿨고, 거는 곳은 항상 맨 왼쪽 파란 티입니다.
- 길이는 20~38초(중앙값 26초). 실수로 길거나 짧아진 에피소드 3개는 지웠습니다.
- 영상에는 작업 공간(트리, 매트, 로봇)이 찍혀 있습니다.

## 재현 순서

1. **워크스페이스**: `~/omx_ws/src`에 `open_manipulator`, `dynamixel_hardware_interface`, `dynamixel_interfaces`, `DynamixelSDK`, `robotis_interfaces`, `physical_ai_tools`(lerobot 포함), `usb_cam`, `image_common`(jazzy)을 받고 `colcon build --symlink-install`.
2. **패치 적용**: `git apply patches/open_manipulator_omx_ai.patch`(open_manipulator 안에서), `git apply patches/lerobot_pyproject.patch`(lerobot 안에서).
3. **파이썬 환경**: `python3 -m venv --system-site-packages venv_lerobot`, torch 2.7.0+cu128, `pip install -e physical_ai_tools/lerobot`, 아래 버전 고정.
4. **텔레오퍼레이션**
   ```bash
   ros2 launch open_manipulator_bringup omx_ai.launch.py \
     follower_port:=/dev/serial/by-id/<FOLLOWER_OPENRB150> \
     leader_port:=/dev/serial/by-id/<LEADER_OPENRB150>
   ```
5. **카메라**
   ```bash
   ros2 launch open_manipulator_bringup camera_usb_cam.launch.py name:=camera1 \
     video_device:=/dev/v4l/by-id/<YOUR_CAMERA>
   ```
6. **서버와 수집**: `physical_ai_server`를 실행하고 `/set_robot_type`에 `omx_f`를 지정한 뒤, `/task/command`(START_RECORD)로 시작합니다. 설정: 준비 10초, 에피소드 120초, 리셋 30초, 30fps, `use_optimized_save_mode: true`. 다른 터미널에서 `tools/run_phase_beep.sh`를 켜 두면 단계 안내와 소리, `Enter`(일찍 끝내기), `r`(다시 찍기), `f`(종료)를 쓸 수 있습니다.
7. **학습**
   ```bash
   python -m lerobot.scripts.train \
     --dataset.repo_id=local/omx_f_ornament_hang_blue1 \
     --dataset.root=<dataset 경로> \
     --policy.type=act --policy.device=cuda --policy.push_to_hub=false \
     --batch_size=8 --num_workers=4 --steps=20000 --save_freq=5000 \
     --eval_freq=0 --wandb.enable=false --output_dir=outputs/act
   ```
   3,000스텝 시험 학습은 약 13분, 손실은 10.2에서 0.71까지 내려갔습니다. 로봇에서 성공 여부는 확인하지 않았습니다.

## 리더 손목 오프셋

리더와 팔로워의 손목(`joint5`) 영점이 달라서 리더 설정의 `joint5` 오프셋을 `-1.3238` rad로 맞췄습니다(`patches/open_manipulator_omx_ai.patch`). 두 로봇을 같은 자세로 놓고 값을 읽어서 뺀 값이고, 눈으로 맞춘 자세라 약 ±15°의 오차가 있습니다. 로봇이 다르면 직접 다시 측정해야 합니다.

## 겪은 문제와 해결

| 문제 | 해결 |
|---|---|
| 에피소드 저장에서 `int(AVRational)` 오류로 서버가 멈춤 | PyAV를 **14.2.0**으로 고정 (19.x는 LeRobot 포크와 맞지 않음) |
| 에피소드 저장이 35~48초 걸림 | `use_optimized_save_mode: true`로 약 2초 |
| `huggingface_hub` 임포트 오류 | `huggingface-hub==0.36.2`, `fsspec==2025.3.0`, `diffusers==0.35.x` |
| 시작 때 팔로워 손목 과부하(Overload 0x20) | 리더 손목을 중립 근처에 두고 시작, 팔로워를 재부팅 |
| 추론의 `episode_time_s`가 적용되지 않음 | `FINISH` 명령으로 직접 종료 |
| 데이터 편집 서비스 삭제 뒤 `index` 열이 0부터 시작하지 않음 | 삭제 후 `index` 열과 `episodes_stats.jsonl`을 다시 매김 |

## 라이선스

이 저장소의 스크립트, 문서, 시연 데이터는 [MIT 라이선스](LICENSE)입니다.
`patches/`의 수정분은 원본(ROBOTIS open_manipulator, LeRobot)의 일부를 고친 것이라 해당 원본 저장소의 라이선스를 따릅니다. 이 저장소가 받아서 쓰는 ROBOTIS, LeRobot, usb_cam 코드도 각 원본 저장소의 라이선스를 따릅니다.
