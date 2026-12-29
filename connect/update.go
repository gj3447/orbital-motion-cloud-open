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

var version = "0.2.0"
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

type slots struct{ Current, Previous []byte }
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
	if err != nil || json.Unmarshal(data, &p) != nil || p.Bucket < 0 || p.Bucket >= 100 {
		return p, rejected
	}
	return p, nil
}

func saveSettings(dir string, enabled bool) (preferences, error) {
	p, err := settings(dir)
	if err != nil {
		return p, err
	}
	file := filepath.Join(dir, "updates.json")
	if _, err := os.Lstat(file); os.IsNotExist(err) {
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

func readSlots(dir string) (slots, error) {
	var s slots
	data, err := os.ReadFile(filepath.Join(dir, "installed.json"))
	if os.IsNotExist(err) {
		return s, nil
	}
	if err != nil || len(data) > 65536 || json.Unmarshal(data, &s) != nil {
		return slots{}, rejected
	}
	return s, nil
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

// A new slot becomes selectable only after the package and extracted executable
// both match the signed record and an isolated local startup check passes.
func (u *updater) check(ctx context.Context, bucket int) (string, error) {
	raw, err := u.get(ctx, channelURL, 16384)
	if err != nil {
		return "", err
	}
	m, err := verify(raw, u.key, time.Now())
	if err != nil {
		return "", err
	}
	saved, err := readSlots(u.dir)
	if err != nil {
		return "", err
	}
	old, oldErr := verify(saved.Current, u.key, time.Time{})
	if len(saved.Current) > 0 && oldErr != nil {
		return "", rejected
	}
	if rank(m.Version) < rank(version) || rank(m.Version) < rank(old.Version) {
		return "", rejected
	}
	if m.Version == version {
		return "최신 버전입니다.", nil
	}
	if bucket >= m.Rollout {
		return "단계별 배포를 기다리고 있습니다.", nil
	}
	if m.Version == old.Version {
		if m.Assets[platform] != old.Assets[platform] {
			return "", rejected
		}
		if m.usable(u.dir) {
			return "v" + m.Version + " 준비 완료 · 다음 실행에 적용", nil
		}
	}
	a := m.Assets[platform]
	data, err := u.get(ctx, releases+m.Version+"/"+assetName(runtime.GOOS, runtime.GOARCH), a.Bytes)
	if err != nil {
		return "", err
	}
	binary, err := unpack(data, a, runtime.GOOS == "darwin")
	if err != nil || ctx.Err() != nil {
		return "", rejected
	}
	path := m.path(u.dir)
	if !m.usable(u.dir) {
		if err := writePrivate(path, binary); err != nil {
			return "", rejected
		}
		if err := os.Chmod(path, 0700); err != nil {
			return "", rejected
		}
	}
	if !m.usable(u.dir) || !u.probe(path, m.Version) || ctx.Err() != nil {
		return "", rejected
	}
	next := slots{Current: raw, Previous: saved.Previous}
	if old.Version != m.Version && oldErr == nil && old.usable(u.dir) {
		next.Previous = saved.Current
	}
	encoded, _ := json.Marshal(next)
	if err := writePrivate(filepath.Join(u.dir, "installed.json"), encoded); err != nil {
		return "", rejected
	}
	// Only the application's obsolete signed copy may be removed.
	stale, e := verify(saved.Previous, u.key, time.Time{})
	if e == nil && stale.path(u.dir) != path && stale.path(u.dir) != old.path(u.dir) && !bytes.Equal(next.Previous, saved.Previous) && stale.Version != version {
		os.Remove(stale.path(u.dir))
	}
	return "v" + m.Version + " 준비 완료 · 다음 실행에 적용", nil
}

// The launcher never rewrites itself. A damaged or unstartable version falls
// back to the previous verified slot, then to the original installed binary.
func (u *updater) dispatch(run func(string) bool) (started, failed bool) {
	s, err := readSlots(u.dir)
	if err != nil {
		return false, true
	}
	for _, raw := range [][]byte{s.Current, s.Previous} {
		if len(raw) == 0 {
			continue
		}
		m, err := verify(raw, u.key, time.Time{})
		if err == nil && rank(m.Version) > rank(version) && m.usable(u.dir) && u.probe(m.path(u.dir), m.Version) && run(m.path(u.dir)) {
			return true, failed
		}
		failed = true
	}
	return false, failed
}
