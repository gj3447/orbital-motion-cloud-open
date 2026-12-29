// SPDX-License-Identifier: Apache-2.0
package main

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

var sample = identity{"pf_" + strings.Repeat("Q", 43), strings.Repeat("a", 64), strings.Repeat("b", 64)}

func validReply() reply {
	no := false
	return reply{Schema: "omc-browser-participation/1", Policy: policy, State: "AVAILABLE",
		Active: true, ExpiresAt: time.Now().Add(lease).UnixMilli(), CorpusRevision: strings.Repeat("c", 64),
		Limits: limits{1, 65536, 5000, 10000, 45000, &no}, ResultAuthority: "OWNER_REPORTED"}
}

func assigned(v *reply) {
	v.State = "WORK_ASSIGNED"
	v.Task = &task{"browser-" + strings.Repeat("d", 32), "public-corpus-audit/v1", "문서\n😀", v.CorpusRevision, strings.Repeat("e", 64), v.ExpiresAt}
}

func serverFor(t *testing.T, handle func(string, []byte) reply) *remote {
	t.Helper()
	r, err := newRemote(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	ts := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) {
		if req.Method != "POST" || req.Header.Get("Origin") != r.base {
			t.Error("bad request")
		}
		write := json.NewEncoder(w).Encode
		if req.URL.Path == "/api/program-feed/v1/session" {
			http.SetCookie(w, &http.Cookie{Name: "mhb_program_feed", Value: sample.Token, Secure: true, HttpOnly: true})
			write(map[string]string{"csrfToken": sample.CSRF, "sessionId": sample.Session})
			return
		}
		c, err := req.Cookie("mhb_program_feed")
		if err != nil || c.Value != sample.Token || req.Header.Get("X-CSRF-Token") != sample.CSRF || req.Header.Get("X-HOH-Session") != sample.Session {
			t.Error("missing guest binding")
			w.WriteHeader(403)
			return
		}
		if req.URL.Path == "/api/program-feed/v1/auth/logout" {
			write(map[string]bool{"signedOut": true})
			return
		}
		if req.URL.Path != "/api/program-feed/v1/omc/contribution" {
			t.Error("unexpected endpoint")
		}
		var a struct {
			Action string
			Body   json.RawMessage
		}
		if err := json.NewDecoder(req.Body).Decode(&a); err != nil {
			t.Error(err)
		}
		write(handle(a.Action, a.Body))
	}))
	t.Cleanup(ts.Close)
	r.base = ts.URL
	r.client.Transport = ts.Client().Transport
	return r
}

func TestConsentWorkStopLeave(t *testing.T) {
	var calls, installs atomic.Int32
	r := serverFor(t, func(action string, body []byte) reply {
		v := validReply()
		calls.Add(1)
		switch action {
		case "join":
			var request struct {
				Policy   string
				Accepted bool
			}
			if json.Unmarshal(body, &request) != nil || request.Policy != policy || !request.Accepted {
				t.Error("missing consent")
			}
		case "next":
			assigned(&v)
		case "result":
			var q struct {
				JobID     string
				Result    audit
				ElapsedMs int
			}
			if json.Unmarshal(body, &q) != nil || q.JobID != "browser-"+strings.Repeat("d", 32) ||
				q.Result != (audit{"41c76002b2327b033dd8591448eb6270f36543c6a0de98206c64124d3d192e30", 11, 4, 2}) || q.ElapsedMs < 0 || q.ElapsedMs > 5000 {
				t.Error("wrong receipt", string(body))
			}
			v.Accepted = 1
			v.VerifiedBytes = 11
			v.VerifiedAt = time.Now().UnixMilli()
			v.ResultAuthority = "OWNER_VERIFIED"
		case "stop":
			v.Active = false
			v.State = "STOPPED"
			v.Accepted = 1
			v.VerifiedBytes = 11
		default:
			t.Error(action)
		}
		return v
	})
	a := &app{server: r, install: func() error { installs.Add(1); return nil }}
	if a.start(5, "") || a.start(90, policy) || calls.Load() != 0 || installs.Load() != 0 {
		t.Fatal("invalid consent")
	}
	if !a.start(5, policy) || a.start(5, policy) || a.forget() {
		t.Fatal("duplicate start or leave during work")
	}
	await(t, a, "verified")
	if s := a.snapshot(); s.Accepted != 1 || s.VerifiedBytes != 11 {
		t.Fatal(s)
	}
	a.watchdog(time.Now().Add(7 * time.Second))
	await(t, a, "paused")
	if calls.Load() != 4 {
		t.Fatal("unexpected calls", calls.Load())
	}
	reloaded, err := newRemote(filepath.Dir(r.file))
	if err != nil || reloaded.id != sample {
		t.Fatal("session did not persist", err)
	}
	if !a.forget() {
		t.Fatal("leave refused")
	}
	await(t, a, "left")
	if _, err := os.Stat(r.file); !os.IsNotExist(err) || a.snapshot().Session != "" {
		t.Fatal("credentials retained")
	}
}
func await(t *testing.T, a *app, want string) {
	t.Helper()
	end := time.Now().Add(4 * time.Second)
	for time.Now().Before(end) {
		if a.snapshot().Phase == want {
			return
		}
		time.Sleep(5 * time.Millisecond)
	}
	t.Fatalf("want %s got %#v", want, a.snapshot())
}

