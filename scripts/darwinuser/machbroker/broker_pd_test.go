package main

import (
	"testing"
)

func TestPortDestroyedPreservesServiceAcrossRestarts(t *testing.T) {
	sock := start(t)
	lshost := connectFlags(t, sock, 1, helloForwards)
	cli := connect(t, sock, 2)
	job1 := connectFlags(t, sock, 10, helloForwards)

	pd := lshost.export()
	svc := lshost.export()
	if rc := cli.st(opAdopt, u64s(svc)); rc != kernSuccess {
		t.Fatalf("client adopt svc: %x", rc)
	}
	// Register backup port before handing svc receive right to job1.
	if rc := lshost.st(opPortDestroyed, u64s(svc, pd)); rc != kernSuccess {
		t.Fatalf("register port-destroyed: %x", rc)
	}
	j1q := job1.export()
	if rc := lshost.sendp(opSend, j1q, 0, "checkin-1", fright{svc, dispMoveReceive, 0}); rc != kernSuccess {
		t.Fatalf("checkin job1: %x", rc)
	}
	job1.expect(opDeliver, body("checkin-1"), "job1 receives service port")
	lshost.expect(opMoved, gidIs(svc), "lshost moved marker for job1")
	if rc := lshost.st(opFlushed, u64s(svc)); rc != kernSuccess {
		t.Fatalf("lshost flushed: %x", rc)
	}

	// Client sends to job1 while alive.
	if rc := cli.sendp(opSend, svc, dispCopySend, "msg-to-job1"); rc != kernSuccess {
		t.Fatalf("send to job1: %x", rc)
	}
	job1.expect(opDeliver, body("msg-to-job1"), "job1 receives live message")

	// Child job1 exits/crashes unexpectedly.
	job1.close()

	// Receive right returns to lshost via MACH_NOTIFY_PORT_DESTROYED on pd; client send right stays alive.
	pl := lshost.expect(opDeliver, func(p []byte) bool {
		if len(p) < 16+16+8+40 {
			return false
		}
		dest := le.Uint64(p[0:])
		nports := le.Uint32(p[8:])
		pgid := le.Uint64(p[16:])
		disp := le.Uint32(p[24:])
		hdr := p[16+16+8:]
		msgid := le.Uint32(hdr[20:])
		return dest == pd && nports == 1 && pgid == svc && disp == dispMoveReceive && msgid == notifyPortDestroyed
	}, "port-destroyed notification returning svc")
	if le.Uint32(pl[16+16+8:]) != (msghComplex | (dispMoveSendOnce << 8)) {
		t.Fatalf("unexpected notification msgh_bits: 0x%x", le.Uint32(pl[16+16+8:]))
	}
	cli.noEvent()

	// Client sends a message while the service is down; lshost owns svc again so the message is not dropped.
	if rc := cli.sendp(opSend, svc, dispCopySend, "msg-during-restart"); rc != kernSuccess {
		t.Fatalf("send during restart: %x", rc)
	}
	lshost.expect(opDeliver, body("msg-during-restart"), "lshost receives message queued during restart")

	// Restarted child job2 checks in and receives the SAME service gid.
	job2 := connectFlags(t, sock, 20, helloForwards)
	if rc := lshost.st(opPortDestroyed, u64s(svc, pd)); rc != kernSuccess {
		t.Fatalf("re-register port-destroyed for job2: %x", rc)
	}
	j2q := job2.export()
	if rc := lshost.sendp(opSend, j2q, 0, "checkin-2", fright{svc, dispMoveReceive, 0}); rc != kernSuccess {
		t.Fatalf("checkin job2: %x", rc)
	}
	job2.expect(opDeliver, body("checkin-2"), "job2 receives preserved service port")
	lshost.expect(opMoved, gidIs(svc), "lshost moved marker for job2")
	if rc := lshost.st(opFlushed, u64s(svc)); rc != kernSuccess {
		t.Fatalf("lshost flushed for job2: %x", rc)
	}

	// Client's original send right still reaches job2.
	if rc := cli.sendp(opSend, svc, dispCopySend, "msg-to-job2"); rc != kernSuccess {
		t.Fatalf("send to job2: %x", rc)
	}
	job2.expect(opDeliver, body("msg-to-job2"), "job2 receives message on preserved send right")
	cli.noEvent()
}

