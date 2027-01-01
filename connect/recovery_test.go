// SPDX-License-Identifier: Apache-2.0
package main

import (
	"bytes"
	"context"
	"crypto/ed25519"
	"crypto/rand"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
)

// Release builds compare the native Rattle program with the portable module
// for every tuple over these finite decision boundaries.
func TestRattleParity(t *testing.T) {
	native := os.Getenv("OMC_RATTLE_CHECK")
	if native == "" {
		t.Skip("set OMC_RATTLE_CHECK to the native Rattle test program")
	}
	var input, want bytes.Buffer
	for _, fn := range []struct {
		name    string
		domains []int
	}{
		{"startup", []int{2, 2, 2, 2, 2}}, {"mirror", []int{3, 2, 3, 3, 2, 3, 2}},
		{"outcome", []int{5, 2, 2}}, {"launcher", []int{2, 3, 3, 3, 3, 3, 3, 16}},
		{"offer", []int{4, 4, 4, 2, 4, 3, 3}}, {"cache", []int{2, 2}}, {"ready", []int{2, 2, 2, 2}},
		{"automatic", []int{2, 2, 2}}, {"retain", []int{4, 4, 4, 4}},
		{"recover", []int{4, 4, 4, 4}},
		{"mode", []int{2, 2, 2}}, {"allow", []int{6, 6, 2, 2, 2, 2, 2}},
		{"isolate", []int{2, 2, 2, 2}}, {"child", []int{2, 2}},
		{"transition", []int{16, 2}}, {"rollback", []int{5, 4, 4, 4, 4, 4}},
		{"session", []int{4, 5, 2, 2, 2, 2, 6, 2}}, {"watchdog", []int{2, 2, 2, 2, 2}},
		{"lease", []int{4, 2, 2, 3, 3}}, {"assigned", []int{3, 3, 3, 3}},
		{"submit", []int{2, 3, 3, 2}}, {"ack", []int{3, 3, 3, 3, 3, 3, 3}},
	} {
		var add func([]uint64)
		add = func(args []uint64) {
			if len(args) < len(fn.domains) {
				for k := 0; k < fn.domains[len(args)]; k++ {
					add(append(args, uint64(k)))
				}
				return
			}
			input.WriteString(fn.name)
			for _, arg := range args {
				fmt.Fprint(&input, " ", arg)
			}
			input.WriteByte('\n')
			fmt.Fprintln(&want, decide(fn.name, args...))
		}
		add(nil)
	}
	for _, ns := range []uint64{9999999999, 10000000000, 10000000001} {
		fmt.Fprintln(&input, "child", 0, ns)
		fmt.Fprintln(&want, decide("child", 0, ns))
	}
	cmd := exec.Command(native)
	for _, tc := range []struct {
		name string
		args []uint64
	}{
		{"limits", []uint64{1, 65536, 5000, 10000, 45000, 1}},
		{"publication", []uint64{100, 1, 15552001, 33554432, 1, 1}},
		{"publication", []uint64{100, 1, 15552002, 33554432, 1, 1}},
		{"limits", []uint64{1, 65536, 5000, 10000, 45000, 0}},
		{"watchdog", []uint64{0, 0, 0, 6000000001, 120000000001}},
		{"submit", []uint64{5000000000, 1, 2, 0}},
		{"lease", []uint64{3, 1, 0, 10, 46011}},
		{"session", []uint64{1, 1, 0, 0, 0, 1, 60, 0}},
	} {
		input.WriteString(tc.name)
		for _, v := range tc.args {
			fmt.Fprint(&input, " ", v)
		}
		input.WriteByte('\n')
		fmt.Fprintln(&want, decide(tc.name, tc.args...))
	}
	cmd.Stdin = &input
	got, err := cmd.Output()
	if err != nil || !bytes.Equal(got, want.Bytes()) {
		t.Fatal("Rattle decisions differ", err)
	}
	t.Log("native and portable results matched", bytes.Count(got, []byte("\n")))
}

