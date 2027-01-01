// SPDX-License-Identifier: Apache-2.0
package main

import (
	"os"
	"path/filepath"
	"runtime"
	"time"
)

const (
	installAction uint64 = iota + 1
	settingsAction
	checkAction
	retryAction
)

func (a *app) mode() uint64 {
	return decide("mode", flagValue(a.state.Starting), flagValue(a.state.RecordIssue), flagValue(a.state.SessionIssue))
}

func (a *app) restricted() bool { return a.mode() != 1 }

func (a *app) allowed(action uint64) bool {
	return decide("allow", action, a.mode(), flagValue(a.state.Installed), flagValue(a.state.Checking),
		flagValue(a.updater != nil), flagValue(a.done != nil), flagValue(a.quit)) == 1
}

func (a *app) localMessage() {
	switch a.mode() {
	case 2:
		a.state.Recovery = "설치 기록을 저장할 수 없습니다. 상태 폴더의 쓰기 권한과 여유 공간을 확인한 뒤 다시 검사하세요."
	case 3:
		a.state.Recovery = "방문자 세션을 읽을 수 없습니다. guest.json을 복원하거나 손상된 파일을 따로 보관하세요."
	case 4:
		a.state.Recovery = "새 실행기를 확인하고 있습니다. 최대 10초 뒤 참여할 수 있습니다."
	}
}

// No login, removal or network access is performed during local recovery.
// Only a confirmed UI choice moves one unreadable regular file within this
// account's private directory. Explicit consent is still required to rejoin.
func (a *app) retryLocal(isolate bool) bool {
	a.mu.Lock()
	defer a.mu.Unlock()
	if !a.allowed(retryAction) {
		return false
	}
	u := a.updater
	a.state.RecordIssue = u.reconcile() != nil
	r, err := newRemote(u.dir)
	if decide("isolate", flagValue(isolate), flagValue(a.state.SessionIssue), flagValue(err != nil), flagValue(a.state.RecordIssue)) == 1 {
		file := r.file
		info, e := os.Lstat(file)
		if e == nil && info.Mode().IsRegular() && info.Size() <= 4096 {
			dest, e := os.MkdirTemp(u.dir, "guest-recovery-")
			if e == nil {
				if os.Rename(file, filepath.Join(dest, "guest.json")) == nil {
					r, err = newRemote(u.dir)
				} else {
					_ = os.Remove(dest)
				}
			}
		}
	}
	a.server = r
	a.state.SessionIssue = err != nil
	a.state.Session = ""
	if r.id.valid() {
		a.state.Session = r.id.Session[:10]
	}
	a.state.Recovery = "로컬 기록을 다시 확인했습니다. 참여하려면 새로 동의하세요."
	a.localMessage()
	if !a.restricted() {
		a.autoCheckLocked()
	}
	return !a.state.RecordIssue && !a.state.SessionIssue
}

// Wait out the same probation used by the parent. No successor may be
// staged by a trial UI. A user-requested clean exit also closes probation.
func (a *app) settleLaunch(now time.Time) {
	a.mu.Lock()
	defer a.mu.Unlock()
	if !a.state.Starting || a.state.Checking {
		return
	}
	if decide("startup", flagValue(!a.state.RecordIssue), flagValue(!a.state.SessionIssue), flagValue(a.clientReady), uint64(now.Sub(a.started).Milliseconds()), flagValue(a.quit)) != 1 {
		return
	}
	u := a.updater
	if err := u.confirmRunning(); err != nil {
		a.state.RecordIssue = true
		a.localMessage()
		return
	}
	a.state.Starting = false
	a.state.Recovery = ""
	if runtime.GOOS != "windows" && needsLauncherRepair(u) {
		if err := repairLauncher(u); err != nil {
			a.state.Recovery = "실행기 교체가 보류됐습니다. 종료 후 새 설치 파일을 열어 주세요."
		}
	}
	if !a.quit {
		a.autoCheckLocked()
	}
}
