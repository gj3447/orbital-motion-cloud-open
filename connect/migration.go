// SPDX-License-Identifier: Apache-2.0
package main

import (
	"os"
	"path/filepath"
	"runtime"
	"slices"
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

func putOrUpgrade(path string, data []byte, mode os.FileMode, prior ...string) error {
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
	if !slices.Contains(prior, sum(old)) {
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

// Slot identity requires a signed receipt, matching bytes and the running executable.
func runningSlot(u *updater) bool {
	s := u.load()
	for _, raw := range s.candidates() {
		m, e := verify(raw, u.key, time.Time{})
		if e == nil && m.Version == version && runningFrom(m.path(u.dir)) && m.usable(u.dir) {
			return true
		}
	}
	return false
}

// The first auto-updater (0.2.0) is itself the launcher. A signed, running
// successor needs to retire that specific launcher, or its old fallback policy
// would keep intercepting all later launches. These are executable hashes,
// not archive hashes. No other installed software is replaced.
var firstLauncher = map[string]string{
	"linux-amd64":   "ffe0d836585857043d894b597b863acb4c99b375e13a3d93819087a2b3c42acb",
	"linux-arm64":   "cd6902e011a6f50453b1a0596a5cfe9da5dd2342aa269304f262ed615a19fc5c",
	"windows-amd64": "83e544989a647e475c402ac213fcfeb9ca99573420cda77404faebaf58ec7af5",
	"windows-arm64": "b373d1739fa5c3b4c4deaf09294c9e765d8340ccf69d83249c3ba16b13ebe503",
	"darwin-amd64":  "eff2c08da6e0c12ada8f2dc6e208af61f2563e27dc97ee2cf6ff6ef7f7f0f4c7",
	"darwin-arm64":  "fe3b2f839af19fb47a12b54878a4960e7165e4e4fb344cffde1b8dcf63ac4c4c",
}

// 0.2.1 also owns its bootstrap path. Upgrade only the published,
// architecture-specific bytes after a signed successor has actually started.
var secondLauncher = map[string]string{
	"linux-amd64":   "0a478e21d019e4f0c0c6f5484957d1e60dda87c105b94ab797522d56717df975",
	"linux-arm64":   "e626bbf526a59dbe414ca48bf5e55d560f1f49e579d48f3864720cb67a77d0ae",
	"windows-amd64": "3badd3079c58801e2ab9f971317b0e77c9c1c5b9e2dff4766e9474ccf5ebf93f",
	"windows-arm64": "d7d89b3bd359b9645bcbc5957741c722f64307a366692b5ab56e077952267c1a",
	"darwin-amd64":  "11691b70460b9b25898ac40e9585226605d32a51f44bbf7f0b1b1acdaded344e",
	"darwin-arm64":  "09146a09c7fa728526c41720c1ac2781a00415d8cc6cb30f8a4772c76b97b232",
}

func needsLauncherRepair(u *updater) bool {
	path, err := basePath()
	if err != nil || runningFrom(path) {
		return false
	}
	fi, err := os.Lstat(path)
	if err != nil || !fi.Mode().IsRegular() || fi.Size() > maxBinary {
		return false
	}
	data, err := os.ReadFile(path)
	return err == nil && (sum(data) == firstLauncher[platform] || sum(data) == secondLauncher[platform]) && runningSlot(u)
}

func repairLauncher(u *updater) error {
	if !needsLauncherRepair(u) {
		return nil
	}
	path, err := basePath()
	if err != nil {
		return err
	}
	exe, err := os.Executable()
	if err != nil {
		return err
	}
	data, err := os.ReadFile(exe)
	if err != nil {
		return err
	}
	s := u.load()
	good := u.receipt(s.Healthy)
	if good.Version != version || good.Assets[platform].Executable != sum(data) {
		return rejected
	}
	if err = putOrUpgrade(path, data, 0700, firstLauncher[platform], secondLauncher[platform]); err != nil {
		return err
	}
	if runtime.GOOS == "darwin" {
		return putOrUpgrade(filepath.Join(filepath.Dir(filepath.Dir(path)), "Info.plist"), []byte(infoPlist), 0600,
			"8f11e03e465bdceccc5d0071f211389c7ca53dec422358ec2eca40c5a7ecaa9b", "190e7cc6dbf0b0eb2bfa69ee394e65cf2dd242857dd2c8bb1d687900e6671dcc")
	}
	return nil
}

// Windows holds the old executable open until its child exits. A bounded
// handoff after shutdown retries the same fixed path and verified identity.
func finishRepair(u *updater) error {
	if runtime.GOOS != "windows" {
		return rejected
	}
	for i := 0; i < 40; i++ {
		time.Sleep(250 * time.Millisecond)
		owner, err := lock(filepath.Join(u.dir, "app.lock"))
		if err != nil {
			continue
		}
		err = repairLauncher(u)
		owner.Close()
		if err == nil {
			return nil
		}
	}
	return rejected
}
