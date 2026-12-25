# P2P 시험망

`omc_node.py`로 만든 시험망 4개입니다. 창립자 몫만 다르고 나머지 규칙은 같습니다.
**2026-12-25에 창립자 몫이 없는 `d-no-founder`로 정했습니다.** 나머지 셋은 비교 기록이며 이어 가지 않습니다.
코인은 모두 시험용 tMHC이며 돈으로 바꿀 수 없고 판매하지 않습니다.

*Four test networks that differ only in the founder share. `d-no-founder` was chosen: no founder share, no premine. Blocks need signatures from 3 of 4 validators, all ML-DSA-65.
At present one operator holds all four validator keys, so these networks are not decentralised yet.*

네 곳에서 똑같이 문제 하나(10 tMHC)를 풀고 창립자 주소로 1 tMHC를 보내 봤습니다. 아래는 송금 전 잔액입니다.

| 시험망 | 창립자 몫 | 푼 사람 | 창립자 | 창립자 비율 |
|---|---|---|---|---|
| `a-genesis-50` | 총량의 50%를 시작할 때 | 10 | 500,000 | 99.998% |
| `b-stream-50` | 발행될 때마다 50% | 5 | 5 | 50% |
| `c-stream-20` | 발행될 때마다 20% | 8 | 2 | 20% |
| **`d-no-founder` (선택)** | 없음 | 10 | 0 | 0% |

## 블록이 만들어지는 방법

- **합의:** [Tendermint](https://arxiv.org/abs/1807.04938) 방식입니다. 검사자 4명 중 3명이 서명해야 블록이 확정되고, 1명이 꺼지거나 거짓말해도 계속됩니다.
  2명 이상이 짜면 안전을 보장하지 못합니다. **코인이 많아도 투표권은 늘지 않습니다.**
- **양자내성:** 송금, 증명 제출, 검사자 투표가 모두 ML-DSA-65(FIPS 204) 서명이고 해시는 SHA-384입니다. 타원곡선 서명은 쓰지 않습니다.
- **증명 도둑 막기:** 먼저 증명의 해시만 블록에 올리고(`seal`) 다음 블록에서 공개합니다. 공개된 증명을 베껴도 보상을 받지 못합니다.
- **재시작:** 검사자는 투표를 보내기 전에 디스크에 적어서, 꺼졌다 켜져도 같은 자리에 두 번 투표하지 않습니다.

## 직접 확인하고 돌려 보기

```sh
python3 omc_node.py audit networks/d-no-founder       # 서명, 잔액, 증명을 첫 블록부터 재검사

python3 omc_node.py init my-net --network my-net --validator 주소1 --validator 주소2 --validator 주소3 --validator 주소4
python3 omc_node.py run my-net --key v1.pem --port 9641 --peer http://127.0.0.1:9642 --peer http://127.0.0.1:9643 --peer http://127.0.0.1:9644
python3 omc_node.py claim my-net http://127.0.0.1:9641 001 proof.txt my-key.pem
```

검사자마다 `my-net` 폴더를 따로 복사해 씁니다. `--key` 없이 실행하면 투표하지 않고 장부를 받아 검사하고 전달만 합니다.

## 아직 부족한 것

- **지금은 운영자 한 명이 검사자 키 4개를 모두 갖고 있습니다.** 서로 다른 사람이 맡기 전에는 탈중앙이라고 부를 수 없습니다.
- 네 시험망은 한 컴퓨터에서 돌려 만들었고 지금은 꺼져 있습니다. 공개 접속 주소는 없습니다.
- 검사자를 바꾸는 기능, 이웃 노드를 자동으로 찾는 기능, 수수료와 대량 제출 방지가 없습니다. 그래서 인터넷에 그대로 열면 안 됩니다.
- 문제를 추가할 때는 모든 검사자가 같은 판을 써야 합니다.
- 외부 보안 감사를 받지 않았습니다.
