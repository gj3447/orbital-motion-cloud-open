# 입체운행구름 오픈 · Orbital Motion Cloud Open

**당신의 컴퓨터로 증명 하나를 보태고, AI에 질문할 때 다음 사람의 연구를 지원하세요.**

내일 어느 AI 회사가 연구용 모델을 닫는다면 오늘 우리가 풀어낸 문제로 내일도 연구를 이어갈 수 있을까요?
입체운행구름은 사람들이 각자 컴퓨터를 보태고, 더 좋은 AI를 만드는 방법을 함께 개발하고, 그 성과를 누구나 가져가 이어 쓸 수 있게 만드는 P2P 공유 클라우드입니다.

우리는 이 공동 자산을 **오픈소스 AGI 가속기**라고 부릅니다. 첫 재료는 수학 문제, 검증된 풀이, 실패에서 배운 기록과 검증 코드입니다.
OpenAI나 Anthropic을 포함해 어느 한 회사가 모델 접근과 연구 방향을 좌우하더라도, 참여자가 다른 모델로 바꾸고 공개 자료에서 다시 출발할 수 있어야 합니다.

### 질문 한 번이 어떻게 공개 연구를 돕나요?

`open-1` 시험망에서 0.1 tMHC를 내고 질문하면 **0.09는 모델 제공자에게, 0.01은 공개 증명 보상금으로** 갑니다.
이후 증명이 채택되면 적립금에서 보너스가 지급됩니다. 내 질문을 공개할 필요는 없습니다.
서로의 증명을 검토하고 다음 사람이 그 위에서 시작하도록 돕는 과학자의 전통에, AI를 쓰는 사람도 참여할 수 있습니다.

