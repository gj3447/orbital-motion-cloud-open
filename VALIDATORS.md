# 검사자를 찾습니다

검사자는 제출된 증명을 자기 컴퓨터에서 다시 검사하고 블록에 서명합니다. 지금은 운영자가 네 자리를 모두 갖고 있어서, **서로 모르는 세 분이 한 자리씩 맡아 주셔야** 운영자 혼자 장부를 바꿀 수 없게 됩니다.

*We need three independent people to take over validator seats from the operator. You need an always-on Linux computer. There is no pay:
the coin is a test coin with no monetary value.*

## 필요한 것

- 늘 켜 둘 수 있는 Linux 컴퓨터(메모리 4GB 이상), Python 3.10 이상, OpenSSL 3.5 이상, Lean 4.34.1, 격리 도구 `bwrap` 또는 Docker
  - Ubuntu 24.04는 기본 설정이 `bwrap`을 막을 수 있습니다. 보안 설정을 낮추지 말고 `docker pull debian:trixie-slim` 뒤 `OMC_SANDBOX=docker`로 실행하세요.
  - OpenSSL이 3.5보다 낮으면 따로 설치하고 `OMC_OPENSSL=/경로/openssl`로 알려 주세요. ARM 컴퓨터에서도 됩니다.
  - 격리나 Lean이 제대로 안 되면 노드가 켜지지 않고 이유를 보여 줍니다.
- 다른 검사자가 접속할 수 있는 주소 하나. 인터넷에 직접 여는 것보다 WireGuard 같은 사설망으로 검사자끼리만 잇는 것을 권합니다.

## 미리 아셔야 할 것

- **보수가 없습니다.** 시험 코인은 돈으로 바꿀 수 없고 본 코인으로 바꿔 준다는 약속도 없습니다.
- 언제든 그만둘 수 있습니다. 다만 네 명 중 두 명이 꺼지면 새 블록이 멈추니 미리 알려 주세요.
- 모르는 사람이 낸 증명을 컴퓨터에서 실행합니다. `bwrap`이나 Docker로 파일과 네트워크를 막지만 외부 보안 감사는 받지 않았습니다. 중요한 자료가 없는 컴퓨터를 쓰세요.
- 운영자는 여러분의 컴퓨터에 접속하지 않습니다. 비밀 키를 달라고 하지도 않습니다. **키 파일은 누구에게도 보내지 마세요.**

## 순서

1. `python3 omc_open.py key validator.pem`을 실행하고, 출력된 `omc1…` **주소만** GitHub 이슈로 알려 주세요.
2. 접속 주소는 이슈에 쓰지 말고 운영자와 따로 주고받습니다.
3. 투표권이 없는 상태로 노드를 켜서 장부를 끝까지 받는지 확인합니다.

   ```sh
   cp -r networks/open-1 my-node
   python3 omc_node.py run my-node --key validator.pem --host 내주소 --port 9640 --peer http://다른검사자:9640
   ```

4. 지금 검사자들이 새 명단에 서명하면 다음 블록부터 자동으로 투표합니다.

   ```sh
   python3 omc_node.py approve my-node http://127.0.0.1:9640 validator.pem yes.json --validator 주소1 --validator 주소2 --validator 주소3 --validator 주소4
   python3 omc_node.py council my-node http://127.0.0.1:9640 validator.pem yes-1.json yes-2.json yes-3.json
   ```

`~/.local/state/omc-open/`의 투표 기록을 지우거나, 같은 키를 두 컴퓨터에서 동시에 쓰면 안 됩니다. 두 번 투표하게 되어 장부가 갈라질 수 있습니다.
