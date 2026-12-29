//go:build ignore

// Build the standalone clients from this directory with: go run package.go NEW_OUTPUT_DIRECTORY
package main

import (
	"archive/zip"
	"crypto/sha256"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
)

func check(e error) {
	if e != nil {
		panic(e)
	}
}
func read(f string) []byte { data, e := os.ReadFile(f); check(e); return data }
func bundle(path string, binary []byte) {
	f, e := os.Create(path)
	check(e)
	z := zip.NewWriter(f)
	add := func(name string, mode os.FileMode, data []byte) {
		h := zip.FileHeader{Name: "OMC Connect.app/Contents/" + name, Method: zip.Deflate}
		h.SetMode(mode)
		w, e := z.CreateHeader(&h)
		check(e)
		_, e = w.Write(data)
		check(e)
	}
	add("Info.plist", 0644, read("Info.plist"))
	add("MacOS/omc-connect", 0755, binary)
	check(z.Close())
	check(f.Close())
}
func main() {
	if len(os.Args) != 2 {
		panic("expected a new directory")
	}
	// Regenerate before cross-compiling so the embedded policy cannot be stale.
	gen := exec.Command("go", "generate", ".")
	gen.Stdout = os.Stdout
	gen.Stderr = os.Stderr
	check(gen.Run())
	dest := os.Args[1]
	check(os.Mkdir(dest, 0755))
	var sums strings.Builder
	for _, target := range []string{"linux", "windows", "darwin"} {
		for _, arch := range []string{"amd64", "arm64"} {
			name := "OMC-Connect-" + target + "-" + arch
			ld := "-s -w"
			if target == "windows" {
				name += ".exe"
				ld += " -H=windowsgui"
			}
			out := filepath.Join(dest, name)
			c := exec.Command("go", "build", "-trimpath", "-buildvcs=false", "-ldflags", ld, "-o", out, ".")
			c.Env = append(os.Environ(), "GOOS="+target, "GOARCH="+arch, "CGO_ENABLED=0")
			c.Stdout = os.Stdout
			c.Stderr = os.Stderr
			check(c.Run())
			if target == "darwin" {
				name = "OMC-Connect-macOS-" + arch + ".zip"
				bundle(filepath.Join(dest, name), read(out))
				check(os.Remove(out))
			}
			fmt.Fprintf(&sums, "%x  %s\n", sha256.Sum256(read(filepath.Join(dest, name))), name)
			fmt.Println(name)
		}
	}
	check(os.WriteFile(filepath.Join(dest, "SHA256SUMS"), []byte(sums.String()), 0644))
}
