// SPDX-License-Identifier: Apache-2.0
package main

import (
	"bytes"
	"encoding/json"
	"os"
	"path/filepath"
	"time"
)

// Current is a staged release and the version floor. Only the running UI
// confirms Healthy. A failed candidate must never replace Previous.
type slots struct {
	Current, Previous, Healthy, Failed []byte
	Sequence                           uint64
	Spare, OtherFailed                 []byte
	Integrity                          string
}

func readSlotFile(file string) (slots, error) {
	var s slots
	info, err := os.Lstat(file)
	if err != nil {
		return s, err
	}
	if !info.Mode().IsRegular() || info.Size() > 160<<10 {
		return slots{}, rejected
	}
	raw, err := os.ReadFile(file)
	if err != nil || json.Unmarshal(raw, &s) != nil {
		return slots{}, rejected
	}
	return s, nil
}
func readSlots(dir string) (slots, error) {
	s, err := readSlotFile(filepath.Join(dir, "installed.json"))
	if os.IsNotExist(err) {
		return slots{}, nil
	}
	return s, err
}

func number(v string) uint64 {
	n := rank(v)
	if n <= 0 {
		return 0
	}
	return uint64(n)
}

func (u *updater) receipt(raw []byte) release {
	m, _ := verify(raw, u.key, time.Time{})
	return m
}

// Integrity is a local torn-write detector, not an authentication authority.
// Every executable still needs an independently verified release signature.
func (s slots) checksum() string {
	s.Integrity = ""
	b, _ := json.Marshal(s)
	return sum(b)
}

func (s slots) candidates() [][]byte { return [][]byte{s.Current, s.Healthy, s.Previous, s.Spare} }

func (u *updater) record(file string) (slots, uint64) {
	s, err := readSlotFile(filepath.Join(u.dir, file))
	if err != nil || (s.Integrity != "" && s.Integrity != s.checksum()) {
		return slots{}, 0
	}
	high := number(u.receipt(s.Current).Version)
	if high == 0 || s.Sequence == ^uint64(0) {
		return slots{}, 0
	}
	for _, raw := range [][]byte{s.Previous, s.Healthy, s.Spare, s.Failed, s.OtherFailed} {
		if len(raw) == 0 {
			continue
		}
		n := number(u.receipt(raw).Version)
		if n == 0 || n > high {
			return slots{}, 0
		}
	}
	return s, high
}

func (s slots) quality() uint64 {
	n := flagValue(s.Integrity != "") * 8
	for _, v := range [][]byte{s.Healthy, s.Previous, s.Failed, s.OtherFailed, s.Spare} {
		n += flagValue(len(v) > 0)
	}
	return n
}

func (u *updater) selection() (slots, error) {
	a, n := u.record("installed.json")
	b, m := u.record("installed.backup.json")
	switch decide("mirror", n, a.Sequence, a.quality(), m, b.Sequence, b.quality(), flagValue(a.checksum() == b.checksum())) {
	case 1:
		return a, nil
	case 2:
		return b, nil
	case 3:
		return slots{}, rejected
	}
	return slots{}, nil
}

func (u *updater) load() slots { s, _ := u.selection(); return s }

func (u *updater) store(s slots) error {
	s.Sequence++
	s.Integrity = s.checksum()
	data, err := json.Marshal(s)
	if err != nil {
		return err
	}
	// Never start replacing one copy if the other is not even a regular file.
	for _, name := range []string{"installed.backup.json", "installed.json"} {
		st, e := os.Lstat(filepath.Join(u.dir, name))
		if !os.IsNotExist(e) && (e != nil || !st.Mode().IsRegular()) {
			return rejected
		}
	}
	if err = writePrivate(filepath.Join(u.dir, "installed.backup.json"), data); err != nil {
		return err
	}
	return writePrivate(filepath.Join(u.dir, "installed.json"), data)
}

func (u *updater) reconcile() error {
	s, err := u.selection()
	if err != nil || len(s.Current) == 0 {
		return err
	}
	for _, name := range []string{"installed.json", "installed.backup.json"} {
		saved, n := u.record(name)
		if n == 0 || saved.Integrity == "" || s.checksum() != saved.checksum() {
			return u.store(s)
		}
	}
	return nil
}

func (u *updater) removeObsolete(before, after slots) {
	keep := map[string]bool{}
	for _, raw := range after.candidates() {
		if m := u.receipt(raw); m.Version != "" {
			keep[m.path(u.dir)] = true
		}
	}
	for _, raw := range before.candidates() {
		m := u.receipt(raw)
		if m.Version == "" || m.Version == version {
			continue
		}
		path := m.path(u.dir)
		if !keep[path] && !runningFrom(path) && m.usable(u.dir) {
			_ = os.Remove(path)
		}
	}
}

func (u *updater) remember(raw []byte, success bool) error {
	s, err := u.selection()
	if err != nil {
		return err
	}
	before := s
	var which uint64
	for i, v := range s.candidates() {
		if len(raw) > 0 && bytes.Equal(v, raw) {
			which = uint64(i + 1)
			break
		}
	}
	switch decide("outcome", which, flagValue(success), flagValue(bytes.Equal(s.Healthy, raw))) {
	case 1:
		s.Healthy = raw
		if which == 1 {
			s.Spare = nil
		}
	case 2:
		s.Failed = raw
		if bytes.Equal(s.Healthy, raw) {
			s.Healthy = nil
		}
	case 3:
		s.OtherFailed = raw
		if bytes.Equal(s.Previous, raw) {
			s.Previous = s.Spare
			s.Spare = nil
		}
		if bytes.Equal(s.Spare, raw) {
			s.Spare = nil
		}
		if bytes.Equal(s.Healthy, raw) {
			s.Healthy = s.Previous
		}
	default:
		return nil
	}
	if err := u.store(s); err != nil {
		return err
	}
	u.removeObsolete(before, s)
	return nil
}

func (u *updater) confirmRunning() error {
	if err := u.reconcile(); err != nil {
		return err
	}
	for _, raw := range u.load().candidates() {
		m := u.receipt(raw)
		if m.Version == version && runningFrom(m.path(u.dir)) && m.usable(u.dir) {
			return u.remember(raw, true)
		}
	}
	return nil
}

func (u *updater) saveCandidate(s slots, raw []byte, m release) error {
	// Preserve the last distinct rollback candidate until the new launch
	// settles. A late failure of B after staging C must still have A.
	next := slots{Current: raw, Sequence: s.Sequence}
	for _, x := range [][]byte{s.Healthy, s.Previous, s.Spare} {
		if len(x) == 0 || bytes.Equal(x, s.OtherFailed) || bytes.Equal(x, next.Previous) {
			continue
		}
		prior := u.receipt(x)
		if decide("retain", number(prior.Version), 0, number(u.receipt(s.Failed).Version), number(m.Version)) != 1 || !prior.usable(u.dir) {
			continue
		}
		if len(next.Previous) == 0 {
			next.Previous = x
			next.Healthy = x
		} else {
			next.Spare = x
			break
		}
	}
	if err := u.store(next); err != nil {
		return rejected
	}
	u.removeObsolete(s, next)
	return nil
}
