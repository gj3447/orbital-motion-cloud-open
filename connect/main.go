// SPDX-License-Identifier: Apache-2.0
// OMC Connect is a foreground participant. Only the loopback UI can grant a lease.
package main

import (
	"context"
	"crypto/rand"
	_ "embed"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"regexp"
	"runtime"
	"sync"
	"time"
)

//go:embed index.html
var page []byte

type view struct {
	RecordIssue, SessionIssue, Starting bool
	Recovery                            string
	Version, Update                     string
	Automatic, Checking                 bool
	Platform                            string
	Cores                               int
	Phase, Message, Session             string
	Accepted, VerifiedBytes             int
	Installed                           bool
	Until                               int64
}

type app struct {
	clientReady   bool
	started       time.Time
	quit          bool
	updater       *updater
	updateCancel  context.CancelFunc
	updateDone    chan struct{}
	mu            sync.Mutex
	server        *remote
	state         view
	cancel        context.CancelFunc
	done          chan struct{}
	seen, visible time.Time
	install       func() error
}

func (a *app) snapshot() view { a.mu.Lock(); defer a.mu.Unlock(); return a.state }
func (a *app) start(minutes int, consent string, automatic ...bool) bool {
	a.mu.Lock()
	defer a.mu.Unlock()
	if decide("session", 1, a.mode(), flagValue(a.done != nil), flagValue(a.quit), flagValue(a.state.Checking),
		flagValue(consent == policy), uint64(minutes), 0) != 1 {
		return false
	}
	if len(automatic) > 0 && !a.state.Installed {
		a.state.Automatic = automatic[0]
	}
	a.visible = time.Now()
	a.state.Phase = "joining"
	a.state.Message = "이 컴퓨터에서 공개 문서 검증을 시험하고 있습니다."
	ctx, cancel := context.WithTimeout(context.Background(), time.Duration(minutes)*time.Minute)
	deadline, _ := ctx.Deadline()
	a.state.Until = deadline.UnixMilli()
	a.cancel = cancel
	a.done = make(chan struct{})
	go a.run(ctx)
	return true
}

func (a *app) stop() chan struct{} {
	a.mu.Lock()
	defer a.mu.Unlock()
	if a.cancel != nil {
		a.cancel()
		a.state.Phase = "stopping"
		a.state.Message = "새 작업을 막고 서버에서 참여 종료를 확인하고 있습니다."
	}
	return a.done
}

func (a *app) finish(phase, message string) {
	a.mu.Lock()
	defer a.mu.Unlock()
	if a.cancel != nil {
		a.cancel()
	}
	a.state.Phase = phase
	a.state.Message = message
	a.state.Until = 0
	close(a.done)
	a.done = nil
	a.cancel = nil
}

func (a *app) update(ctx context.Context, v reply, phase, message string) {
	a.mu.Lock()
	defer a.mu.Unlock()
	if ctx.Err() != nil {
		return
	}
	a.state.Session = a.server.id.Session[:10]
	a.state.Phase = phase
	a.state.Message = message
	a.state.Accepted = v.Accepted
	a.state.VerifiedBytes = v.VerifiedBytes
}

func (a *app) run(ctx context.Context) {
	r := a.server
	if !selfCheck() {
		a.finish("error", "이 컴퓨터의 검산 시험이 실패했습니다.")
		return
	}
	if err := a.install(); err != nil {
		a.finish("error", "설치 위치에 쓸 수 없거나 기존 파일이 다릅니다. 안내에서 설치 경로를 확인하세요.")
		return
	}
	a.mu.Lock()
	if !a.state.Installed {
		a.state.Installed = true
		a.configureLocked(a.state.Automatic)
	}
	a.mu.Unlock()
	if ctx.Err() != nil {
		a.finish("paused", "참여 요청을 취소했습니다.")
		return
	}
	if err := r.enroll(ctx); err != nil {
		a.finish("error", err.Error())
		return
	}
	a.mu.Lock()
	a.state.Session = r.id.Session[:10]
	a.mu.Unlock()
	v, err := r.call(ctx, "join", map[string]any{"policy": policy, "accepted": true})
	if err == nil {
		a.update(ctx, v, "online", "참여 승인을 받았습니다. 배정할 작업을 확인하고 있습니다.")
	}
	for err == nil && ctx.Err() == nil {
		v, err = r.next(ctx)
		if err != nil {
			break
		}
		if v.VerifiedAt > 0 && v.ResultAuthority == "OWNER_VERIFIED" {
			a.update(ctx, v, "verified", "입운구에서 계산 결과를 확인했습니다.")
		} else {
			a.update(ctx, v, "waiting", "연결됐습니다. 배정할 공개 문서를 기다립니다.")
		}
		select {
		case <-ctx.Done():
		case <-time.After(interval):
		}
	}
	phase, msg := "paused", "참여를 중단했습니다. 기여 기록은 유지됩니다."
	if ctx.Err() == context.DeadlineExceeded {
		msg = "선택한 시간이 끝나 참여를 중단했습니다."
	}
	if err != nil && ctx.Err() == nil {
		phase, msg = "error", err.Error()
	}
	// Never continue polling after a network failure or restart without consent.
	closeCtx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	end, stopErr := r.call(closeCtx, "stop", map[string]bool{"workerTerminated": true})
	if stopErr != nil {
		phase = "error"
		msg += " 로컬 작업은 멈췄습니다. 서버 종료는 미확인입니다. 마지막 임대는 45초입니다."
	} else {
		a.mu.Lock()
		a.state.Accepted = end.Accepted
		a.state.VerifiedBytes = end.VerifiedBytes
		a.mu.Unlock()
	}
	a.finish(phase, msg)
}