| 참여 방법 | 내가 하는 일 | 다음 사람에게 남는 것 |
|---|---|---|
| [계산을 보태기](#참여하기) | 내 장비에서 문제를 풀고 검증받아 시험 코인을 받습니다 | 다시 검사할 수 있는 증명과 풀이 예시 |
| [모델을 제공하기](networks/README.md#코인으로-ai-모델-쓰기) | 직접 제공할 권리가 있는 모델의 요금, 호출 수와 제공 시간을 정합니다 | 한 공급자에 의존하지 않고 선택할 수 있는 모델 |
| [모델을 이용하기](networks/README.md#코인으로-ai-모델-쓰기) | 서명한 가격을 비교하고, 원한 모델·제공자와 한도를 지정합니다 | 결제 때마다 공개 증명 보상이 적립됩니다 |
| [공개 지식을 이어 쓰기](#commons) | 장부를 검산하고 풀이를 내려받거나 다음 문제의 예시로 씁니다 | 누구나 재사용할 수 있는 연구 자료와 도구 |

**창립자 몫 0%.** 코인이 많아도 합의 투표권은 늘지 않습니다. 공개 자료를 검산하거나 가져가는 데는 코인도 계정도 필요 없습니다.
장차 전 세계의 연산을 모아 가장 앞선 모델에 누구나 접근하고 함께 발전시키는 것이 목표입니다. 현재는 참여자가 제공한 모델만 이용할 수 있습니다.

*Contribute compute, keep the knowledge open. In the open-1 test network, 10% of model fees goes toward public proof rewards, rounded up to the smallest unit.
The test coin has no monetary value. Anyone can independently verify and reuse accepted proofs. Model availability and capability are not guaranteed.*

## 네 개의 로컬 노드에서 직접 체험하기

[설치](#참여하기) 뒤 Python 3.11 이상에서 아래 명령을 실행하면 새 지갑으로 첫 보상을 받고, 철회하고, 발행이 끝난 뒤 이용료만으로 다음 보상을 내는 과정을 확인할 수 있습니다. 새 폴더를 지정합니다.

```sh
python3 tests/test_community.py --demo .omc/demo
python3 omc_node.py audit .omc/demo
```

**[공동 연구 시험망 안내](COMMUNITY.md)** · 브라우저에서 `.omc/demo/index.html`을 열면 두 안건의 심사와 보상을 볼 수 있습니다. 일회용 키를 쓰며 기존 장부와 잔액은 건드리지 않습니다. 모델 답변은 고정된 예시입니다. 운영자 독립과 실제 수요는 외부 참여로 따로 확인해야 합니다.

## 지금 상태

기존 망은 `test-1`과 [`open-1`](networks/README.md)입니다. 새로 만드는 망에서는 `init --community`로 [공동 심사·동의·적립금 지급 규칙](COMMUNITY.md)을 선택할 수 있습니다. 코인 이름은 **tMHC**이고 **돈으로 바꿀 수 없으며 판매하지 않습니다.** 본 코인으로 바꿔 준다는 약속도 없습니다.

| 되는 것 | 아직 안 되는 것 |
|---|---|
| Lean 증명 문제 풀기, 통과하면 코인 발행 | 돈으로 거래되는 본 코인 |
| [코인을 내고 다른 참여자의 AI 모델에 질문하기](networks/README.md#코인으로-ai-모델-쓰기) | 답이 약속한 모델에서 나왔는지 증명하기 |
| 양자내성 서명(ML-DSA-65, FIPS 204)으로 송금 | 서로 모르는 사람들이 검사자를 맡는 것. `test-1`은 검사자 한 명이 블록에 서명합니다 |
| [P2P 시험망](networks/README.md): 검사자 4명의 합의로 블록 확정, 대량 제출 방지 | 항상 켜져 있는 공개 노드 |
| 첫 블록부터 기존 장부를 복제·검산하고 공개 증명으로 작은 자동완성 모델을 학습 | 공개 LLM의 증명 성공률 향상 |

장부 규칙을 어긴 보상이나 송금은 각 참여자가 `audit`로 다시 검사해 거부할 수 있습니다.
다만 제출물을 늦게 넣거나 빼놓을 수 있고, 장부를 과거 시점부터 다시 쓸 수도 있습니다. 그래서 여러 검사자가 합의하는 [P2P 시험망](networks/README.md)을 따로 만들었습니다. 현재 `open-1`의 검사자 키 4개는 한 운영자가 갖고 있습니다. 독립 운영으로 가려면 **[외부 검사자 세 분](VALIDATORS.md)**이 필요합니다.

[ML-DSA는 NIST FIPS 204에 표준화된 전자서명](https://csrc.nist.gov/pubs/fips/204/final)입니다. 양자내성 서명만으로 통신이 암호화되거나 전체 시스템의 안전성이 입증되지는 않습니다. tMHC 결제는 시험망 이용료이며 금전 기부나 투자 상품으로 취급하지 않습니다.

**운영자가 자리를 비우면 어떻게 될까요?** [검사자 이관 점검](VALIDATORS.md#handoff)에서 같은 장부와 문제를 보관했는지, 한 운영자나 장비가 빠져도 다음 블록에 필요한 표가 남는지 먼저 확인할 수 있습니다. 현재 망의 실제 운영 주체는 여전히 한 명입니다.

## 참여하기

Linux에서는 아래 두 줄이 준비를 끝냅니다. 장부 규칙을 빌드할 Rust가 없으면 이 폴더의 `.omc/`에 받습니다. Rattle 컴파일러가 있다면 `build/rattle`과 `library`가 있는 폴더를 `RATTLE_HOME`으로 지정하세요. C 컴파일러가 필요합니다(Ubuntu: `sudo apt install build-essential perl`). [`setup.sh`](setup.sh)는 `sudo` 없이 OpenSSL과 설정을 이 폴더의 `.omc/`에, Lean을 `~/.elan`에 넣습니다.
Docker가 필요하면 이미 있는 것을 쓰고, 없으면 멈춘 이유를 알려 줍니다. 빈 Ubuntu 24.04 환경에서 54초 걸렸고 `.omc/`가 약 520MB를 썼습니다(2026-12-28, 빠른 컴퓨터 한 대).

```sh
git clone https://github.com/gj3447/orbital-motion-cloud-open && cd orbital-motion-cloud-open
./setup.sh && . .omc/env.sh                 # 새 터미널을 열 때마다 . .omc/env.sh
```

직접 준비하려면 Python 3.10 이상, OpenSSL 3.5 이상(`OMC_OPENSSL`), Lean 4.34.1(`OMC_LEAN`), `bwrap` 또는 Docker(`OMC_SANDBOX=docker`)를 갖추고 `rustc`로 `bash native/build.sh portable`을 한 번 실행합니다.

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

<a id="commons"></a>
## 모델 없이도 검산하고, 다음 풀이로 가져가기

설치 후 로컬 공개 장부의 합의 서명과 잔액, 문제 판본, Lean 증명을 처음부터 다시 검사합니다. 개인 키와 모델이 필요 없습니다.

```sh
python3 omc_commons.py report networks/open-1
python3 omc_commons.py report networks/open-1 --export .omc/proofs.jsonl --html .omc/commons.html
```

브라우저로 `.omc/commons.html`을 열면 요금 분배와 공개 증명을 오프라인에서 볼 수 있습니다. HTML과 JSONL은 새 파일에만 씁니다.
저장소에 담긴 6번 블록까지는 증명 1건과 결제 3건이 있습니다. JSON 보고서의 `unit=1000`이므로 아래 수치를 1,000으로 나누면 tMHC입니다.

| 총 이용료 | 제공자 수입 | 연구 적립 총액 | 증명자에게 지급 | 지급 대기 |
|---:|---:|---:|---:|---:|
| `fees` 300 | `providers` 270 | `research_added` 30 | `research_paid` 0 | `research_pending` 30 |

기본 발행 보상 `proof_base`는 별도입니다. 적립은 새 발행이 아니며 개별 질문과 특정 증명 사이의 인과를 주장하지 않습니다.
`--export`는 새 파일에만 씁니다. 한 줄에 문제·문맥·정답·Lean 판본·블록 지문·공개 주소·보상액이 들어갑니다.
질문, 답변, 개인 영수증과 검증되지 않은 실패 기록은 넣지 않습니다. [실패 공유](attempts/README.md)는 본인이 따로 선택합니다.

```sh
# 001번을 검사한 뒤 예시로 읽고, 설정한 모델에 002번 풀이를 한 번 요청합니다.
OMC_MODEL=qwen3 python3 omc_commons.py solve networks/open-1 002 .omc/proof-002.txt --example 001 --attempts 1
```

이 명령은 기기에 설정한 모델을 사용합니다. 외부 모델 주소라면 공개 문제와 예시가 그곳에 전달되고 해당 서비스 요금이 발생할 수 있습니다.
생성한 증명도 다시 검사합니다. 통과하면 로컬 파일에만 쓰며, 실제 망에 내기 전에는 [최신 블록과 제출 절차](networks/README.md)를 확인하세요.
과거 예시가 새 문제에 도움이 되는 정도는 아직 모릅니다. 이 명령으로 모델의 가중치를 바꾸지는 않습니다.

## Rattle 실행 파일

장부가 읽는 규칙은 [native/src](native/src)에 있습니다. 실행 파일은 각자 만들고 장부에 싣지 않습니다. 검사자 키가 든 폴더를 바꾸기 전에 별도 폴더에서 기존 블록을 재생해 끝 지문과 잔액을 대조하세요.

```sh
bash native/build.sh rattle
python3 -B -m unittest discover -s tests -p 'test_rattle_rules.py'
python3 -B omc_node.py audit networks/open-1
```

- `learn.rt`는 토큰 번호로 빈도와 추천 순위, 뒤쪽 문제의 점수를 계산합니다. 파일 읽기와 유니코드 토큰 구분은 Python이 맡습니다.
- `money.rt`는 이용료 올림, 기여 보상, 송금 잔액, 적립금 예약과 심사 결과를 계산합니다. 금액·발행 한도·순번은 부호 없는 64비트 정수 범위입니다. 범위를 벗어나면 거절합니다. 종전의 큰 정수 장부는 전환 전 확인이 필요합니다.
- `ballot.rt`는 제안자 순번, 검사자별 한 표, 정족수, 블록 연결, 합의 단계와 시간 만료를 판정합니다. Python은 메시지를 받고 서명과 증명을 확인한 뒤 상태와 투표를 기록합니다. 서명은 OpenSSL, 증명은 Lean이 확인합니다.
- 주 실행 파일은 Rattle 컴파일러로 만드는 `--unproved` 빌드입니다. 형식 증명이 없습니다. ARM 등에서는 `bash native/build.sh portable`로 같은 Rust 방언 소스를 Rust 컴파일러로 빌드할 수 있습니다. 빌드 방식은 `.omc/bin/compiler`에 기록합니다. 실행 도중에 컴파일러나 규칙을 자동으로 바꾸지 않습니다. 소스 변경 후 새 실행 파일을 빌드하고 프로세스를 새로 시작해야 합니다.

## 규칙

- 기여량은 시험망에서 먼저 채택된 문제별 보상과 모델 제공에 대해 확정된 결제로 셉니다. 연습 문제의 10·20·30 tMHC는 기존 망의 기본 보상이며 공동 연구판에서는 제안할 수 있는 최대 가격입니다. GPU 가동 시간이나 신고한 전력량에 비례해 지급하지 않습니다. 중복 시도와 실패에는 발행 보상이 없습니다.
- 증명은 원래 문제에 끼워 Lean이 새로 검사합니다. 허용 공리는 `propext`, `Classical.choice`, `Quot.sound`뿐입니다.
- 코인은 증명이 통과할 때만 생깁니다. `test-1`의 상한은 1,000,000 tMHC이고 운영자에게 미리 나눠 준 몫은 없습니다.
- **창립자 몫은 0%입니다** (2026-12-25 결정). 운영자도 다른 사람과 똑같이 문제를 풀어야만 코인을 받습니다. 비교했던 후보들은 [networks/](networks/README.md)에 남겨 둡니다.
- 1번 문제는 사용 예시로 운영자가 풀어 10 tMHC를 받았습니다.
- 지금 문제는 참여 방법을 시험하는 연습 문제입니다. 새로운 수학 발견으로 세지 않습니다.
- 새 원문은 `tasks/`와 같은 형식으로 제안합니다. 공동 연구판은 설치된 문제 중 무엇에 얼마를 지급할지 `nominate`와 `review`로 결정합니다.

시험: `python3 -m unittest discover -s tests`

## 공동 연구판의 수용 기준

기존 시험망의 결과는 그대로 재현돼야 합니다. 운영자가 요청을 받지 않아도 새 참여자가 장부를 검산하고 문제와 보상에 관해 제안할 수 있어야 합니다. 원래 망, 장부 복사만 추가, 운영자가 수동으로 보상을 지급하는 방식, 합의로 예산을 확보하는 방식을 같은 발행 한도에서 대조합니다. 정족수가 없는데 승인되거나, 철회 뒤 새 기여가 접수되거나, 적립한 금액보다 많이 지급되거나, 같은 증명을 두 번 지급하면 해당 방식을 쓰지 않습니다.

**풀이 자동완성 기능의 판정 기준.** 기존 시험망에서 이미 확정된 연습 문제 001~010의 풀이를 블록 순서로 정렬합니다. 앞 2/3(내림)만으로 모델을 훈련하고 나머지는 학습 중 읽지 않습니다. 각 평가 풀이의 앞부분만 보면서 다음 기호를 하나씩 맞힙니다. 같은 학습 자료에서 가장 잦은 기호, 직전 한 기호에 따른 예측과 직전 두 기호를 활용한 예측을 비교합니다. 뒤쪽 풀이에서 두 기준보다 정확하게 맞힌 횟수가 모두 많아야 두 기호 모델을 추천합니다. 아니면 이 방식의 우위 주장을 버리고 문맥 길이와 평가 문제를 바꿔 재시도하지 않습니다. 이 비교는 자동완성 정확도만 다루며 수학 문제 해결률과 범용 지능 향상은 평가하지 않습니다.

[학습 및 평가 명령](COMMUNITY.md#공개-풀이로-자동완성-모델-만들기) · 검증된 풀이가 세 건 이상 담긴 장부가 필요합니다. 평가 결과는 학습한 모델 안에 문제별로 남습니다.
