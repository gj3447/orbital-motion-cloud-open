// SPDX-License-Identifier: Apache-2.0
// Connect updates have a dedicated signing key. The HOH client, session and
// worker protocol have no way to specify executable bytes, keys or locations.
package main

import (
	"archive/zip"
	"bytes"
	"context"
	"crypto/ed25519"
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"runtime"
	"strconv"
	"strings"
	"time"
)

const channelURL = "https://raw.githubusercontent.com/gj3447/orbital-motion-cloud-open/main/connect/channel.json"
const releases = "https://github.com/gj3447/orbital-motion-cloud-open/releases/download/connect-v"
const scope = "public-corpus-audit/v1"
const publicHex = "9d5934c1b869a2188a25bd595c87331bf86a96f9cab64321175119060d3512b7"
const platform = runtime.GOOS + "-" + runtime.GOARCH
const maxBinary = 32 << 20

var version = "0.2.2"
var versionPattern = regexp.MustCompile(`^(0|[1-9][0-9]{0,3})\.(0|[1-9][0-9]{0,3})\.(0|[1-9][0-9]{0,3})$`)
var rejected = errors.New("업데이트 검증에 실패했습니다. 기존 버전을 유지합니다.")
var offline = errors.New("업데이트 서버에 연결할 수 없습니다. 기존 버전을 유지합니다.")

func rank(v string) int64 {
	if !versionPattern.MatchString(v) {
		return -1
	}
	var n int64
	for _, part := range strings.Split(v, ".") {
		x, _ := strconv.Atoi(part)
		n = n*10000 + int64(x)
	}
	return n
}
func sum(data []byte) string       { return fmt.Sprintf("%x", sha256.Sum256(data)) }
func publicKey() ed25519.PublicKey { raw, _ := hex.DecodeString(publicHex); return raw }

type asset struct {
	Bytes      int64
	SHA256     string
	Executable string
}
type release struct {
	Schema, Version, Policy, Scope string
	Issued, Expires                int64
	Rollout                        int
	Assets                         map[string]asset
}
type envelope struct {
	Signed    json.RawMessage `json:"signed"`
	Signature []byte          `json:"signature"`
}

func verify(raw []byte, key ed25519.PublicKey, now time.Time) (release, error) {
	var e envelope
	var m release
	if len(raw) > 16384 || len(key) != ed25519.PublicKeySize || json.Unmarshal(raw, &e) != nil ||
		!ed25519.Verify(key, e.Signed, e.Signature) || json.Unmarshal(e.Signed, &m) != nil ||
		m.Schema != "omc-connect/1" || m.Policy != policy || m.Scope != scope || rank(m.Version) < 0 ||
		m.Rollout < 0 || m.Rollout > 100 || m.Issued <= 0 || m.Expires <= m.Issued || m.Expires-m.Issued > 180*86400 {
		return release{}, rejected
	}
	// Expiry gates new installs, not continued offline use of an installed version.
	if !now.IsZero() && (m.Issued > now.Unix()+300 || m.Expires <= now.Unix()) {
		return release{}, rejected
	}
	a := m.Assets[platform]
	if a.Bytes < 1 || a.Bytes > maxBinary || !word.MatchString(a.SHA256) || !word.MatchString(a.Executable) {
		return release{}, rejected
	}
	return m, nil
}
func assetName(osName, arch string) string {
	switch osName {
	case "windows":
		return "OMC-Connect-windows-" + arch + ".exe"
	case "darwin":
		return "OMC-Connect-macOS-" + arch + ".zip"
	default:
		return "OMC-Connect-linux-" + arch
	}
}

func allowedURL(u *url.URL) bool {
	if u.Scheme != "https" || u.User != nil || u.Port() != "" {
		return false
	}
	switch u.Hostname() {
	case "github.com", "raw.githubusercontent.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com":
		return true
	}
	return false
}
func fetch(ctx context.Context, address string, max int64) ([]byte, error) {
	client := http.Client{Timeout: 45 * time.Second, CheckRedirect: func(req *http.Request, via []*http.Request) error {
		if len(via) > 3 || !allowedURL(req.URL) {
			return rejected
		}
		return nil
	}}
	req, err := http.NewRequestWithContext(ctx, "GET", address, nil)
	if err != nil || !allowedURL(req.URL) {
		return nil, rejected
	}
	req.Header.Set("User-Agent", agent)
	req.Header.Set("Accept-Encoding", "identity")
	res, err := client.Do(req)
	if err != nil {
		return nil, offline
	}
	defer res.Body.Close()
	if res.StatusCode != 200 {
		return nil, offline
	}
	if res.ContentLength > max {
		return nil, rejected
	}
	data, err := io.ReadAll(io.LimitReader(res.Body, max+1))
	if err != nil || int64(len(data)) > max {
		return nil, rejected
	}
	return data, nil
}

