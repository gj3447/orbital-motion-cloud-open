# OMC Connect · 내 컴퓨터로 공개 문서 검증하기

[실행 파일 내려받기](https://github.com/gj3447/orbital-motion-cloud-open/releases/tag/connect-v0.2.0)

컴퓨터 한 대에서 프로그램 하나로 시작한다. 설치 후 화면에서 시간을 선택하면 입체운행구름이 공개한 문서를 이 컴퓨터의 CPU로 검산할 수 있다. 관리자 권한, SSH, 별도 회원 가입, AI 모델, Lean은 필요 없다. 인터넷과 최신 기본 브라우저가 필요하다.

| 운영체제 | 일반 PC 또는 Intel Mac | ARM PC 또는 Apple Silicon Mac |
|---|---|---|
| Windows | [x64 실행 파일](https://github.com/gj3447/orbital-motion-cloud-open/releases/download/connect-v0.2.0/OMC-Connect-windows-amd64.exe) | [ARM64 실행 파일](https://github.com/gj3447/orbital-motion-cloud-open/releases/download/connect-v0.2.0/OMC-Connect-windows-arm64.exe) |
| macOS | [Intel 앱 압축 파일](https://github.com/gj3447/orbital-motion-cloud-open/releases/download/connect-v0.2.0/OMC-Connect-macOS-amd64.zip) | [Apple Silicon 앱 압축 파일](https://github.com/gj3447/orbital-motion-cloud-open/releases/download/connect-v0.2.0/OMC-Connect-macOS-arm64.zip) |
| Linux | [x64 실행 파일](https://github.com/gj3447/orbital-motion-cloud-open/releases/download/connect-v0.2.0/OMC-Connect-linux-amd64) | [ARM64 실행 파일](https://github.com/gj3447/orbital-motion-cloud-open/releases/download/connect-v0.2.0/OMC-Connect-linux-arm64) |

## 0.1.0에서 한 번 갱신하기

기존 앱을 종료한다. 0.1.0에서 브라우저를 닫았다면 앱이 종료되기까지 약 2분이 걸린다. 위에서 새 파일을 받아 열고 **자동 업데이트**를 켠 상태로 **참여 없이 설치·갱신**을 누른다. 기존 공식 0.1.0 설치본만 교체하고, 방문자 세션은 유지한다. 이 작업은 CPU 기여를 시작하지 않는다. 이후에는 내려받았던 파일 대신 앱 목록의 OMC Connect를 연다.

## 자동 업데이트

- 기본값은 켜짐이다. 설치할 때와 설치된 앱을 열 때 GitHub에서 배포 정보를 확인한다. 끄면 이후의 자동 확인을 중단한다. **지금 확인**으로 직접 확인할 수도 있다. 이미 검증을 마친 버전은 다음 실행 때 적용된다.
- 앱 전용 공개키로 서명을 검증하고, 참여 정책과 작업 종류가 현재 범위와 같은지 확인한다. 더 높은 버전에서만 해당 운영체제와 CPU에 맞는 파일을 받는다. 배포 비율에 해당하는지는 기기에서 결정한다. 업데이트 요청에 HOH 세션과 기기 고유 번호를 첨부하지 않는다. GitHub는 다운로드 요청과 플랫폼별 파일명을 받는다.
- 파일 크기와 SHA-256, 실행 파일 지문, 시작 전 자체 검사를 확인한 뒤 별도 위치에 저장한다. 작업 중에는 새 버전으로 전환하지 않는다. **준비 완료**가 보이면 작업을 마친 후 **앱 종료**를 누르고 앱 목록에서 다시 열어 왼쪽 버전을 확인한다. 실행하지 않는 동안 자동 시작하거나 업데이트를 확인하지 않는다.
- 설치 시의 실행 파일이 새 버전을 검증해 여는 역할을 한다. 새 사본이 손상되거나 자체 검사가 실패하거나 실행 직후 오류가 나면 이전 검증본이나 처음 설치한 버전을 연다. 모든 실행 중 오류를 감지하는 기능은 없다. 네트워크 장애는 참여 시작을 막지 않는다. 새 권한이나 배포 키가 필요하면 수동 설치가 필요하다.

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

탈퇴 후 화면을 닫고 앱이 종료되면 아래 항목만 삭제한다. 화면 연결이 끊긴 프로그램은 유휴 상태에서 2분 뒤 종료한다. 저장된 업데이트와 설정도 지우려면 앱 전용 상태 폴더까지 삭제한다. 0.1.0 공식 배포와 일치하지 않는 기존 파일은 교체하지 않는다. 사용자 빌드 등으로 설치가 막히면 경로와 소유자를 먼저 확인한다.

| 운영체제 | 실행 파일과 바로가기 | 앱 전용 상태 폴더 |
|---|---|---|
| Windows | `%APPDATA%\Microsoft\Windows\Start Menu\Programs\OMC Connect.exe` | `%APPDATA%\OMC Connect` |
| macOS | `~/Applications/OMC Connect.app` | `~/Library/Application Support/OMC Connect` |
| Linux | `~/.local/bin/omc-connect`, `~/.local/share/applications/omc-connect.desktop` | `$XDG_CONFIG_HOME/OMC Connect`, 기본 `~/.config/OMC Connect` |

상태 폴더와 그 안의 `guest.json`, `window`는 공유하지 않는다. 내려받은 원본은 별도로 삭제할 수 있다.

## 소스에서 만들기

Go 1.24 이상에서 이 폴더로 이동한다. 표준 라이브러리만 쓰며 앱 화면을 실행 파일에 내장한다. Go는 소스 빌드에만 필요하다.

```sh
go test ./...
go build -trimpath -o omc-connect .
go run package.go ../.omc-connect-release
```

마지막 명령은 존재하지 않는 출력 폴더에 여섯 배포 파일과 체크섬을 만든다. 배포판은 Go 1.27.5로 빌드했다. 0.2.0의 설치 및 갱신은 Linux x64에서 실행했다. 다른 운영체제는 교차 빌드 및 파일 형식 검사 범위다. 서명된 배포 정보는 `channel.json`에 별도 게시한다. 단순 빌드나 커밋, 릴리스 업로드만으로 이미 설치된 앱에 배포되지 않는다.
