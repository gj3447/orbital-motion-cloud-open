# 검사자를 찾습니다

검사자는 제출된 증명을 자기 컴퓨터에서 다시 검사하고 블록에 서명합니다. 지금은 운영자가 네 자리를 모두 갖고 있어서, **서로 모르는 세 분이 한 자리씩 맡아 주셔야** 운영자 혼자 장부를 바꿀 수 없게 됩니다.

*We need three independent people to take over validator seats from the operator. You need an always-on Linux computer. There is no pay:
the coin is a test coin with no monetary value.*

## 필요한 것

- 늘 켜 둘 수 있는 Linux 컴퓨터(메모리 4GB 이상, 디스크 4GB 이상), Python 3.10 이상, `curl`, `git`
  - 나머지는 `./setup.sh`가 준비합니다. OpenSSL이 3.5보다 낮으면 빌드하므로 컴파일러가 필요합니다(Ubuntu: `sudo apt install build-essential perl`).
  - Ubuntu 24.04처럼 `bwrap`을 막는 컴퓨터에는 Docker가 있어야 합니다. 보안 설정을 낮추지 마세요. ARM 컴퓨터에서도 됩니다.
  - 격리나 Lean이 제대로 안 되면 노드가 켜지지 않고 이유를 보여 줍니다.
- 다른 검사자가 접속할 수 있는 주소 하나. 인터넷에 직접 여는 것보다 WireGuard 같은 사설망으로 검사자끼리만 잇는 것을 권합니다.

## 미리 아셔야 할 것

- **보수가 없습니다.** 시험 코인은 돈으로 바꿀 수 없고 본 코인으로 바꿔 준다는 약속도 없습니다.
- 언제든 그만둘 수 있습니다. 다만 네 명 중 두 명이 꺼지면 새 블록이 멈추니 미리 알려 주세요.
- 모르는 사람이 낸 증명을 컴퓨터에서 실행합니다. `bwrap`이나 Docker로 파일과 네트워크를 막지만 외부 보안 감사는 받지 않았습니다. 중요한 자료가 없는 컴퓨터를 쓰세요.
- 운영자는 여러분의 컴퓨터에 접속하지 않습니다. 비밀 키를 달라고 하지도 않습니다. **키 파일은 누구에게도 보내지 마세요.**

## 순서

**여러분이 하는 일**

1. 준비하고 키를 만듭니다. 출력된 `omc1…` **주소만** GitHub 이슈로 알려 주세요.

   ```sh
   git clone https://github.com/gj3447/orbital-motion-cloud-open && cd orbital-motion-cloud-open
   ./setup.sh && . .omc/env.sh
   python3 omc_open.py key validator.pem
   ```

2. 접속 주소는 이슈에 쓰지 말고 운영자와 따로 주고받습니다.
3. 투표권이 없는 상태로 노드를 켜서 장부를 끝까지 받는지 확인합니다. 터미널을 닫아도 돌게 하려면 `systemd`나 `tmux`를 쓰세요.

   ```sh
   cp -r networks/open-1 my-node
   python3 omc_node.py run my-node --key validator.pem --host 내주소 --port 9640 --peer http://다른검사자:9640
   curl http://내주소:9640/status            # height와 head가 다른 검사자와 같으면 됩니다
   ```

4. 노드를 켜 두면 됩니다. 명단이 바뀐 다음 블록부터 자동으로 투표합니다.

**지금 검사자가 하는 일:** 새 검사자의 주소를 `--peer`에 더하고, 네 명 중 세 명이 새 명단에 서명해 올립니다.

```sh
python3 omc_node.py approve my-node http://127.0.0.1:9640 내키.pem yes-1.json --validator 주소1 --validator 주소2 --validator 주소3 --validator 주소4
python3 omc_node.py council my-node http://127.0.0.1:9640 내키.pem yes-1.json yes-2.json yes-3.json
```

한 분만 바뀌면 운영자는 여전히 혼자 장부를 확정할 수 있고, 두 분이면 혼자 멈출 수 있습니다. **세 분이 모두 바뀌어야** 둘 다 못 합니다.

`~/.local/state/omc-open/`의 투표 기록을 지우거나, 같은 키를 두 컴퓨터에서 동시에 쓰면 안 됩니다. 두 번 투표하게 되어 장부가 갈라질 수 있습니다.