func unpack(data []byte, a asset, mac bool) ([]byte, error) {
	if int64(len(data)) != a.Bytes || sum(data) != a.SHA256 {
		return nil, rejected
	}
	if mac {
		z, err := zip.NewReader(bytes.NewReader(data), int64(len(data)))
		if err != nil || len(z.File) != 2 {
			return nil, rejected
		}
		var binary []byte
		for _, f := range z.File {
			if !f.Mode().IsRegular() || f.UncompressedSize64 > maxBinary {
				return nil, rejected
			}
			switch f.Name {
			case "OMC Connect.app/Contents/Info.plist":
				continue
			case "OMC Connect.app/Contents/MacOS/omc-connect":
				if binary != nil {
					return nil, rejected
				}
				stream, err := f.Open()
				if err != nil {
					return nil, rejected
				}
				binary, err = io.ReadAll(io.LimitReader(stream, maxBinary+1))
				stream.Close()
				if err != nil {
					return nil, rejected
				}
			default:
				return nil, rejected
			}
		}
		data = binary
	}
	if len(data) == 0 || len(data) > maxBinary || sum(data) != a.Executable {
		return nil, rejected
	}
	return data, nil
}

type preferences struct {
	Automatic bool
	Bucket    int
}

func hasSettings(dir string) bool {
	_, err := os.Lstat(filepath.Join(dir, "updates.json"))
	return err == nil
}

func settings(dir string) (preferences, error) {
	var p preferences
	data, err := os.ReadFile(filepath.Join(dir, "updates.json"))
	if os.IsNotExist(err) {
		return p, nil
	}
	if err != nil {
		return preferences{}, err
	}
	var stored struct {
		Automatic *bool
		Bucket    *int
	}
	if json.Unmarshal(data, &stored) != nil || stored.Automatic == nil || stored.Bucket == nil || *stored.Bucket < 0 || *stored.Bucket >= 100 {
		return preferences{}, rejected
	}
	p = preferences{Automatic: *stored.Automatic, Bucket: *stored.Bucket}
	return p, nil
}

func saveSettings(dir string, enabled bool) (preferences, error) {
	// Only an explicit local choice can replace unreadable preferences.
	p, err := settings(dir)
	if err != nil && err != rejected {
		return p, err
	}
	file := filepath.Join(dir, "updates.json")
	if err == rejected || !hasSettings(dir) {
		b := make([]byte, 2)
		if _, err := rand.Read(b); err != nil {
			return p, err
		}
		p.Bucket = (int(b[0])*256 + int(b[1])) % 100
	}
	p.Automatic = enabled
	data, _ := json.Marshal(p)
	return p, writePrivate(file, data)
}

func (m release) path(dir string) string {
	name := "connect-" + m.Assets[platform].Executable
	if runtime.GOOS == "windows" {
		name += ".exe"
	}
	return filepath.Join(dir, name)
}

func (m release) usable(dir string) bool {
	path := m.path(dir)
	info, err := os.Lstat(path)
	if err != nil || !info.Mode().IsRegular() || info.Size() > maxBinary {
		return false
	}
	raw, err := os.ReadFile(path)
	return err == nil && sum(raw) == m.Assets[platform].Executable
}

func probe(path, v string) bool {
	ctx, cancel := context.WithTimeout(context.Background(), 8*time.Second)
	defer cancel()
	out, err := exec.CommandContext(ctx, path, "--self-check").Output()
	return err == nil && strings.TrimSpace(string(out)) == v+" "+platform+" "+policy+" "+scope
}

type updater struct {
	dir   string
	key   ed25519.PublicKey
	get   func(context.Context, string, int64) ([]byte, error)
	probe func(string, string) bool
}

func newUpdater(dir string) *updater { return &updater{dir, publicKey(), fetch, probe} }

func executable(path string) bool {
	info, err := os.Lstat(path)
	return err == nil && info.Mode().IsRegular() && (runtime.GOOS == "windows" || info.Mode().Perm()&0100 != 0)
}

func (u *updater) ready(ctx context.Context, m release, path string) bool {
	info, err := os.Lstat(path)
	if err != nil || !info.Mode().IsRegular() || info.Size() > maxBinary || ctx.Err() != nil {
		return false
	}
	raw, err := os.ReadFile(path)
	matches := err == nil && sum(raw) == m.Assets[platform].Executable
	execOK := executable(path)
	passed := matches && execOK && u.probe(path, m.Version)
	return decide("ready", flagValue(matches), flagValue(execOK), flagValue(passed), flagValue(ctx.Err() != nil)) == 1
}

