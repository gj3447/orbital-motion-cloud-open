// SPDX-License-Identifier: Apache-2.0
// The public worker accepts one data format. No commands, files or URLs from jobs.
package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"
	"unicode/utf8"
)

const origin = "https://metahumotonic.com"
const policy = "hoh-omc-browser/1"
const interval = 10 * time.Second
const lease = 45 * time.Second

var agent = "OMC-Connect/" + version + " (+https://github.com/gj3447/orbital-motion-cloud-open)"

var (
	word         = regexp.MustCompile("^[0-9a-f]{64}$")
	ticket       = regexp.MustCompile("^pf_[A-Za-z0-9_-]{43}$")
	jobID        = regexp.MustCompile("^browser-[0-9a-f]{32}$")
	incompatible = errors.New("서버의 참여 조건이나 응답이 달라 작업을 중단했습니다. 새 버전을 확인하세요.")
	expiredGuest = errors.New("앱의 세션이 만료됐습니다. 다시 참여해 주세요.")
	disconnected = errors.New("입운구에 연결하지 못했습니다. 인터넷 연결을 확인해 주세요.")
)

type identity struct {
	Token, CSRF, Session string
}

func (i identity) valid() bool {
	return ticket.MatchString(i.Token) && word.MatchString(i.CSRF) && word.MatchString(i.Session)
}

type remote struct {
	base, file string
	client     *http.Client
	id         identity
}

func newRemote(dir string) (*remote, error) {
	r := &remote{base: origin, file: filepath.Join(dir, "guest.json"),
		client: &http.Client{Timeout: 10 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}}
	info, err := os.Lstat(r.file)
	if os.IsNotExist(err) {
		return r, nil
	}
	if err != nil || !info.Mode().IsRegular() || info.Size() > 4096 {
		return r, errors.New("참여 파일의 종류 또는 크기를 확인해 주세요.")
	}
	data, err := os.ReadFile(r.file)
	if os.IsNotExist(err) {
		return r, nil
	}
	if err != nil || json.Unmarshal(data, &r.id) != nil || !r.id.valid() {
		r.id = identity{}
		return r, errors.New("저장된 참여 정보를 읽을 수 없습니다. guest.json을 확인하세요.")
	}
	return r, nil
}

// This client uses only its own guest session, never the user's web browser profile.
func (r *remote) post(ctx context.Context, path string, data, out any) (*http.Response, error) {
	body, err := json.Marshal(data)
	if err != nil {
		return nil, incompatible
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, r.base+"/api/program-feed/v1/"+path, bytes.NewReader(body))
	if err != nil {
		return nil, disconnected
	}
	req.Header.Set("User-Agent", agent)
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Origin", r.base)
	if r.id.valid() {
		req.AddCookie(&http.Cookie{Name: "mhb_program_feed", Value: r.id.Token})
		if path != "session" {
			req.Header.Set("X-CSRF-Token", r.id.CSRF)
			req.Header.Set("X-HOH-Session", r.id.Session)
		}
	}
	resp, err := r.client.Do(req)
	if err != nil {
		return nil, disconnected
	}
	defer resp.Body.Close()
	if resp.StatusCode == http.StatusUnauthorized {
		return nil, expiredGuest
	}
	if resp.StatusCode == 429 {
		return nil, errors.New("접속 한도에 도달했습니다. 잠시 후 다시 시도하세요.")
	}
	if resp.StatusCode != 200 {
		return nil, fmt.Errorf("서버가 요청을 받지 않았습니다 (HTTP %d). 잠시 후 다시 시도하세요.", resp.StatusCode)
	}
	const max = 512 << 10
	raw, err := io.ReadAll(io.LimitReader(resp.Body, max+1))
	if err != nil || len(raw) > max || !utf8.Valid(raw) || json.Unmarshal(raw, out) != nil {
		return nil, incompatible
	}
	return resp, nil
}

func (r *remote) enroll(ctx context.Context) error {
	var auth struct{ CSRFToken, SessionID string }
	resp, err := r.post(ctx, "session", struct{}{}, &auth)
	if err != nil {
		return err
	}
	next := identity{CSRF: auth.CSRFToken, Session: auth.SessionID}
	for _, c := range resp.Cookies() {
		if c.Name == "mhb_program_feed" && c.HttpOnly && c.Secure {
			next.Token = c.Value
		}
	}
	if !next.valid() {
		return incompatible
	}
	if r.id != next {
		raw, _ := json.Marshal(next)
		if err := writePrivate(r.file, raw); err != nil {
			return errors.New("이 컴퓨터에 참여 정보를 저장하지 못했습니다.")
		}
		r.id = next
	}
	return nil
}

