package main

import (
	"net"
	"os"
	"path/filepath"
	"testing"
)

// 10.INIX-860: dxrun destroys a memory entry that left its maker once no other task holds a send right (NOSENDERS after ARM). The broker
// then drops the gid's record and its snapshot, though the receiver, a holder once, lives on (backboardd takes IOSurface entries for the
// whole session). An entry a task still holds keeps its snapshot after the owner destroys it (the maker died: memGet answers).
func TestMemEntryGoneOnNoSenders(t *testing.T) {
	// Darwin limits AF_UNIX names to 104 bytes. The CI scratch path plus the
	// test name can exceed that limit when t.TempDir is used directly.
	dir, err := os.MkdirTemp(os.TempDir(), "inix-mb-")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { os.RemoveAll(dir) })
	sock := filepath.Join(dir, "b.sock")
	l, err := net.Listen("unix", sock)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { l.Close() })
	b := NewBroker()
	go b.Serve(l)
	own, rcv := connect(t, sock, 1), connect(t, sock, 2)
	rq := rcv.export()
	if rc := own.st(opAdopt, u64s(rq)); rc != kernSuccess {
		t.Fatal(rc)
	}
	page := make([]byte, 16384)
	const n = 2000
	for i := 0; i < n; i++ {
		g := own.export()
		if rc := own.st(opMemPut, u64s(g), page); rc != kernSuccess {
			t.Fatalf("entry %d: memput %x", i, rc)
		}
		if rc := own.sendp(opSend, rq, 0, "entry", fright{g, dispMoveSend, 0}); rc != kernSuccess {
			t.Fatalf("entry %d: send %x", i, rc)
		}
		if r := own.call(opArm, u64s(g)); le.Uint32(r) != kernSuccess || le.Uint32(r[4:]) != 1 {
			t.Fatalf("entry %d: arm with the right in flight: %x", i, r)
		}
		rcv.expect(opDeliver, body("entry"), "entry")
		if rc := rcv.st(opMemGet, u64s(g)); rc != kernSuccess {
			t.Fatalf("entry %d: memget by the receiver %x", i, rc)
		}
		rcv.st(opRelease, u64s(g), u32s(1, 0))
		own.expect(opNoSenders, gidIs(g), "no-senders")
		if rc := own.st(opDestroy, u64s(g)); rc != kernSuccess {
			t.Fatalf("entry %d: destroy %x", i, rc)
		}
		if rc := rcv.st(opMemGet, u64s(g)); rc != kernInvalidRight {
			t.Fatalf("entry %d: memget after destroy %x, want the record gone", i, rc)
		}
	}
	rcv.noEvent()
	b.mu.Lock()
	ports, kept := len(b.ports), 0
	for _, p := range b.ports {
		kept += len(p.snapshot)
	}
	b.mu.Unlock()
	if ports != 1 || kept != 0 {
		t.Fatalf("after %d entries: %d port records, %d snapshot bytes; want 1 (the receiver's port) and 0", n, ports, kept)
	}
	// still held: the owner's destroy kills it, the holder still gets its bytes
	g := own.export()
	own.st(opMemPut, u64s(g), page)
	own.sendp(opSend, rq, 0, "held", fright{g, dispMoveSend, 0})
	rcv.expect(opDeliver, body("held"), "held entry")
	if rc := own.st(opDestroy, u64s(g)); rc != kernSuccess {
		t.Fatal(rc)
	}
	rcv.expect(opDead, gidIs(g), "dead name for the held entry")
	if rc := rcv.st(opMemGet, u64s(g)); rc != kernSuccess {
		t.Fatalf("memget of a held entry after destroy %x", rc)
	}
}
