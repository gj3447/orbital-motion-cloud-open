// SPDX-License-Identifier: Apache-2.0
package main

import (
	"context"
	_ "embed"
	"sync"

	"github.com/tetratelabs/wazero"
	"github.com/tetratelabs/wazero/api"
)

//go:generate bash recovery/build.sh
//go:embed recovery/policy.wasm
var policyWasm []byte

// The only module comes from this executable. It has no imports, filesystem,
// WASI or network. The lock also protects concurrent UI and updater calls.
var policyMu sync.Mutex
var policyModule api.Module

func flagValue(b bool) uint64 {
	if b {
		return 1
	}
	return 0
}

func decide(name string, args ...uint64) uint64 {
	policyMu.Lock()
	defer policyMu.Unlock()
	ctx := context.Background()
	if policyModule == nil {
		vm := wazero.NewRuntimeWithConfig(ctx, wazero.NewRuntimeConfigInterpreter().WithMemoryLimitPages(32))
		module, err := vm.Instantiate(ctx, policyWasm)
		if err != nil {
			vm.Close(ctx)
			return 0
		}
		policyModule = module
	}
	f := policyModule.ExportedFunction(name)
	if f == nil {
		return 0
	}
	out, err := f.Call(ctx, args...)
	if err != nil || len(out) != 1 {
		return 0
	}
	return out[0]
}