func TestLauncherActionMatrix(t *testing.T) {
	for mask := 0; mask < 256; mask++ {
		bit := func(i uint) bool { return mask&(1<<i) != 0 }
		start, record, session, installed := bit(0), bit(1), bit(2), bit(3)
		checking, updater, busy, quit := bit(4), bit(5), bit(6), bit(7)
		open := !start && !record && !session
		state := decide("mode", flagValue(start), flagValue(record), flagValue(session))
		if (state == 1) != open || record && state != 2 || !record && session && state != 3 {
			t.Fatalf("mode %d for flags %d", state, mask)
		}
		for action, want := range map[uint64]bool{
			installAction:  open && !busy && !installed,
			settingsAction: open && installed,
			checkAction:    open && installed && !checking && updater,
			retryAction:    !busy && !checking && updater && (record || session),
		} {
			got := decide("allow", action, state, flagValue(installed), flagValue(checking),
				flagValue(updater), flagValue(busy), flagValue(quit))
			if got != flagValue(want && !quit) {
				t.Fatalf("action %d for flags %d got %d", action, mask, got)
			}
		}
		if decide("isolate", flagValue(bit(0)), flagValue(bit(1)), flagValue(bit(2)), flagValue(bit(3))) != flagValue(bit(0) && bit(1) && bit(2) && !bit(3)) {
			t.Fatal("unexpected guest isolation", mask)
		}
	}
	if decide("child", 0, 10000000000) != 0 || decide("child", 0, 10000000001) != 1 || decide("child", 1, 0) != 1 {
		t.Fatal("child probation boundary")
	}
}

type fixtureFeed struct {
	update    *updater
	data      []byte
	announced release
	canStart  bool
	gets      int
}

func newFeed(t *testing.T) *fixtureFeed {
	pub, key, _ := ed25519.GenerateKey(rand.Reader)
	f := &fixtureFeed{canStart: true}
	f.update = &updater{dir: t.TempDir(), key: pub, probe: func(s, v string) bool { return f.canStart && executable(s) },
		get: func(ctx context.Context, url string, n int64) ([]byte, error) {
			if url == channelURL {
				return signed(t, f.announced, key), nil
			}
			f.gets++
			return f.data, nil
		}}
	return f
}
func (f *fixtureFeed) announce(v string) string {
	f.data = []byte("test-" + v)
	f.announced = example(v, f.data)
	return f.announced.path(f.update.dir)
}
func (f *fixtureFeed) stage(t *testing.T, v string) string {
	t.Helper()
	name := f.announce(v)
	if _, e := f.update.check(context.Background(), 0); e != nil {
		t.Fatal(e)
	}
	return name
}

func TestInterruptedPermissionsAndReady(t *testing.T) {
	f := newFeed(t)
	u := f.update
	path := f.announce("1.1.0")
	if err := writePrivate(path, f.data); err != nil {
		t.Fatal(err)
	}
	if _, err := u.check(context.Background(), 0); err != nil || !executable(path) || f.gets != 0 {
		t.Fatal(err)
	}
	if runtime.GOOS != "windows" {
		if err := os.Chmod(path, 0600); err != nil {
			t.Fatal(err)
		}
		if _, err := u.check(context.Background(), 0); err != nil || !executable(path) {
			t.Fatal("failed permission repair", err)
		}
	}
	f.canStart = false
	if msg, err := u.check(context.Background(), 0); err == nil || strings.Contains(msg, "준비 완료") {
		t.Fatal("reported ready without probe")
	}
	f.announce("1.2.0")
	if _, err := u.check(context.Background(), 0); err == nil {
		t.Fatal("failed stage selected")
	}
	if _, err := os.Stat(f.announced.path(u.dir)); !os.IsNotExist(err) {
		t.Fatal("published before probe")
	}
	if files, _ := filepath.Glob(filepath.Join(u.dir, ".connect-stage-*")); len(files) != 0 {
		t.Fatal("left staging file")
	}
}

