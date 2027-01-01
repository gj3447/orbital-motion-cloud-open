// SPDX-License-Identifier: Apache-2.0
package main

import (
	"context"
	"os"
	"os/exec"
	"runtime"
	"time"
)

func selfCheck() bool {
	// A stale embedded module must fail the probe before installation.
	if decide("mode", 0, 0, 0) != 1 || decide("allow", checkAction, 1, 1, 0, 1, 0, 0) != 1 ||
		decide("isolate", 1, 1, 1, 0) != 1 || decide("child", 1, 0) != 1 {
		return false
	}
	if decide("publication", 100, 1, 2, 1, 1, 1) != 1 ||
		decide("transition", 0, 1) != 1 || decide("rollback", 3, 0, 0, 2, 2, 1) != 0x131 ||
		decide("session", 1, 1, 0, 0, 0, 1, 5, 0) != 1 ||
		decide("watchdog", 1, 0, 0, 6000000001, 0) != 3 ||
		decide("limits", 1, 65536, 5000, 10000, 45000, 1) != 1 ||
		decide("lease", 3, 1, 0, 1, 2) != 1 || decide("assigned", 1, 1, 2, 2) != 1 ||
		decide("submit", 1, 1, 2, 0) != 1 || decide("ack", 2, 2, 0, 1, 0, 1, 1) != 1 {
		return false
	}
	return decide("ready", 1, 1, 1, 0) == 1 && decide("ready", 1, 1, 0, 0) == 0 && len(page) > 0 && rank(version) >= 0 && measure("abc\n입운구 ☁") == (audit{"aa1a493a06ae8f695115f1f25e13c17d662afecca23b5e8db252c7ec689b1da8", 17, 9, 2})
}

// Called before opening the local UI. A child opens the same UI and takes the
// normal single-instance lock. It cannot dispatch again from the slot path.
func dispatchInstalled(u *updater, noBrowser bool) (bool, bool) {
	base, err := basePath()
	if err != nil || !runningFrom(base) {
		return false, false
	}
	return u.dispatchWith(func(path string) bool {
		var args []string
		if noBrowser {
			args = []string{"--no-browser"}
		}
		c := exec.Command(path, args...)
		c.Stdout = os.Stdout
		c.Stderr = os.Stderr
		start := time.Now()
		err := c.Run()
		// Do not reopen the UI on a later user-initiated kill or shutdown.
		return decide("child", flagValue(err == nil), uint64(time.Since(start))) == 1
	}, false)
}

func makeApp(r *remote, u *updater, fellBack bool) *app {
	base, _ := basePath()
	installed := runningFrom(base) || runningSlot(u)
	a := &app{server: r, install: installApp, seen: time.Now(), updater: u,
		state: view{Phase: "ready", Platform: runtime.GOOS + " / " + runtime.GOARCH,
			Cores: runtime.NumCPU(), Version: version, Installed: installed, Automatic: true}}
	if installed {
		a.install = func() error { return nil }
	}
	if r.id.valid() {
		a.state.Session = r.id.Session[:10]
	}
	if p, err := settings(u.dir); err != nil {
		a.state.Automatic = false
		a.state.Update = "업데이트 설정을 읽지 못했습니다. 자동 업데이트를 다시 선택해 주세요."
	} else if installed || hasSettings(u.dir) {
		a.state.Automatic = p.Automatic
	}
	if fellBack {
		a.state.Recovery = "새 버전을 시작할 수 없어 이전 버전으로 복구했습니다."
	}
	return a
}

func (a *app) installOnly(automatic bool) bool {
	a.mu.Lock()
	defer a.mu.Unlock()
	if !a.allowed(installAction) || !selfCheck() {
		return false
	}
	if err := a.install(); err != nil {
		a.state.Update = "설치하지 못했습니다. 이전 앱을 종료하고 설치 경로를 확인해 주세요."
		return false
	}
	a.state.Installed = true
	return a.configureLocked(automatic)
}

// Only a local, authenticated UI action can change the preference.
func (a *app) configureLocked(automatic bool) bool {
	if a.updater == nil {
		return true
	}
	if _, err := saveSettings(a.updater.dir, automatic); err != nil {
		a.state.Update = "자동 업데이트 설정을 저장하지 못했습니다."
		return false
	}
	a.state.Automatic = automatic
	if automatic {
		a.checkLocked()
	} else if a.updateCancel != nil {
		a.updateCancel()
	}
	return true
}

// A fallback changes which version runs, never the user's preference.
func (a *app) autoCheckLocked() {
	if decide("automatic", flagValue(a.state.Automatic), flagValue(a.state.Installed), flagValue(a.state.Checking)) == 1 {
		a.checkLocked()
	}
}

func (a *app) checkLocked() bool {
	if !a.allowed(checkAction) {
		return false
	}
	p, err := settings(a.updater.dir)
	if err != nil {
		a.state.Update = "저장된 설정을 확인해 주세요."
		return false
	}
	ctx, cancel := context.WithTimeout(context.Background(), 70*time.Second)
	a.updateCancel = cancel
	a.state.Checking = true
	a.state.Update = "공식 배포판을 확인하고 있습니다."
	a.updateDone = make(chan struct{})
	go func() {
		defer cancel()
		result, err := a.updater.check(ctx, p.Bucket)
		a.mu.Lock()
		defer a.mu.Unlock()
		if err != nil {
			result = err.Error()
			if ctx.Err() == context.Canceled {
				result = "업데이트 확인을 취소했습니다."
			}
		}
		a.state.Checking = false
		a.state.Update = result
		a.updateCancel = nil
		close(a.updateDone)
	}()
	return true
}
