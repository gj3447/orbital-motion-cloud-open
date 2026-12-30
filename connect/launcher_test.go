// SPDX-License-Identifier: Apache-2.0
package main

import (
	"bytes"
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func TestPartialRecordMustNotEraseGoodMirror(t *testing.T) {
	for _, field := range []string{"Previous", "Healthy", "Failed", "Sequence", "legacy"} {
		t.Run(field, func(t *testing.T) {
			f := newFeed(t)
			u := f.update
			a := f.stage(t, "1.0.1")
			u.dispatch(func(path string) bool { return path == a })
			b := f.stage(t, "1.0.2")
			u.dispatch(func(path string) bool { return path == a })
			s := u.load()
			if field == "legacy" {
				s.Integrity = ""
				copy, _ := json.Marshal(s)
				if e := writePrivate(filepath.Join(u.dir, "installed.backup.json"), copy); e != nil {
					t.Fatal(e)
				}
			}
			switch field {
			case "Previous", "legacy":
				s.Previous = nil
			case "Healthy":
				s.Healthy[8] ^= 1
			case "Failed":
				s.Failed[8] ^= 1
			case "Sequence":
				s.Sequence++
			}
			corrupt, _ := json.Marshal(s)
			if err := writePrivate(filepath.Join(u.dir, "installed.json"), corrupt); err != nil {
				t.Fatal(err)
			}
			if err := u.reconcile(); err != nil {
				t.Fatal(err)
			}
			ok, _ := u.dispatch(func(path string) bool {
				if path == b {
					t.Fatal("failed copy retried")
				}
				return path == a
			})
			if !ok || len(u.load().Previous) == 0 {
				t.Fatal("valid backup lost")
			}
		})
	}
}

func TestDelayedExitAndTwoFailures(t *testing.T) {
	f := newFeed(t)
	u := f.update
	a := f.stage(t, "1.0.1")
	u.dispatch(func(path string) bool { return path == a })
	b := f.stage(t, "1.0.2")
	ok, _ := u.dispatchWith(func(path string) bool {
		if path == b {
			if err := u.remember(u.load().Current, true); err != nil {
				t.Fatal(err)
			}
			f.stage(t, "1.0.3")
			return false
		}
		return path == a
	}, false)
	if _, err := os.Stat(a); !ok || err != nil || u.receipt(u.load().Previous).Version != "1.0.1" {
		t.Fatal("lost A")
	}
	u.dispatch(func(string) bool { return false })
	u.dispatch(func(string) bool { t.Fatal("retried a failed fallback"); return false })
}

func TestGuestRecoveryIsExplicit(t *testing.T) {
	d := t.TempDir()
	issue := []byte("{")
	file := filepath.Join(d, "guest.json")
	if err := writePrivate(file, issue); err != nil {
		t.Fatal(err)
	}
	r, err := newRemote(d)
	if err == nil || r == nil {
		t.Fatal("no recovery client")
	}
	a := makeApp(r, newUpdater(d), false)
	a.state.SessionIssue = true
	if a.start(5, policy) || a.retryLocal(false) {
		t.Fatal("joined without resolution")
	}
	if b, _ := os.ReadFile(file); !bytes.Equal(b, issue) {
		t.Fatal("lost guest")
	}
	if !a.retryLocal(true) || a.server.id.valid() {
		t.Fatal("recovery failed")
	}
	saved, _ := filepath.Glob(filepath.Join(d, "guest-recovery-*", "guest.json"))
	if len(saved) != 1 {
		t.Fatal("missing guest backup")
	}
	if b, _ := os.ReadFile(saved[0]); !bytes.Equal(b, issue) {
		t.Fatal("backup changed")
	}
}

func TestLauncherNeedsContactAndProbation(t *testing.T) {
	d := t.TempDir()
	r, _ := newRemote(d)
	a := makeApp(r, newUpdater(d), false)
	a.started = time.Now()
	a.state.Starting = true
	a.settleLaunch(a.started.Add(time.Minute))
	if !a.state.Starting || a.start(5, policy) {
		t.Fatal("missing UI contact")
	}
	a.clientReady = true
	a.settleLaunch(a.started.Add(9999 * time.Millisecond))
	if !a.state.Starting || a.checkLocked() {
		t.Fatal("premature update")
	}
	a.settleLaunch(a.started.Add(10 * time.Second))
	if a.state.Starting {
		t.Fatal("not released")
	}
}
