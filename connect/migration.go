// SPDX-License-Identifier: Apache-2.0
package main

import (
	"os"
	"path/filepath"
	"runtime"
	"time"
)

// Digests of the six original connect-v0.1.0 executables (macOS after extraction).
// v0.1.0 has no manifest reader. Upgrade only the known install, never a stranger's file.
var legacy = map[string]string{
	"linux-amd64":   "725e960e43cc3bfa2ae261d2ad5c4def0f6127e21b4bf791e2383dceefebbf5a",
	"linux-arm64":   "764b252f223aa51ea07863fe652dd79ea1778712aa5efd341cd8b0b66a03e3ba",
	"windows-amd64": "7d0240bf96ce35f75212e687dc6c783e1b93c2994a28f85de01deb7274345832",
	"windows-arm64": "b4e41e9cec262582b20e16e628fd23129015da0ad976457d7a93c2b646a20cea",
	"darwin-amd64":  "a2af8c159182e44751bb52be8638ae03e71e1cbecad12868ce2bdbafcde80f7f",
	"darwin-arm64":  "7171b71a8c853dee3c651527a4bd248c380f1e27375e98cce5de0040091a4262",
}

func putOrUpgrade(path string, data []byte, mode os.FileMode, prior string) error {
	info, err := os.Lstat(path)
	if os.IsNotExist(err) {
		return put(path, data, mode)
	}
	if err != nil || !info.Mode().IsRegular() || info.Size() > maxBinary {
		return os.ErrExist
	}
	old, err := os.ReadFile(path)
	if err != nil {
		return err
	}
	if sum(old) == sum(data) {
		return nil
	}
	if sum(old) != prior {
		return os.ErrExist
	}
	tmp, err := os.CreateTemp(filepath.Dir(path), ".connect-install-*")
	if err != nil {
		return err
	}
	defer os.Remove(tmp.Name())
	if _, err = tmp.Write(data); err == nil {
		err = tmp.Chmod(mode)
	}
	if err == nil {
		err = tmp.Sync()
	}
	closeErr := tmp.Close()
	if err != nil {
		return err
	}
	if closeErr != nil {
		return closeErr
	}
	return os.Rename(tmp.Name(), path)
}

func basePath() (string, error) {
	home, err := os.UserHomeDir()
	if err != nil {
		return "", err
	}
	switch runtime.GOOS {
	case "windows":
		root, err := os.UserConfigDir()
		if err != nil {
			return "", err
		}
		return filepath.Join(root, "Microsoft", "Windows", "Start Menu", "Programs", "OMC Connect.exe"), nil
	case "darwin":
		return filepath.Join(home, "Applications", "OMC Connect.app", "Contents", "MacOS", "omc-connect"), nil
	case "linux":
		return filepath.Join(home, ".local", "bin", "omc-connect"), nil
	}
	return "", os.ErrInvalid
}

func runningFrom(path string) bool {
	exe, err := os.Executable()
	if err != nil {
		return false
	}
	src, err := os.Stat(exe)
	if err != nil {
		return false
	}
	dst, err := os.Lstat(path)
	return err == nil && dst.Mode().IsRegular() && os.SameFile(src, dst)
}

// A signed secondary executable must never replace the fixed entry point.
func runningSlot(u *updater) bool {
	s, err := readSlots(u.dir)
	if err != nil {
		return false
	}
	for _, raw := range [][]byte{s.Current, s.Previous} {
		m, e := verify(raw, u.key, time.Time{})
		if e == nil && m.Version == version && runningFrom(m.path(u.dir)) && m.usable(u.dir) {
			return true
		}
	}
	return false
}
