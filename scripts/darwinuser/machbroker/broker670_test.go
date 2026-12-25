package main

// Tests for what 10.INIX-670 added to the broker: the sender identity a receiver's audit trailer names (IDENTIFY, DELIVERFROM,
// FORWARDFROM) and the read-only snapshot a memory-entry port stands for (MEMPUT, MEMGET). All additive: a task that never
// says IDENTIFY sees exactly the INIX-659 events.

import (
	"bytes"
	"testing"
)

func from(pid, ver uint32, s string) func([]byte) bool {
	return func(p []byte) bool {
		return len(p) >= 8 && le.Uint32(p) == pid && le.Uint32(p[4:]) == ver && bytes.HasSuffix(p, []byte(s))
	}
}

// mach_msg_audit_trailer_t: the kernel stamps each message with the sender's audit token (pid at val[5], pidversion at val[7]).
// Across dxruns only the broker knows the sender, so it passes the identity a task named on to receivers that asked for it.
func TestIdentifyDeliverFrom(t *testing.T) {
	sock := start(t)
	a, b, c := connect(t, sock, 101), connect(t, sock, 102), connect(t, sock, 103)
	if rc := a.st(opIdentify, u32s(1, 4242, 0)); rc != kernSuccess {
		t.Fatal(rc)
	}
	if rc := b.st(opIdentify, u32s(102, 7, identifyFrom)); rc != kernSuccess {
		t.Fatal(rc)
	}
	pa, pb := a.export(), b.export()
	a.sendp(opSend, pb, dispMoveSend, "from-a")
	b.expect(opDeliverFrom, from(1, 4242, "from-a"), "identified sender")
	// a task that never identified is named by its HELLO pid
	c.sendp(opSend, pb, dispMoveSend, "from-c")
	b.expect(opDeliverFrom, from(103, 103, "from-c"), "unidentified sender")
	// a receiver that did not ask for identities gets the plain INIX-659 DELIVER
	b.sendp(opSend, pa, dispMoveSend, "from-b")
	a.expect(opDeliver, body("from-b"), "plain deliver")
}

// A message passed on after its receive right moved keeps its original sender (FORWARDFROM), as a kmsg queued on a port that moves
// keeps its trailer.
func TestForwardFrom(t *testing.T) {
	sock := start(t)
	a, b, c := connectFlags(t, sock, 1, helloForwards), connectFlags(t, sock, 2, helloForwards), connect(t, sock, 3)
	b.st(opIdentify, u32s(2, 2, identifyFrom))
	p, q := a.export(), b.export()
	if rc := a.sendp(opSend, q, dispMoveSend, "carry", fright{p, dispMoveReceive, 0}); rc != kernSuccess {
		t.Fatal(rc)
	}
	b.expect(opDeliverFrom, from(1, 1, "carry"), "carrying message")
	a.expect(opMoved, gidIs(p), "moved marker")
	if rc := a.call(opForwardFrom, u32s(55, 66), fmsg(p, 0, "queued-at-a")); le.Uint32(rc) != kernSuccess {
		t.Fatalf("forward-from: %x", rc)
	}
	b.expect(opDeliverFrom, from(55, 66, "queued-at-a"), "forwarded with the original sender")
	a.st(opFlushed, u64s(p))
	if rc := c.call(opForwardFrom, u32s(9, 9), fmsg(p, 0, "not-mine")); le.Uint32(rc) != machSendInvalidDest {
		t.Fatalf("forward-from without a move: %x", rc)
	}
}

// mach_make_memory_entry + mach_vm_map: the owner of a memory-entry port publishes a snapshot; a task that holds a right to the port
// reads it back to map a copy. Others are refused, and the snapshot outlives the owner (the VM object outlives its maker).
func TestMemPutGet(t *testing.T) {
	sock := start(t)
	own, holder, stranger := connect(t, sock, 1), connect(t, sock, 2), connect(t, sock, 3)
	p := own.export()
	if r := own.call(opMemGet, u64s(p)); le.Uint32(r) != kernInvalidArgument {
		t.Fatalf("get before put: %x", r)
	}
	if rc := holder.st(opMemPut, u64s(p), []byte("x")); rc != kernInvalidRight {
		t.Fatalf("put by a non-owner: %x", rc)
	}
	snap := bytes.Repeat([]byte("csstore!"), 1024)
	if rc := own.st(opMemPut, u64s(p), snap); rc != kernSuccess {
		t.Fatal(rc)
	}
	if r := stranger.call(opMemGet, u64s(p)); le.Uint32(r) != kernInvalidRight {
		t.Fatalf("get without a right: %x", r)
	}
	holder.st(opAdopt, u64s(p))
	get := func(c *client) []byte {
		t.Helper()
		r := c.call(opMemGet, u64s(p))
		if le.Uint32(r) != kernSuccess || le.Uint64(r[8:]) != uint64(len(snap)) {
			t.Fatalf("get: %x", r[:16])
		}
		return r[16:]
	}
	if !bytes.Equal(get(holder), snap) {
		t.Fatal("snapshot differs")
	}
	own.close()
	holder.expect(opDead, gidIs(p), "dead name")
	if !bytes.Equal(get(holder), snap) {
		t.Fatal("snapshot lost with its owner")
	}
}