func TestPortDestroyedOnExplicitDestroy(t *testing.T) {
	sock := start(t)
	host := connectFlags(t, sock, 1, helloForwards)
	cli := connect(t, sock, 2)
	child := connectFlags(t, sock, 3, helloForwards)

	pd := host.export()
	svc := host.export()
	cli.st(opAdopt, u64s(svc))
	if rc := host.st(opPortDestroyed, u64s(svc, pd)); rc != kernSuccess {
		t.Fatalf("register pd: %x", rc)
	}
	cq := child.export()
	host.sendp(opSend, cq, 0, "hand", fright{svc, dispMoveReceive, 0})
	child.expect(opDeliver, body("hand"), "child gets svc")
	host.expect(opMoved, gidIs(svc), "moved")
	host.st(opFlushed, u64s(svc))

	// Explicit destroy returns svc to host backup port.
	if rc := child.st(opDestroy, u64s(svc)); rc != kernSuccess {
		t.Fatalf("child destroy: %x", rc)
	}
	host.expect(opDeliver, func(p []byte) bool {
		return len(p) >= 16+16+8+40 && le.Uint64(p[0:]) == pd && le.Uint64(p[16:]) == svc && le.Uint32(p[16+16+8+20:]) == notifyPortDestroyed
	}, "port-destroyed on explicit destroy")
	cli.noEvent()
}

func TestPortDestroyedValidationAndFallback(t *testing.T) {
	sock := start(t)
	host := connect(t, sock, 1)
	cli := connect(t, sock, 2)
	child := connect(t, sock, 3)

	pd := host.export()
	svc := host.export()
	cli.st(opAdopt, u64s(svc))

	// Non-owner rejected.
	if rc := cli.st(opPortDestroyed, u64s(svc, pd)); rc != kernInvalidRight {
		t.Fatalf("non-owner got %x, want %x", rc, kernInvalidRight)
	}
	// Self-backup rejected.
	if rc := host.st(opPortDestroyed, u64s(svc, svc)); rc != kernInvalidArgument {
		t.Fatalf("self-backup got %x, want %x", rc, kernInvalidArgument)
	}
	// Valid registration, then duplicate rejected.
	if rc := host.st(opPortDestroyed, u64s(svc, pd)); rc != kernSuccess {
		t.Fatalf("valid register got %x", rc)
	}
	if rc := host.st(opPortDestroyed, u64s(svc, pd)); rc != kernFailure {
		t.Fatalf("duplicate register got %x, want %x", rc, kernFailure)
	}
	// Clearing succeeds; destroy afterwards kills the port normally.
	if rc := host.st(opPortDestroyed, u64s(svc, 0)); rc != kernSuccess {
		t.Fatalf("clear got %x", rc)
	}
	if rc := host.st(opDestroy, u64s(svc)); rc != kernSuccess {
		t.Fatalf("destroy after clear got %x", rc)
	}
	cli.expect(opDead, gidIs(svc), "dead name after clear and destroy")

	// Backup owner exits before child exits: port dies cleanly.
	svc2 := host.export()
	cli.st(opAdopt, u64s(svc2))
	if rc := host.st(opPortDestroyed, u64s(svc2, pd)); rc != kernSuccess {
		t.Fatalf("register svc2 got %x", rc)
	}
	cq := child.export()
	host.sendp(opSend, cq, 0, "hand2", fright{svc2, dispMoveReceive, 0})
	child.expect(opDeliver, body("hand2"), "child gets svc2")
	host.close()
	child.st(opDestroy, u64s(svc2))
	cli.expect(opDead, gidIs(svc2), "dead name when backup owner is gone")
}