func (a *app) forget() bool {
	a.mu.Lock()
	defer a.mu.Unlock()
	if decide("session", 2, a.mode(), flagValue(a.done != nil), flagValue(a.quit), flagValue(a.state.Checking),
		0, 0, flagValue(a.done == nil && a.server != nil && a.server.id.valid())) != 1 {
		return false
	}
	a.done = make(chan struct{})
	a.state.Phase = "leaving"
	a.state.Message = "서버에서 이 앱의 참여 세션을 해지하고 있습니다."
	go func() {
		ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
		defer cancel()
		if err := a.server.leave(ctx); err != nil {
			a.finish("error", "탈퇴 확인 실패. "+err.Error())
			return
		}
		a.mu.Lock()
		a.state.Session = ""
		a.state.Accepted = 0
		a.state.VerifiedBytes = 0
		a.mu.Unlock()
		a.finish("left", "서버 세션을 해지하고 이 기기의 참여 정보를 지웠습니다.")
	}()
	return true
}

type action struct {
	Automatic            bool
	Key, Action, Consent string
	Minutes              int
	Visible              bool
}

func (a *app) handler(host, key string) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		w.Header().Set("Referrer-Policy", "no-referrer")
		w.Header().Set("X-Content-Type-Options", "nosniff")
		w.Header().Set("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; img-src data:; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
		if r.Host != host {
			http.Error(w, "invalid host", 403)
			return
		}
		if r.Method == "GET" && r.URL.Path == "/" {
			w.Header().Set("Content-Type", "text/html; charset=utf-8")
			w.Write(page)
			return
		}
		if r.Method != "POST" || r.URL.Path != "/control" || r.Header.Get("Origin") != "http://"+host {
			http.Error(w, "invalid origin", 403)
			return
		}
		var cmd action
		data, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 1024))
		if err != nil || json.Unmarshal(data, &cmd) != nil || cmd.Key != key {
			http.Error(w, "invalid session", 403)
			return
		}
		a.mu.Lock()
		a.seen = time.Now()
		if cmd.Visible {
			a.visible = a.seen
		}
		a.mu.Unlock()
		ok := true
		switch cmd.Action {
		case "status":
			if cmd.Visible {
				a.mu.Lock()
				a.clientReady = true
				a.mu.Unlock()
			}
		case "repair":
			ok = cmd.Visible && a.retryLocal(false)
		case "isolate":
			ok = cmd.Visible && cmd.Consent == "isolate-unreadable-guest" && a.retryLocal(true)
		case "join":
			ok = cmd.Visible && a.start(cmd.Minutes, cmd.Consent, cmd.Automatic)
		case "install":
			ok = cmd.Visible && a.installOnly(cmd.Automatic)
		case "automatic":
			a.mu.Lock()
			ok = cmd.Visible && a.allowed(settingsAction) && a.configureLocked(cmd.Automatic)
			a.mu.Unlock()
		case "check":
			a.mu.Lock()
			ok = cmd.Visible && a.checkLocked()
			a.mu.Unlock()
		case "quit":
			a.mu.Lock()
			ok = cmd.Visible && decide("session", 3, a.mode(), flagValue(a.done != nil), flagValue(a.quit),
				flagValue(a.state.Checking), 0, 0, 0) == 1
			if ok {
				a.quit = true
				a.state.Phase = "closed"
				a.state.Message = "앱이 종료됐습니다. 설치한 OMC Connect를 다시 열면 준비한 버전을 사용합니다."
			}
			a.mu.Unlock()
		case "stop":
			a.stop()
		case "leave":
			ok = a.forget()
		default:
			ok = false
		}
		w.Header().Set("Content-Type", "application/json")
		if !ok {
			w.WriteHeader(http.StatusConflict)
		}
		json.NewEncoder(w).Encode(a.snapshot())
	}
}