type task struct {
	JobID, Template, Text, CorpusRevision, InputKey string
	ExpiresAt                                       int64
}
type limits struct {
	Workers, InputBytes, TaskTimeoutMs, MinimumIntervalMs, LeaseMs int
	GPU                                                            *bool
}
type reply struct {
	Schema, Policy, State, ResultAuthority, CorpusRevision string
	Active                                                 bool
	ExpiresAt, VerifiedAt                                  int64
	Accepted, VerifiedBytes                                int
	Task                                                   *task
	Limits                                                 limits
}

func (r *remote) call(ctx context.Context, action string, body any) (reply, error) {
	var v reply
	_, err := r.post(ctx, "omc/contribution", map[string]any{"action": action, "body": body}, &v)
	if err != nil {
		return v, err
	}
	l := v.Limits
	if v.Schema != "omc-browser-participation/1" || v.Policy != policy || l.Workers != 1 ||
		l.InputBytes != 65536 || l.TaskTimeoutMs != 5000 || l.MinimumIntervalMs != 10000 ||
		l.LeaseMs != int(lease.Milliseconds()) || l.GPU == nil || *l.GPU || v.Accepted < 0 || v.VerifiedBytes < 0 ||
		!word.MatchString(v.CorpusRevision) {
		return v, incompatible
	}
	now := time.Now().UnixMilli()
	if action == "stop" {
		if v.Active || v.State != "STOPPED" {
			return v, incompatible
		}
	} else if action != "status" && (!v.Active || v.ExpiresAt <= now || v.ExpiresAt > now+lease.Milliseconds()+1000) {
		return v, errors.New("참여 시간이 유효하지 않습니다. 컴퓨터 시계와 서버 연결을 확인하세요.")
	}
	return v, nil
}

func (r *remote) leave(ctx context.Context) error {
	if !r.id.valid() {
		return nil
	}
	if _, err := r.call(ctx, "stop", map[string]bool{"workerTerminated": true}); err != nil {
		if errors.Is(err, expiredGuest) {
			return r.clearGuest()
		}
		return err
	}
	var result struct{ SignedOut bool }
	if _, err := r.post(ctx, "auth/logout", struct{}{}, &result); err != nil {
		if errors.Is(err, expiredGuest) {
			return r.clearGuest()
		}
		return err
	}
	if !result.SignedOut {
		return incompatible
	}
	return r.clearGuest()
}

func (r *remote) clearGuest() error {
	if err := os.Remove(r.file); err != nil && !os.IsNotExist(err) {
		return errors.New("서버에서 탈퇴했습니다. 로컬 guest.json 삭제에 실패했습니다.")
	}
	r.id = identity{}
	return nil
}

type audit struct {
	SHA        string `json:"sha256"`
	Bytes      int    `json:"bytes"`
	Characters int    `json:"characters"`
	Lines      int    `json:"lines"`
}

func measure(s string) audit {
	return audit{fmt.Sprintf("%x", sha256.Sum256([]byte(s))), len(s), utf8.RuneCountInString(s), strings.Count(s, "\n") + 1}
}

func (r *remote) next(ctx context.Context) (reply, error) {
	v, err := r.call(ctx, "next", struct{}{})
	if err != nil {
		return v, err
	}
	t := v.Task
	if t == nil {
		if (v.State != "AVAILABLE" && v.State != "COOLDOWN") || v.ResultAuthority != "OWNER_REPORTED" || v.VerifiedAt != 0 {
			return v, incompatible
		}
		return v, nil
	}
	start := time.Now()
	if v.State != "WORK_ASSIGNED" || t.Template != "public-corpus-audit/v1" || !jobID.MatchString(t.JobID) ||
		!word.MatchString(t.InputKey) || v.CorpusRevision != t.CorpusRevision || t.ExpiresAt <= start.UnixMilli() ||
		t.ExpiresAt > v.ExpiresAt || len(t.Text) == 0 || len(t.Text) > 65536 {
		return v, incompatible
	}
	result := measure(t.Text)
	elapsed := time.Since(start)
	if elapsed >= 5*time.Second || time.Now().UnixMilli() >= t.ExpiresAt || ctx.Err() != nil {
		return v, disconnected
	}
	// Never allocate a replacement on an uncertain submission.
	ack, err := r.call(ctx, "result", map[string]any{"jobId": t.JobID, "result": result, "elapsedMs": elapsed.Milliseconds()})
	if err != nil {
		return ack, err
	}
	if ack.ResultAuthority != "OWNER_VERIFIED" || ack.State != "AVAILABLE" || ack.VerifiedAt <= 0 || ack.VerifiedAt > t.ExpiresAt || ack.CorpusRevision != v.CorpusRevision ||
		ack.Accepted != v.Accepted+1 || ack.VerifiedBytes != v.VerifiedBytes+result.Bytes {
		return ack, incompatible
	}
	return ack, nil
}
