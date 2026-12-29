// SPDX-License-Identifier: Apache-2.0
package main

import (
	"archive/zip"
	"bytes"
	"context"
	"crypto/ed25519"
	"crypto/rand"
	"encoding/json"
	"errors"
	"net/url"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
	"time"
)

func signed(t *testing.T, m release, key ed25519.PrivateKey) []byte {
	t.Helper()
	payload, e := json.Marshal(m)
	if e != nil {
		t.Fatal(e)
	}
	raw, e := json.Marshal(envelope{Signed: payload, Signature: ed25519.Sign(key, payload)})
	if e != nil {
		t.Fatal(e)
	}
	return raw
}

func example(v string, b []byte) release {
	now := time.Now().Unix()
	return release{Schema: "omc-connect/1", Version: v, Policy: policy, Scope: scope, Issued: now - 10, Expires: now + 3600, Rollout: 100,
		Assets: map[string]asset{platform: {int64(len(b)), sum(b), sum(b)}}}
}

func TestOnlyFreshSameScopeReleases(t *testing.T) {
	pub, key, _ := ed25519.GenerateKey(rand.Reader)
	m := example("0.10.0", []byte("data"))
	now := time.Now()
	data := signed(t, m, key)
	if _, err := verify(data, pub, now); err != nil {
		t.Fatal(err)
	}
	if rank("0.10.0") <= rank("0.9.8") {
		t.Fatal("lexical comparison")
	}
	bad := bytes.Replace(data, []byte("0.10.0"), []byte("0.11.0"), 1)
	if _, err := verify(bad, pub, now); err == nil {
		t.Fatal("accepted forged announcement")
	}
	if _, err := verify(data, publicKey(), now); err == nil {
		t.Fatal("wrong signer")
	}
	for _, change := range []func(*release){
		func(m *release) { m.Version = "../1.0.0" }, func(m *release) { m.Version = "1.0.01" },
		func(m *release) { m.Policy = "unrestricted" }, func(m *release) { m.Scope = "gpu" },
		func(m *release) { m.Expires = now.Unix() }, func(m *release) { m.Issued = now.Unix() + 350 },
		func(m *release) { m.Rollout = 101 }, func(m *release) { delete(m.Assets, platform) },
		func(m *release) { m.Assets[platform] = asset{maxBinary + 1, sum(nil), sum(nil)} },
	} {
		altered := example("0.10.0", []byte("data"))
		change(&altered)
		if _, err := verify(signed(t, altered, key), pub, now); err == nil {
			t.Fatalf("accepted %+v", altered)
		}
	}
	for _, addr := range []string{"http://github.com", "https://example.org", "https://github.com.evil.invalid", "https://github.com@evil.invalid", "https://github.com:443/x"} {
		u, _ := url.Parse(addr)
		if allowedURL(u) {
			t.Fatal(addr)
		}
	}
}

func TestUpgradeRollbackAndNoSessionLeak(t *testing.T) {
	pub, key, _ := ed25519.GenerateKey(rand.Reader)
	dir := t.TempDir()
	guest := filepath.Join(dir, "guest.json")
	if err := os.WriteFile(guest, []byte("unchanged"), 0600); err != nil {
		t.Fatal(err)
	}
	binary := []byte("first")
	m := example("1.0.1", binary)
	downloads := 0
	passes := true
	var downloadsBody []byte
	u := updater{dir, pub, func(_ context.Context, address string, max int64) ([]byte, error) {
		if address == channelURL {
			return signed(t, m, key), nil
		}
		if address != releases+m.Version+"/"+assetName(runtime.GOOS, runtime.GOARCH) {
			t.Fatal("untrusted URL")
		}
		downloads++
		if downloadsBody != nil {
			return downloadsBody, nil
		}
		return binary, nil
	}, func(string, string) bool { return passes }}
	ctx := context.Background()
	m.Rollout = 10
	if _, err := u.check(ctx, 10); err != nil || downloads != 0 {
		t.Fatal("rollout boundary", err)
	}
	downloadsBody = []byte("tampered")
	if _, err := u.check(ctx, 9); err == nil {
		t.Fatal("wrong download")
	}
	downloadsBody = nil
	passes = false
	if _, err := u.check(ctx, 9); err == nil {
		t.Fatal("failed health check")
	}
	if _, err := os.Stat(filepath.Join(dir, "installed.json")); !os.IsNotExist(err) {
		t.Fatal("published failed version")
	}
	passes = true
	if _, err := u.check(ctx, 9); err != nil {
		t.Fatal(err)
	}
	first := m.path(dir)
	if ok, _ := u.dispatch(func(path string) bool { return path == first }); !ok {
		t.Fatal("new executable not selected")
	}
	binary = []byte("second")
	m = example("1.0.2", binary)
	if _, err := u.check(ctx, 9); err != nil {
		t.Fatal(err)
	}
	second := m.path(dir)
	calls := 0
	ok, failed := u.dispatch(func(path string) bool { calls++; return path == first })
	if !ok || !failed || calls != 2 {
		t.Fatal("failed startup rollback")
	}
	if err := os.WriteFile(second, []byte("corrupt"), 0700); err != nil {
		t.Fatal(err)
	}
	ok, failed = u.dispatch(func(path string) bool {
		if path != first {
			t.Fatal("corrupt bytes executed")
		}
		return true
	})
	if !ok || !failed {
		t.Fatal("damaged version did not fall back")
	}
	for _, v := range []string{"1.0.1", "1.0.2"} {
		m = example(v, []byte("replaced"))
		if _, err := u.check(ctx, 1); err == nil {
			t.Fatal("rollback or republish accepted", v)
		}
	}
	if b, _ := os.ReadFile(guest); string(b) != "unchanged" {
		t.Fatal("guest data changed")
	}
}

func TestBoundedMacExtraction(t *testing.T) {
	for _, name := range []string{"OMC Connect.app/Contents/MacOS/omc-connect", "../tmp", "other.app/Contents/MacOS/omc-connect"} {
		buf := new(bytes.Buffer)
		z := zip.NewWriter(buf)
		z.Create("OMC Connect.app/Contents/Info.plist")
		w, _ := z.Create(name)
		w.Write([]byte("mac"))
		z.Close()
		a := asset{int64(buf.Len()), sum(buf.Bytes()), sum([]byte("mac"))}
		data, err := unpack(buf.Bytes(), a, true)
		if strings.HasPrefix(name, "OMC ") {
			if err != nil || string(data) != "mac" {
				t.Fatal(err)
			}
		} else if err == nil {
			t.Fatal("accepted unexpected path")
		}
	}
}

func TestOptOutAndMigration(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "app")
	original := []byte("original")
	if err := os.WriteFile(path, original, 0700); err != nil {
		t.Fatal(err)
	}
	if !errors.Is(putOrUpgrade(path, []byte("new"), 0700, ""), os.ErrExist) {
		t.Fatal("overwrote unknown binary")
	}
	if err := putOrUpgrade(path, []byte("new"), 0700, sum(original)); err != nil {
		t.Fatal(err)
	}
	if b, _ := os.ReadFile(path); string(b) != "new" {
		t.Fatal("migration")
	}
	p, err := saveSettings(dir, false)
	if err != nil {
		t.Fatal(err)
	}
	got, err := settings(dir)
	if err != nil || got.Automatic || p.Bucket != got.Bucket {
		t.Fatal("opt out lost")
	}
	r, _ := newRemote(dir)
	a := makeApp(r, newUpdater(dir), false)
	if a.state.Automatic || a.state.Checking {
		t.Fatal("opt-out ignored")
	}
}
