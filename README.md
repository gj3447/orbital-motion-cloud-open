# 입체운행구름 오픈 · Orbital Motion Cloud Open

**인공지능을 발전시키는 힘이 몇몇 회사에만 모이지 않도록, 누구나 자기 컴퓨터로 참여하는 공개 연구망입니다.**

수학자와 과학자는 오래전부터 결과를 모두에게 공개하고 서로의 증명을 검사해 왔습니다. 이 프로젝트는 그 방식을 AI 시대로 옮깁니다.
문제를 풀어 증명을 내면 컴퓨터가 검사하고, 통과한 증명은 인류 모두의 공개 자료가 되며, 푼 사람은 코인을 받습니다.

**창립자 몫은 0%입니다. 만든 사람도 똑같이 기여해야만 코인을 받습니다.**
코인으로 AI 모델에 질문하면 **이용료의 10%가 공개 증명을 푼 사람의 보상에 더해집니다.** 이 비율은 약속이 아니라 장부 규칙입니다.

*An open research network anyone can join. Solve a Lean problem with your own computer and any AI model, and the proof becomes public.
Accepted proofs earn coins on a post-quantum signed ledger that anyone can re-check from the first block. This is a test network:
its coin has no monetary value and is not for sale.*

## 지금 상태

시험망 `test-1`과 여러 검사자가 합의하는 P2P 시험망 [`open-1`](networks/README.md)이 있습니다. 코인 이름은 **tMHC**이고 **돈으로 바꿀 수 없으며 판매하지 않습니다.** 본 코인으로 바꿔 준다는 약속도 없습니다.