func (a *app) watchdog(now time.Time) bool {
	a.mu.Lock()
	defer a.mu.Unlock()
	action := decide("watchdog", flagValue(a.done != nil), flagValue(a.state.Checking), flagValue(a.quit),
		uint64(max(now.Sub(a.visible), 0)), uint64(max(now.Sub(a.seen), 0)))
	if a.cancel != nil && (action == 0 || action&2 != 0) {
		a.cancel()
	}
	return action&4 != 0
}

// Reopen only this user's running instance. Never honor arbitrary launch URLs.
var localAddress = regexp.MustCompile("^http://127[.]0[.]0[.]1:[0-9]{1,5}/#[A-Z2-7]{26}$")

func checkLocalUI(host string) error {
	c := http.Client{Timeout: 3 * time.Second, Transport: &http.Transport{DisableKeepAlives: true}, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	res, err := c.Get("http://" + host + "/")
	if err != nil {
		return err
	}
	defer res.Body.Close()
	body, err := io.ReadAll(io.LimitReader(res.Body, int64(len(page)+1)))
	if err != nil || res.StatusCode != 200 || string(body) != string(page) {
		return errors.New("제어 화면 시작 실패")
	}
	return nil
}

func launch() error {
	noBrowser := flag.Bool("no-browser", false, "Print the local address instead of opening the default browser")
	self := flag.Bool("self-check", false, "Check the local worker without network access")
	showVersion := flag.Bool("version", false, "Print the version and exit")
	repair := flag.Bool("finish-launcher-repair", false, "Finish the verified Windows launcher transition")
	flag.Parse()
	if *showVersion {
		fmt.Println(version)
		return nil
	}
	if *self {
		if !selfCheck() {
			return errors.New("self-check failed")
		}
		fmt.Println(version, platform, policy, scope)
		return nil
	}
	dir, err := configDir()
	if err != nil {
		return err
	}
	u := newUpdater(dir)
	if *repair {
		return finishRepair(u)
	}
	started, fellBack := dispatchInstalled(u, *noBrowser)
	if started {
		return nil
	}
	window := filepath.Join(dir, "window")
	file, err := lock(filepath.Join(dir, "app.lock"))
	if err != nil {
		if raw, readErr := os.ReadFile(window); readErr == nil && localAddress.Match(raw) {
			if *noBrowser {
				fmt.Println(string(raw))
				return nil
			}
			return openBrowser(string(raw))
		}
		return errors.New("이미 실행 중이거나 폴더가 잠겨 있습니다. 기존 화면을 확인하세요.")
	}
	defer file.Close()
	server, guestErr := newRemote(dir)
	a := makeApp(server, u, fellBack)
	a.started = time.Now()
	a.state.Starting = runningSlot(u)
	a.state.SessionIssue = guestErr != nil
	a.state.RecordIssue = u.reconcile() != nil
	a.localMessage()
	listener, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		return err
	}
	host := listener.Addr().String()
	key := rand.Text()
	local := &http.Server{Handler: a.handler(host, key), ReadTimeout: 4 * time.Second, WriteTimeout: 5 * time.Second,
		IdleTimeout: 15 * time.Second, MaxHeaderBytes: 8192}
	failed := make(chan error, 1)
	go func() { failed <- local.Serve(listener) }()
	address := "http://" + host + "/#" + key
	if err := writePrivate(window, []byte(address)); err != nil {
		local.Close()
		return err
	}
	defer os.Remove(window)
	if err := checkLocalUI(host); err != nil {
		local.Close()
		return err
	}
	// The child may only be promoted after an authenticated local UI contact.
	a.mu.Lock()
	if !a.restricted() {
		a.autoCheckLocked()
	}
	a.mu.Unlock()
	if runtime.GOOS == "windows" {
		defer func() {
			if needsLauncherRepair(u) && !a.state.Starting && !a.state.RecordIssue {
				exe, err := os.Executable()
				if err == nil {
					_ = exec.Command(exe, "--finish-launcher-repair").Start()
				}
			}
		}()
	}
	if *noBrowser || openBrowser(address) != nil {
		fmt.Println(address)
	}
	tick := time.NewTicker(time.Second)
	defer tick.Stop()
	exit, restore := signal.NotifyContext(context.Background(), os.Interrupt)
	defer restore()
loop:
	for {
		select {
		case err = <-failed:
			break loop
		case <-exit.Done():
			break loop
		case now := <-tick.C:
			a.settleLaunch(now)
			if a.watchdog(now) {
				break loop
			}
		}
	}
	local.Close()
	a.mu.Lock()
	if a.updateCancel != nil {
		a.updateCancel()
	}
	updates := a.updateDone
	a.mu.Unlock()
	if updates != nil {
		<-updates
	}
	if done := a.stop(); done != nil {
		<-done
	}
	return err
}

func main() {
	runtime.GOMAXPROCS(1)
	if err := launch(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
