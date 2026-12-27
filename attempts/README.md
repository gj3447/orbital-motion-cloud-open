# 실패한 시도 모음

`python3 omc_open.py check`는 결과를 내 컴퓨터의 `.omc/attempts.jsonl`에 남깁니다. `share`로 그중 **Lean이 거절한 시도만** 서명해 이 폴더에 넣고 풀 리퀘스트로 보내면,
다음 사람과 봇이 `tried`로 읽고 같은 막다른 길을 다시 가지 않습니다. 통과한 증명은 먼저 공개하면 남이 베낄 수 있으므로 넣지 않고 `claim`으로 냅니다.

- 파일마다 ML-DSA-65 서명이 있어 누가 냈는지 확인됩니다. 서명이 틀린 파일은 읽을 때 건너뜁니다.
- 거절 문구는 낸 사람이 적은 것이고 다시 검사하지 않았습니다. 장부와 보상에는 들어가지 않습니다.
- 내면 [Apache-2.0](../LICENSE)으로 공개하는 데 동의하는 것입니다. 비밀 키(.pem)는 넣지 마세요.

*Signed attempts that Lean refused, shared so that nobody pays twice for the same dead end. Not part of the ledger and not re-checked.*