// Set permissions before the file becomes visible at its final name. A crash
// can leave a temporary file but cannot expose a half-installed executable.
func (u *updater) stage(ctx context.Context, m release, data []byte) error {
	f, err := os.CreateTemp(u.dir, ".connect-stage-*.exe")
	if err != nil {
		return rejected
	}
	defer os.Remove(f.Name())
	if _, err = f.Write(data); err == nil {
		err = f.Chmod(0700)
	}
	if err == nil {
		err = f.Sync()
	}
	closed := f.Close()
	if err != nil || closed != nil || !u.ready(ctx, m, f.Name()) {
		return rejected
	}
	if err = os.Rename(f.Name(), m.path(u.dir)); err != nil {
		return rejected
	}
	return nil
}

func (u *updater) check(ctx context.Context, bucket int) (string, error) {
	raw, err := u.get(ctx, channelURL, 16384)
	if err != nil {
		return "", err
	}
	m, err := verify(raw, u.key, time.Now())
	if err != nil || bucket < 0 || bucket >= 100 {
		return "", rejected
	}
	if err := u.reconcile(); err != nil {
		return "", rejected
	}
	saved := u.load()
	old := u.receipt(saved.Current)
	failed := u.receipt(saved.Failed)
	a := m.Assets[platform]
	switch decide("offer", number(version), number(old.Version), number(m.Version),
		flagValue(a == old.Assets[platform]), number(failed.Version), uint64(bucket), uint64(m.Rollout)) {
	case 1:
		return "최신 버전입니다.", nil
	case 2:
		return "단계별 배포를 기다리고 있습니다.", nil
	case 3:
	case 4:
		return "시작에 실패한 버전입니다. 다음 수정판을 기다립니다.", nil
	default:
		return "", rejected
	}
	path := m.path(u.dir)
	switch decide("cache", flagValue(m.usable(u.dir)), flagValue(executable(path))) {
	case 1:
		data, err := u.get(ctx, releases+m.Version+"/"+assetName(runtime.GOOS, runtime.GOARCH), a.Bytes)
		if err != nil {
			return "", err
		}
		binary, err := unpack(data, a, runtime.GOOS == "darwin")
		if err != nil || ctx.Err() != nil {
			return "", rejected
		}
		if err := u.stage(ctx, m, binary); err != nil {
			return "", err
		}
	case 2:
		// Repair only authenticated bytes, by replacing rather than chmod'ing
		// an existing inode. No download is needed for a permissions-only fault.
		data, err := os.ReadFile(path)
		if err != nil || sum(data) != a.Executable || ctx.Err() != nil {
			return "", rejected
		}
		if err := u.stage(ctx, m, data); err != nil {
			return "", err
		}
	case 3:
	default:
		return "", rejected
	}
	if !u.ready(ctx, m, path) {
		return "", rejected
	}
	if err := u.saveCandidate(saved, raw, m); err != nil {
		return "", err
	}
	return "v" + m.Version + " 준비 완료 · 다음 실행에 적용", nil
}

// The real UI confirms itself. An in-process runner reports readiness directly.
func (u *updater) dispatch(run func(string) bool) (started, failed bool) {
	return u.dispatchWith(run, true)
}
func (u *updater) dispatchWith(run func(string) bool, confirmOnReturn bool) (started, failed bool) {
	s := u.load()
	if len(s.Current) == 0 {
		_, err := os.Lstat(filepath.Join(u.dir, "installed.json"))
		return false, !os.IsNotExist(err)
	}
	raw := s.candidates()
	var ranks [4]uint64
	for i, v := range raw {
		ranks[i] = number(u.receipt(v).Version)
	}
	var tried uint64
	for {
		pick := decide("launcher", number(version), ranks[0], ranks[1], ranks[2], ranks[3],
			number(u.receipt(s.Failed).Version), number(u.receipt(s.OtherFailed).Version), tried)
		if pick == 0 || pick > 4 {
			return false, failed || ranks[0] > number(version)
		}
		i := pick - 1
		failed = failed || i != 0
		tried |= 1 << i
		m := u.receipt(raw[i])
		if u.ready(context.Background(), m, m.path(u.dir)) {
			if run(m.path(u.dir)) {
				if confirmOnReturn {
					_ = u.remember(raw[i], true)
				}
				return true, failed
			}
			if err := u.remember(raw[i], false); err != nil {
				return false, true
			}
		}
		failed = true
	}
}