func TestRefuseChangedTermsAndUnverifiedResults(t *testing.T) {
	cases := map[string]func(*reply){
		"oversize":          func(v *reply) { v.Task.Text = strings.Repeat("한", 22000) },
		"wrong corpus":      func(v *reply) { v.Task.CorpusRevision = "old" },
		"expired":           func(v *reply) { v.Task.ExpiresAt = 1 },
		"arbitrary program": func(v *reply) { v.Task.Template = "shell" },
		"more workers":      func(v *reply) { v.Limits.Workers = 2 },
		"gpu":               func(v *reply) { *v.Limits.GPU = true },
		"missing policy":    func(v *reply) { v.Policy = "" },
		"inactive":          func(v *reply) { v.Active = false },
		"no receipt":        func(v *reply) {},
	}
	for name, change := range cases {
		t.Run(name, func(t *testing.T) {
			r := serverFor(t, func(action string, body []byte) reply {
				v := validReply()
				if action == "next" {
					assigned(&v)
					change(&v)
				} else if name != "no receipt" {
					t.Error("unexpected submission")
				}
				return v
			})
			r.id = sample
			if _, err := r.next(context.Background()); err == nil {
				t.Fatal("accepted")
			}
		})
	}
}

func TestLocalAccessAndNoOverwrite(t *testing.T) {
	a := &app{}
	for _, tc := range []struct {
		host, origin, key string
		code              int
	}{
		{"app", "http://evil", "key", 403}, {"evil", "http://app", "key", 403},
		{"app", "http://app", "other", 403}, {"app", "http://app", "key", 200}} {
		q := httptest.NewRequest("POST", "http://"+tc.host+"/control", strings.NewReader(fmt.Sprintf(`{"action":"status","key":%q}`, tc.key)))
		q.Header.Set("Origin", tc.origin)
		w := httptest.NewRecorder()
		a.handler("app", "key")(w, q)
		if w.Code != tc.code {
			t.Fatal(tc, w.Code)
		}
	}
	path := filepath.Join(t.TempDir(), "app")
	for i := 0; i < 2; i++ {
		if err := put(path, []byte("old"), 0700); err != nil {
			t.Fatal(err)
		}
	}
	if put(path, []byte("new"), 0700) == nil {
		t.Fatal("overwrite")
	}
	first, err := lock(path)
	if err != nil {
		t.Fatal(err)
	}
	defer first.Close()
	if second, err := lock(path); err == nil {
		second.Close()
		t.Fatal("duplicate owner")
	}
}

func TestBlockedRedirectAndSessionExpiry(t *testing.T) {
	var leaked atomic.Bool
	remoteTarget := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		leaked.Store(true)
	}))
	defer remoteTarget.Close()
	r, err := newRemote(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	redirect := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, q *http.Request) {
		if strings.HasSuffix(q.URL.Path, "/session") {
			http.Redirect(w, q, remoteTarget.URL, 307)
			return
		}
		w.WriteHeader(401)
	}))
	defer redirect.Close()
	r.base = redirect.URL
	r.id = sample
	if r.enroll(context.Background()) == nil || leaked.Load() {
		t.Fatal("followed redirect")
	}
	if err := writePrivate(r.file, []byte("expired")); err != nil {
		t.Fatal(err)
	}
	if err := r.leave(context.Background()); err != nil || r.id.valid() {
		t.Fatal("stale credential", err)
	}
	if _, err := os.Stat(r.file); !os.IsNotExist(err) {
		t.Fatal("retained credential")
	}
}

func TestIdleIsNotVerifiedWork(t *testing.T) {
	r := serverFor(t, func(action string, body []byte) reply {
		if action != "next" {
			t.Error("unexpected submission")
		}
		return validReply()
	})
	r.id = sample
	v, err := r.next(context.Background())
	if err != nil || v.Task != nil || v.VerifiedAt != 0 || v.Accepted != 0 {
		t.Fatal(v, err)
	}
}

func TestEndDuringEnrollment(t *testing.T) {
	r := serverFor(t, func(action string, body []byte) reply {
		t.Error("work after cancel")
		return validReply()
	})
	ready, release := make(chan struct{}), make(chan struct{})
	a := &app{server: r, install: func() error { close(ready); <-release; return nil }}
	if !a.start(5, policy) {
		t.Fatal("start")
	}
	<-ready
	a.stop()
	close(release)
	await(t, a, "paused")
	if a.snapshot().Session != "" {
		t.Fatal("session created after stop")
	}
}