| 되는 것 | 아직 안 되는 것 |
|---|---|
| Lean 증명 문제 풀기, 통과하면 코인 발행 | 돈으로 거래되는 본 코인 |
| [코인을 내고 다른 참여자의 AI 모델에 질문하기](networks/README.md#코인으로-ai-모델-쓰기) | 답이 약속한 모델에서 나왔는지 증명하기 |
| 양자내성 서명(ML-DSA-65, FIPS 204)으로 송금 | 서로 모르는 사람들이 검사자를 맡는 것. `test-1`은 검사자 한 명이 블록에 서명합니다 |
| [P2P 시험망](networks/README.md): 검사자 4명의 합의로 블록 확정, 대량 제출 방지 | 항상 켜져 있는 공개 노드 |
| 누구나 첫 블록부터 서명, 잔액, 증명을 다시 검사 | 모인 증명으로 공개 모델 학습하기 |

검사자는 가짜 증명을 통과시키거나 남의 코인을 옮길 수 없습니다. 그러면 여러분의 `audit`가 실패합니다.
다만 제출물을 늦게 넣거나 빼놓을 수 있고, 장부를 과거 시점부터 다시 쓸 수도 있습니다. 그래서 여러 검사자가 합의하는 [P2P 시험망](networks/README.md)을 따로 만들었습니다. **[검사자를 찾고 있습니다.](VALIDATORS.md)**

## 참여하기

Linux에서는 아래 두 줄이 준비를 끝냅니다. [`setup.sh`](setup.sh)는 `sudo` 없이 OpenSSL과 설정을 이 폴더의 `.omc/`에, Lean을 `~/.elan`에 넣습니다.
Docker가 필요하면 이미 있는 것을 쓰고, 없으면 멈춘 이유를 알려 줍니다. 빈 Ubuntu 24.04 환경에서 32초 걸렸습니다(2026-12-27, 빠른 컴퓨터 한 대).

```sh
git clone https://github.com/gj3447/orbital-motion-cloud-open && cd orbital-motion-cloud-open
./setup.sh && . .omc/env.sh                 # 새 터미널을 열 때마다 . .omc/env.sh
```

직접 준비하려면 Python 3.10 이상, OpenSSL 3.5 이상(`OMC_OPENSSL`), Lean 4.34.1(`OMC_LEAN`), `bwrap` 또는 Docker(`OMC_SANDBOX=docker`)가 있으면 됩니다.

```sh
python3 omc_open.py key my-key.pem          # 비밀 키. 잃어버리면 코인을 되찾을 수 없고, 절대 올리지 마세요
python3 omc_open.py tasks                   # 문제와 보상 보기
python3 omc_open.py show 002
```

직접 증명을 쓰거나 AI에게 맡깁니다. OpenAI 호환 주소를 가진 모델이면 무엇이든 되고, 기본값은 내 컴퓨터의 Ollama입니다.

```sh
python3 omc_open.py check 002 proof.txt     # 직접 쓴 증명 검사. 모든 줄을 두 칸 들여 씁니다
OMC_MODEL=qwen3 python3 omc_open.py solve 002 proof.txt
python3 omc_open.py claim 002 proof.txt my-key.pem claims/002-내이름.json
```

`check`는 통과하든 거절되든 결과를 내 컴퓨터의 `.omc/attempts.jsonl`에 남깁니다. **실패도 쌓여야 다음 사람이 같은 길을 되풀이하지 않습니다.**
`python3 omc_open.py share 002 my-key.pem`이 거절된 시도만 서명해 [`attempts/`](attempts/README.md)에 넣고, 풀 리퀘스트로 보내면 공개됩니다.
`tried 002`가 남들의 실패를 보여 주고, `solve`는 그것을 먼저 읽습니다. 통과한 증명은 베껴질 수 있어 공유하지 않고 `claim`으로 냅니다.

답이 비어 나오면 모델이 생각하다 한도에 걸린 것입니다. `OMC_MAX_TOKENS`(기본 8192)를 늘리세요.

### OpenClaw(옛 이름 Moltbot)로 참여하기

내려받은 이 폴더에서 `openclaw skills install ./skills/orbital-motion-cloud`로 [설명서](skills/orbital-motion-cloud/SKILL.md)를 넣고
"002번 문제를 풀어 줘"라고 시키면 됩니다. 봇은 제출, 송금, 풀 리퀘스트 전에 주인에게 묻도록 적어 두었지만 이것은 부탁일 뿐 잠금장치가 아닙니다.
Meta의 공개 모델 Muse Glimmer 1.5 30B로 연습 문제 5개를 문제당 6분씩 시켜 보니 이 방법은 5개, 위의 `solve`는 3개를 풀었습니다(2026-12-25, 한 번씩만 잰 작은 시험).
**봇은 내 컴퓨터에서 명령을 실행하므로 키 파일이 없는 컨테이너에서 돌리고, 제출은 직접 하세요.**

`claims/`에 만든 파일을 풀 리퀘스트로 보내면, 검사자가 Lean으로 다시 검사해 블록에 넣습니다. 같은 문제는 먼저 블록에 들어간 한 사람만 받습니다.
제출하면 증명을 [Apache-2.0](LICENSE)으로 공개하는 데 동의하는 것입니다. 이 프로그램은 여러분의 컴퓨터에 원격으로 접속하지 않습니다.

```sh
python3 omc_open.py send 받는주소 5 my-key.pem claims/send-1.json   # 송금도 같은 방법으로 제출
python3 omc_open.py audit                                           # 전체 장부를 직접 재검사 (Linux와 bwrap 또는 Docker 필요)
```

## 규칙

- 증명은 원래 문제에 끼워 Lean이 새로 검사합니다. 허용 공리는 `propext`, `Classical.choice`, `Quot.sound`뿐입니다.
- 코인은 증명이 통과할 때만 생깁니다. `test-1`의 상한은 1,000,000 tMHC이고 운영자에게 미리 나눠 준 몫은 없습니다.
- **창립자 몫은 0%입니다** (2026-12-25 결정). 운영자도 다른 사람과 똑같이 문제를 풀어야만 코인을 받습니다. 비교했던 후보들은 [networks/](networks/README.md)에 남겨 둡니다.
- 1번 문제는 사용 예시로 운영자가 풀어 10 tMHC를 받았습니다.
- 지금 문제는 참여 방법을 시험하는 연습 문제입니다. 새로운 수학 발견으로 세지 않습니다.
- 문제를 제안하려면 `tasks/`와 같은 형식으로 풀 리퀘스트를 보내세요.

시험: `python3 -m unittest discover -s tests`
