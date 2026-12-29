# OMC Connect · 내 컴퓨터로 공개 문서 검증하기

[실행 파일 내려받기](https://github.com/gj3447/orbital-motion-cloud-open/releases/tag/connect-v0.2.1)

컴퓨터 한 대에서 프로그램 하나로 시작한다. 설치 후 화면에서 시간을 선택하면 입체운행구름이 공개한 문서를 이 컴퓨터의 CPU로 검산할 수 있다. 관리자 권한, SSH, 별도 회원 가입, AI 모델, Lean은 필요 없다. 인터넷과 최신 기본 브라우저가 필요하다.

| 운영체제 | 일반 PC 또는 Intel Mac | ARM PC 또는 Apple Silicon Mac |
|---|---|---|
| Windows | [x64 실행 파일](https://github.com/gj3447/orbital-motion-cloud-open/releases/download/connect-v0.2.1/OMC-Connect-windows-amd64.exe) | [ARM64 실행 파일](https://github.com/gj3447/orbital-motion-cloud-open/releases/download/connect-v0.2.1/OMC-Connect-windows-arm64.exe) |
| macOS | [Intel 앱 압축 파일](https://github.com/gj3447/orbital-motion-cloud-open/releases/download/connect-v0.2.1/OMC-Connect-macOS-amd64.zip) | [Apple Silicon 앱 압축 파일](https://github.com/gj3447/orbital-motion-cloud-open/releases/download/connect-v0.2.1/OMC-Connect-macOS-arm64.zip) |
| Linux | [x64 실행 파일](https://github.com/gj3447/orbital-motion-cloud-open/releases/download/connect-v0.2.1/OMC-Connect-linux-amd64) | [ARM64 실행 파일](https://github.com/gj3447/orbital-motion-cloud-open/releases/download/connect-v0.2.1/OMC-Connect-linux-arm64) |

## 0.2.1로 갱신하기

**0.2.0에서 자동 업데이트가 켜져 있다면** 설치된 앱을 열고 준비 완료가 표시된 뒤 앱을 종료하고 다시 연다. 제어 화면에서 버전이 0.2.1인지 확인한다. 이 버전이 정상 기동하면 기존 공식 0.2.0 실행기도 교체한다. Windows에서는 앱 종료 후 이전 파일의 잠금이 풀려야 마무리된다.

**0.2.0이 이미 복구 화면에 멈췄거나, 자동 확인을 껐거나, 0.1.0이라면** 기존 앱을 종료하고 위의 0.2.1 파일을 직접 열어 **참여 없이 설치·갱신**을 누른다. 앱을 닫고도 이전 프로세스가 남았다면 종료까지 약 2분 기다린다. 방문자 세션은 그대로 두며 CPU 기여는 시작하지 않는다. 이후에는 앱 목록에서 OMC Connect를 연다.

## 자동 업데이트

- 기본값은 켜짐이다. 설치할 때와 설치된 앱을 열 때 GitHub에서 배포 정보를 확인한다. 끄면 이후의 자동 확인을 중단한다. **지금 확인**으로 직접 확인할 수도 있다. 이미 검증을 마친 버전은 다음 실행 때 적용된다.
- 앱 전용 공개키로 서명을 검증하고, 참여 정책과 작업 종류가 현재 범위와 같은지 확인한다. 더 높은 버전에서만 해당 운영체제와 CPU에 맞는 파일을 받는다. 배포 비율에 해당하는지는 기기에서 결정한다. 업데이트 요청에 HOH 세션과 기기 고유 번호를 첨부하지 않는다. GitHub는 다운로드 요청과 플랫폼별 파일명을 받는다.
- 파일 크기와 SHA-256, 실행 파일 지문, 시작 전 자체 검사를 확인한 뒤 별도 위치에 저장한다. 작업 중에는 새 버전으로 전환하지 않는다. **준비 완료**가 보이면 작업을 마친 후 **앱 종료**를 누르고 앱 목록에서 다시 열어 왼쪽 버전을 확인한다. 실행하지 않는 동안 자동 시작하거나 업데이트를 확인하지 않는다.
- 설치 시의 실행 파일이 새 버전을 검증해 여는 역할을 한다. 새 사본이 손상되거나 자체 검사가 실패하거나 실행 직후 오류가 나면 마지막으로 시작에 성공한 사본이나 설치된 기본 실행기를 연다. 복구 후에도 자동 확인 설정을 따른다. 기동에 실패한 판본은 건너뛰고 다음 수정판을 기다린다. 모든 실행 중 오류를 감지하는 기능은 없다. 네트워크 장애는 참여 시작을 막지 않는다. 새 권한이나 배포 키가 필요하면 수동 설치가 필요하다.

### 중단 뒤 복구

실행 파일은 임시 위치에서 권한과 지문을 확인하고 자체 검사를 통과한 다음 옮긴다. 실행 권한만 사라진 사본은 확인한 바이트로 다시 만들고 최종 경로에서도 검사를 통과해야 준비 완료를 표시한다. 로컬 제어 화면이 시작된 이후에만 복구 대상으로 확정한다.

설치 기록과 백업은 각각 서명된 배포 정보를 가리킨다. 하나가 손상되면 유효한 쪽을 읽어 복원한다. 두 기록 모두 확인할 수 없으면 남은 파일을 임의로 실행하지 않는다. 기본 실행기에서 새로 서명을 확인한 높은 버전을 받을 수 있다. 두 기록을 모두 잃은 경우 과거 최고 판본과 마지막 정상 실행 이력까지 복원할 수는 없다.

## 첫 참여

1. 본인에게 사용 권한이 있는 컴퓨터에서 맞는 파일을 하나만 받는다. 배포 페이지의 `SHA256SUMS`로 파일을 대조할 수 있다. Windows에서는 실행 파일을 열고 macOS에서는 압축을 풀어 앱을 연다. Linux에서는 파일 속성에서 실행을 허용한 뒤 연다. 시험판에 Windows 발급자 서명과 Apple 공증이 없어 운영체제가 실행을 차단할 수 있다. 기기의 보안 설정을 따르고 차단되면 아래 소스 빌드 방법을 참고한다.
2. 기본 브라우저에 이 컴퓨터 전용 화면이 열린다. **5분·15분·1시간** 중 하나를 고르고 동의를 체크한 뒤 **설치하고 참여하기**를 누른다. 프로그램이 계산 기능을 점검하고 사용자 계정에 설치한 다음 앱 전용 방문자 세션으로 참여한다. 창이 자동으로 열리지 않으면 터미널에서 실행 파일에 `--no-browser`를 붙여 표시된 주소를 같은 컴퓨터의 브라우저로 연다. 이 주소를 공유하지 않는다.
3. **다음 작업 대기 중**은 서버가 참여를 수락한 상태다. 작업이 없으면 검증 건수가 늘지 않는다. 문서를 받으면 앱이 UTF-8 바이트 수, 글자 수, 줄 수, SHA-256을 계산한다. 서버가 원본과 대조해 인정한 건수와 문서량을 표시한다.
4. **참여 중단**을 누르거나 화면을 숨기거나 닫으면 작업을 멈춘다. 시간이 끝나도 멈춘다. 앱을 다시 열면 저장된 세션을 사용하고 동의를 다시 받는다. 장시간 연결이 끊기면 임대가 끝난다. 재부팅 시 자동 실행하지 않는다.

## 제공 범위

- 공개 CPU 작업자 1개, 입력 64 KiB 이하, 계산당 최대 5초, 다음 작업 전 최소 10초 대기다. 앱 전체의 메모리·CPU 사용률을 OS 수준에서 제한하는 기능은 없다.
- 운영체제와 논리 CPU 정보는 이 컴퓨터에서만 표시한다. 로컬 화면은 127.0.0.1에만 열린다. 참여 서버는 `https://metahumotonic.com`이다. 앱은 HOH에 별도 방문자 세션을 만들고 기존 공개 기여 절차로 동의, 작업 번호, 계산 결과, 소요 시간, 중단 여부를 보낸다. 방문자 세션을 개인 브라우저 프로필에서 가져오지 않는다.
- 참여의 단위는 이 앱의 세션이다. 장비의 SSH·파일·GPU 접근 권한이나 프로그램을 원격 설치할 권한을 부여하지 않는다. 작업 배정에서 명령이나 URL을 실행하지 않는다. 문서 검증 기여에 금전·MHC 보상은 없다. 증명 제출과 시험 코인 참여는 기존 [omc-open](../README.md#참여하기)에서 진행한다.
- 서버에서 중단을 확인하지 못하면 화면에 표시한다. 마지막 임대는 45초다. 이미 확인된 결과는 남는다. **이 기기 탈퇴**를 누르면 앱 전용 방문자 세션을 해지하고 로컬 인증 파일을 지운다. 일반 브라우저의 로그인은 유지된다.

## 삭제와 다시 설치

탈퇴 후 화면을 닫고 앱이 종료되면 아래 항목만 삭제한다. 화면 연결이 끊긴 프로그램은 유휴 상태에서 2분 뒤 종료한다. 저장된 업데이트와 설정도 지우려면 앱 전용 상태 폴더까지 삭제한다. 기존 실행기 교체는 확인한 공식 0.1.0과 0.2.0에 한정한다. 사용자 빌드 등으로 설치가 막히면 경로와 소유자를 먼저 확인한다.

| 운영체제 | 실행 파일과 바로가기 | 앱 전용 상태 폴더 |
|---|---|---|
| Windows | `%APPDATA%\Microsoft\Windows\Start Menu\Programs\OMC Connect.exe` | `%APPDATA%\OMC Connect` |
| macOS | `~/Applications/OMC Connect.app` | `~/Library/Application Support/OMC Connect` |
| Linux | `~/.local/bin/omc-connect`, `~/.local/share/applications/omc-connect.desktop` | `$XDG_CONFIG_HOME/OMC Connect`, 기본 `~/.config/OMC Connect` |

상태 폴더와 그 안의 `guest.json`, `window`는 공유하지 않는다. 내려받은 원본은 별도로 삭제할 수 있다.

## 소스에서 만들기

소스 빌드에는 Go 1.25 이상, Bash, Rust 도구와 `wasm32-unknown-unknown` 대상이 필요하다. 사용자는 배포 파일만 받으면 된다. [Rattle 원문](recovery/policy.rt)이 갱신 허용, 재시도, 복구본 선택과 기동 판정을 맡는다. [빌드](recovery/build.sh)는 같은 함수 본문에 호출 규약만 붙여 rustc로 WebAssembly를 만든다. 앱은 내장된 모듈만 [wazero](https://github.com/tetratelabs/wazero)로 실행한다. 파일·네트워크·서명 검증과 프로세스 실행은 Go가 담당한다.

```sh
rustup target add wasm32-unknown-unknown
go generate .
go test ./...
go build -trimpath -o omc-connect .
go run package.go ../.omc-connect-release
```

마지막 명령은 모듈을 다시 만들고 새 출력 폴더에 여섯 파일과 체크섬을 쓴다. 공식 배포 단계에서는 Linux x64에서 `RATTLE_HOME`을 검토한 Rattle 컴파일러의 루트로 지정한다. `go generate`가 컴파일러 지문과 MIR 생성을 확인한다. 다음 명령으로 직접 컴파일한 Rattle 프로그램과 앱의 이식 빌드를 비교한다.

```sh
export RATTLE_HOME=/path/to/rattle/rattle
go generate .
bash ../native/build.sh rattle connect-check
OMC_RATTLE_CHECK="$PWD/../.omc/bin/connect-check" go test -count=1 -run TestRattleParity -v .
```

0.2.1은 Go 1.27.5로 빌드했다. 선택한 경계 입력의 실행 결과를 대조했으며 형식 증명을 수행하지 않았다. Linux x64에서 앱을 실행했다. 다른 플랫폼에서는 교차 빌드와 실행 파일 형식·CPU 대조 범위다. 공식 서명된 `channel.json`이 게시돼야 자동 배포가 시작된다.
