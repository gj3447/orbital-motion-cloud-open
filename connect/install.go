// SPDX-License-Identifier: Apache-2.0
package main

import (
	"bytes"
	_ "embed"
	"errors"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
)

func configDir() (string, error) {
	root, err := os.UserConfigDir()
	if err != nil {
		return "", err
	}
	path := filepath.Join(root, "OMC Connect")
	if err = os.MkdirAll(path, 0700); err != nil {
		return "", err
	}
	info, err := os.Lstat(path)
	if err != nil || !info.IsDir() || (runtime.GOOS != "windows" && info.Mode().Perm()&0077 != 0) {
		return "", errors.New("OMC Connect 전용 폴더 권한을 확인하세요.")
	}
	return path, nil
}

func writePrivate(path string, data []byte) error {
	f, err := os.CreateTemp(filepath.Dir(path), ".new-*")
	if err != nil {
		return err
	}
	defer os.Remove(f.Name())
	_, err = f.Write(data)
	if err == nil {
		err = f.Sync()
	}
	closeErr := f.Close()
	if err != nil {
		return err
	}
	if closeErr != nil {
		return closeErr
	}
	return os.Rename(f.Name(), path)
}

// Files are installed per user. Never replace an unrelated existing application.
func put(path string, data []byte, mode os.FileMode) error {
	if err := os.MkdirAll(filepath.Dir(path), 0700); err != nil {
		return err
	}
	if info, err := os.Lstat(path); err == nil {
		if !info.Mode().IsRegular() || info.Size() != int64(len(data)) {
			return os.ErrExist
		}
		old, err := os.ReadFile(path)
		if err == nil && bytes.Equal(data, old) {
			return nil
		}
		return os.ErrExist
	}
	f, err := os.OpenFile(path, os.O_CREATE|os.O_EXCL|os.O_WRONLY, mode)
	if err != nil {
		return err
	}
	_, err = io.Copy(f, bytes.NewReader(data))
	closeErr := f.Close()
	if err != nil || closeErr != nil {
		os.Remove(path)
		return errors.Join(err, closeErr)
	}
	return nil
}

//go:embed Info.plist
var infoPlist string

func installApp() error {
	home, err := os.UserHomeDir()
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
	bin, err := basePath()
	if err != nil {
		return err
	}
	switch runtime.GOOS {
	case "windows":
		return putOrUpgrade(bin, data, 0700, legacy[platform], firstLauncher[platform], secondLauncher[platform])
	case "darwin":
		dir := filepath.Join(home, "Applications", "OMC Connect.app", "Contents")
		if err := putOrUpgrade(bin, data, 0700, legacy[platform], firstLauncher[platform], secondLauncher[platform]); err != nil {
			return err
		}
		return putOrUpgrade(filepath.Join(dir, "Info.plist"), []byte(infoPlist), 0600, "cf2e47561965ee30d726844890a795716090ea8ef1c5fb217bf0b92e62505174", "8f11e03e465bdceccc5d0071f211389c7ca53dec422358ec2eca40c5a7ecaa9b", "190e7cc6dbf0b0eb2bfa69ee394e65cf2dd242857dd2c8bb1d687900e6671dcc")
	case "linux":
		if strings.ContainsAny(bin, "\n\r\u0060\u0024%\u0022\\") {
			return errors.New("unsupported home path")
		}
		if err := putOrUpgrade(bin, data, 0700, legacy[platform], firstLauncher[platform], secondLauncher[platform]); err != nil {
			return err
		}
		shortcut := "[Desktop Entry]\nType=Application\nName=OMC Connect\nExec=\"" + bin + "\"\nTerminal=false\nCategories=Network;\n"
		return put(filepath.Join(home, ".local", "share", "applications", "omc-connect.desktop"), []byte(shortcut), 0600)
	}
	return errors.New("unsupported OS")
}

func openBrowser(address string) error {
	var cmd *exec.Cmd
	switch runtime.GOOS {
	case "darwin":
		cmd = exec.Command("/usr/bin/open", address)
	case "windows":
		cmd = exec.Command(filepath.Join(os.Getenv("SystemRoot"), "System32", "rundll32.exe"), "url.dll,FileProtocolHandler", address)
	default:
		cmd = exec.Command("xdg-open", address)
	}
	if err := cmd.Start(); err != nil {
		return err
	}
	go cmd.Wait()
	return nil
}
