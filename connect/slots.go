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
}

func readSlotFile(file string) (slots, error) {
	var s slots
	info, err := os.Lstat(file)
	if err != nil {
		return s, err
	}
	if !info.Mode().IsRegular() || info.Size() > 100<<10 {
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

func (u *updater) record(file string) (slots, uint64) {
	s, err := readSlotFile(filepath.Join(u.dir, file))
	if err != nil {
		return slots{}, 0
	}
	high := number(u.receipt(s.Current).Version)
	if high == 0 {
		return slots{}, 0
	}
	// A corrupt optional entry cannot authorize a binary or erase the floor.
	for _, v := range []*[]byte{&s.Previous, &s.Healthy, &s.Failed} {
		if n := number(u.receipt(*v).Version); n == 0 || n > high {
			*v = nil
		}
	}
	return s, high
}

func (u *updater) load() slots {
	main, n := u.record("installed.json")
	back, b := u.record("installed.backup.json")
	switch decide("recover", n, main.Sequence, b, back.Sequence) {
	case 1:
		return main
	case 2:
		return back
	}
	return slots{}
}

func (u *updater) store(s slots) error {
	s.Sequence++
	data, err := json.Marshal(s)
	if err != nil {
		return err
	}
	// Both records contain signed envelopes, never unauthenticated paths.
	if err := writePrivate(filepath.Join(u.dir, "installed.backup.json"), data); err != nil {
		return err
	}
	return writePrivate(filepath.Join(u.dir, "installed.json"), data)
}

// Reconstitute a missing or truncated record only from the selected signed copy.
func (u *updater) reconcile() error {
	s := u.load()
	if len(s.Current) == 0 {
		return nil
	}
	for _, file := range []string{"installed.json", "installed.backup.json"} {
		data, err := readSlotFile(filepath.Join(u.dir, file))
		if err != nil || data.Sequence != s.Sequence || !bytes.Equal(data.Current, s.Current) ||
			!bytes.Equal(data.Healthy, s.Healthy) || !bytes.Equal(data.Previous, s.Previous) || !bytes.Equal(data.Failed, s.Failed) {
			return u.store(s)
		}
	}
	return nil
}

func (u *updater) remember(raw []byte, success bool) error {
	s := u.load()
	switch decide("event", flagValue(bytes.Equal(s.Current, raw)), flagValue(bytes.Equal(s.Previous, raw)), flagValue(success), flagValue(bytes.Equal(s.Healthy, raw))) {
	case 1, 3:
		s.Healthy = raw
	case 2:
		s.Failed = raw
		if bytes.Equal(s.Healthy, raw) {
			s.Healthy = nil
		}
	default:
		return nil
	}
	return u.store(s)
}

func (u *updater) confirmRunning() error {
	if err := u.reconcile(); err != nil {
		return err
	}
	s := u.load()
	for _, raw := range [][]byte{s.Current, s.Previous} {
		m := u.receipt(raw)
		if m.Version == version && runningFrom(m.path(u.dir)) && m.usable(u.dir) {
			return u.remember(raw, true)
		}
	}
	return nil
}

func (u *updater) saveCandidate(s slots, raw []byte, m release) error {
	old := u.receipt(s.Current)
	healthy, prev := u.receipt(s.Healthy), u.receipt(s.Previous)
	if !healthy.usable(u.dir) {
		healthy = release{}
	}
	if !prev.usable(u.dir) {
		prev = release{}
	}
	var retained []byte
	switch decide("retain", number(healthy.Version), number(prev.Version), number(u.receipt(s.Failed).Version), number(m.Version)) {
	case 1:
		retained = s.Healthy
	case 2:
		retained = s.Previous
	}
	next := slots{Current: raw, Previous: retained, Healthy: retained, Sequence: s.Sequence}
	if err := u.store(next); err != nil {
		return rejected
	}
	// Don't discard the active executable or a fallback selected by the policy.
	for _, stale := range []release{old, prev} {
		if stale.Version != "" && stale.Version != version && stale.path(u.dir) != m.path(u.dir) &&
			stale.path(u.dir) != u.receipt(retained).path(u.dir) && !runningFrom(stale.path(u.dir)) {
			os.Remove(stale.path(u.dir))
		}
	}
	return nil
}