func TestConfirmedSurvivesTwoFailedLaunches(t *testing.T) {
	f := newFeed(t)
	u := f.update
	good := f.stage(t, "1.0.1")
	if len(u.load().Healthy) != 0 {
		t.Fatal("download counted as startup")
	}
	if ok, _ := u.dispatch(func(s string) bool { return s == good }); !ok {
		t.Fatal("control")
	}
	for _, version := range []string{"1.0.2", "1.0.3"} {
		next := f.stage(t, version)
		var tried []string
		ok, fell := u.dispatch(func(s string) bool { tried = append(tried, s); return s == good })
		if !ok || !fell || len(tried) != 2 || tried[0] != next || tried[1] != good {
			t.Fatal(tried)
		}
		if ok, _ := u.dispatch(func(s string) bool {
			if s != good {
				t.Fatal("retried failed candidate")
			}
			return true
		}); !ok {
			t.Fatal("lost fallback")
		}
		if msg, err := u.check(context.Background(), 0); err != nil || strings.Contains(msg, "준비 완료") {
			t.Fatal("failed candidate rearmed")
		}
	}
	f.stage(t, "1.0.4")
	if u.receipt(u.load().Previous).Version != "1.0.1" {
		t.Fatal("lost startup evidence")
	}
}

func TestRebuildFromMirrorThenFreshRelease(t *testing.T) {
	f := newFeed(t)
	u := f.update
	first := f.stage(t, "1.0.4")
	if ok, _ := u.dispatch(func(s string) bool { return s == first }); !ok {
		t.Fatal("first launch")
	}
	damage := func(file string) {
		if err := os.WriteFile(filepath.Join(u.dir, file), []byte("{"), 0600); err != nil {
			t.Fatal(err)
		}
	}
	damage("installed.json")
	f.announce("1.0.3")
	if _, err := u.check(context.Background(), 0); err == nil {
		t.Fatal("lost version floor")
	}
	if s, e := readSlots(u.dir); e != nil || u.receipt(s.Current).Version != "1.0.4" {
		t.Fatal("primary not restored", e)
	}
	damage("installed.backup.json")
	if err := u.confirmRunning(); err != nil {
		t.Fatal(err)
	}
	damage("installed.json")
	if u.receipt(u.load().Healthy).Version != "1.0.4" {
		t.Fatal("missing confirmed backup")
	}
	damage("installed.backup.json")
	if ok, _ := u.dispatch(func(string) bool { t.Fatal("unverified file"); return true }); ok {
		t.Fatal("invalid slots")
	}
	repair := f.stage(t, "1.0.5")
	if ok, _ := u.dispatch(func(s string) bool { return s == repair }); !ok {
		t.Fatal("fresh recovery")
	}
}

func TestRecoveryStillChecksAndHonorsOptOut(t *testing.T) {
	for _, automatic := range []bool{true, false} {
		u := newUpdater(t.TempDir())
		if _, err := saveSettings(u.dir, automatic); err != nil {
			t.Fatal(err)
		}
		calls := 0
		u.get = func(_ context.Context, address string, _ int64) ([]byte, error) { calls++; return nil, offline }
		r, err := newRemote(u.dir)
		if err != nil {
			t.Fatal(err)
		}
		a := makeApp(r, u, true)
		a.mu.Lock()
		a.state.Installed = true
		a.autoCheckLocked()
		done := a.updateDone
		a.mu.Unlock()
		if done != nil {
			<-done
		}
		if (calls == 1) != automatic || a.snapshot().Recovery == "" {
			t.Fatal("automatic check after fallback", calls, automatic)
		}
	}
}

func TestDamagedPreferenceNeedsExplicitChoice(t *testing.T) {
	dir := t.TempDir()
	if err := os.WriteFile(filepath.Join(dir, "updates.json"), []byte("{"), 0600); err != nil {
		t.Fatal(err)
	}
	r, _ := newRemote(dir)
	a := makeApp(r, newUpdater(dir), false)
	if a.state.Automatic {
		t.Fatal("recovered consent implicitly")
	}
	if _, err := saveSettings(dir, true); err != nil {
		t.Fatal(err)
	}
	if p, err := settings(dir); err != nil || !p.Automatic {
		t.Fatal(p, err)
	}
}

func TestRollbackVersionsAndLateEvents(t *testing.T) {
	// Neither repeated receipts nor two signatures for the same version
	// may fill both backup positions.
	for incoming := 1; incoming <= 4; incoming++ {
		for bits := 0; bits < 1024; bits++ {
			var row [5]uint64
			for i := range row {
				row[i] = uint64(bits >> (2 * i) & 3)
			}
			want := uint64(256)
			seen := map[uint64]bool{0: true, row[0]: true, row[1]: true}
			shift := 0
			for i, v := range row[2:] {
				if v >= uint64(incoming) || seen[v] {
					continue
				}
				want |= uint64(i+1) << shift
				shift += 4
				seen[v] = true
				if shift == 8 {
					break
				}
			}
			got := decide("rollback", uint64(incoming), row[0], row[1], row[2], row[3], row[4])
			if got != want {
				t.Fatalf("rollback %d %v: %x != %x", incoming, row, got, want)
			}
		}
	}
	for _, tt := range []struct{ mask, success, want uint64 }{
		{0, 0, 1}, {0, 1, 1}, {1, 1, 0x65031}, {1, 0, 0x61432}, {3, 0, 0x61430},
		{2, 1, 1}, {6, 0, 0x15044}, {8, 0, 0x15032}, {14, 0, 0x15000},
		{4, 1, 0x65431}, {16, 0, 0},
	} {
		if got := decide("transition", tt.mask, tt.success); got != tt.want {
			t.Fatalf("transition %v: %x", tt, got)
		}
	}
}

func TestParticipationBoundaries(t *testing.T) {
	for _, duration := range []uint64{0, 4, 5, 6, 14, 15, 16, 59, 60, 61} {
		for mask := 0; mask < 16; mask++ {
			ready := mask&1 == 0
			busy := mask&2 != 0
			closing := mask&4 != 0
			consent := mask&8 != 0
			want := ready && !busy && !closing && consent && (duration == 5 || duration == 15 || duration == 60)
			got := decide("session", 1, flagValue(ready), flagValue(busy), flagValue(closing), 0, flagValue(consent), duration, 0)
			if got != flagValue(want) {
				t.Fatal("unexpected join", mask, duration)
			}
		}
	}
	for _, tc := range []struct {
		name string
		want uint64
		args []uint64
	}{
		{"watchdog", 1, []uint64{0, 0, 0, 6000000000, 120000000000}},
		{"publication", 1, []uint64{100, 1, 15552001, 33554432, 1, 1}},
		{"publication", 0, []uint64{100, 1, 15552002, 33554432, 1, 1}},
		{"publication", 0, []uint64{100, 1, 2, 1, 1, 2}},
		{"publication", 1, []uint64{100, 1, 2, 1, 0, 2}},
		{"publication", 0, []uint64{100, ^uint64(0) - 1, ^uint64(0), 1, 0, 2}},
		{"watchdog", 7, []uint64{0, 0, 0, 6000000001, 120000000001}},
		{"watchdog", 3, []uint64{1, 0, 1, 6000000001, 120000000001}},
		{"watchdog", 1, []uint64{0, 1, 1, 0, 0}},
		{"lease", 1, []uint64{3, 1, 0, 100, 46100}}, {"lease", 0, []uint64{3, 1, 0, 100, 46101}},
		{"lease", 0, []uint64{3, 1, 0, 100, 100}}, {"lease", 0, []uint64{1, 1, 1, 100, 100}},
		{"assigned", 1, []uint64{65536, 1, 2, 2}}, {"assigned", 0, []uint64{65537, 1, 2, 2}},
		{"assigned", 0, []uint64{1, 1, 3, 2}}, {"submit", 0, []uint64{5000000000, 1, 2, 0}},
		{"submit", 1, []uint64{4999999999, 1, 2, 0}}, {"submit", 0, []uint64{1, 1, 2, 1}},
		{"ack", 0, []uint64{1, 1, 0, 1, 3, 2, 1}}, {"ack", 0, []uint64{1, 1, 2, 2, 1, 2, 1}},
		{"ack", 1, []uint64{1, 1, 0, 1, 1, 2, 1}}, {"ack", 0, []uint64{2, 1, 0, 1, 1, 2, 1}},
	} {
		if got := decide(tc.name, tc.args...); got != tc.want {
			t.Fatal(tc, got)
		}
	}
}
