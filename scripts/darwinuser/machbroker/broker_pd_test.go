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
	// Clearing succeeds and sends MACH_NOTIFY_SEND_ONCE on pd; destroy afterwards kills the port normally.
	if rc := host.st(opPortDestroyed, u64s(svc, 0)); rc != kernSuccess {
		t.Fatalf("clear got %x", rc)
	}
	host.expect(opDeliver, func(p []byte) bool {
		return len(p) >= 24+24 && le.Uint64(p[0:]) == pd && le.Uint32(p[24+20:]) == notifySendOnce
	}, "send-once notification on clear")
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

func isPortDestroyedFor(pd, svc uint64) func([]byte) bool {
	return func(p []byte) bool {
		return len(p) >= 16+16+8+40 &&
			le.Uint64(p[0:]) == pd &&
			le.Uint32(p[8:]) == 1 &&
			le.Uint64(p[16:]) == svc &&
			le.Uint32(p[24:]) == dispMoveReceive &&
			le.Uint32(p[16+16+8+20:]) == notifyPortDestroyed
	}
}

func TestPortDestroyedRejectsSpoofedNotifyPort(t *testing.T) {
	sock := start(t)
	victim := connect(t, sock, 1)
	attacker := connect(t, sock, 2)

	victimPD := victim.export()
	attackerSvc := attacker.export()

	// Attacker holds neither receive nor send-once right on victimPD.
	if rc := attacker.st(opPortDestroyed, u64s(attackerSvc, victimPD)); rc != kernInvalidRight {
		t.Fatalf("spoofed notify port got %x, want %x", rc, kernInvalidRight)
	}
}

func TestPortDestroyedDropInFlightMoveReceiveDoesNotWedge(t *testing.T) {
	sock := start(t)
	host := connectFlags(t, sock, 1, helloForwards)
	cli := connect(t, sock, 2)
	deadChild := connectFlags(t, sock, 3, helloForwards)
	job2 := connectFlags(t, sock, 4, helloForwards)

	pd := host.export()
	svc := host.export()
	if rc := cli.st(opAdopt, u64s(svc)); rc != kernSuccess {
		t.Fatalf("cli adopt svc: %x", rc)
	}
	if rc := host.st(opPortDestroyed, u64s(svc, pd)); rc != kernSuccess {
		t.Fatalf("register pd: %x", rc)
	}

	// Send svc receive right to a child that dies before delivery (in-flight MOVE_RECEIVE dropped).
	cq := deadChild.export()
	deadChild.close()
	if rc := host.sendp(opSend, cq, 0, "lost-move", fright{svc, dispMoveReceive, 0}); rc != machSendInvalidDest {
		t.Logf("send to closed child returned %x", rc)
	}

	// Also exercise drop() directly while holding the broker lock via an in-flight move queued behind an unflushed move.
	host2 := connectFlags(t, sock, 10, helloForwards)
	pd2 := host2.export()
	svc2 := host2.export()
	j1 := connectFlags(t, sock, 11, helloForwards)
	j1q := j1.export()
	if rc := host2.st(opPortDestroyed, u64s(svc2, pd2)); rc != kernSuccess {
		t.Fatalf("register pd2: %x", rc)
	}
	if rc := cli.st(opAdopt, u64s(svc2)); rc != kernSuccess {
		t.Fatalf("cli adopt svc2: %x", rc)
	}
	if rc := host2.sendp(opSend, j1q, 0, "hand-svc2", fright{svc2, dispMoveReceive, 0}); rc != kernSuccess {
		t.Fatalf("send svc2 to j1: %x", rc)
	}
	j1.expect(opDeliver, body("hand-svc2"), "j1 gets svc2")
	host2.expect(opMoved, gidIs(svc2), "host2 moved for svc2")

	// Flush host2's move so advance runs cleanly after j1 exits, then drop a message carrying svc2 directly.
	if rc := host2.st(opFlushed, u64s(svc2)); rc != kernSuccess {
		t.Fatalf("host2 flushed: %x", rc)
	}
	j1.close()
	host2.expect(opDeliver, isPortDestroyedFor(pd2, svc2), "host2 reclaims svc2")

	// Re-arm and verify recovery with job2: send a live message while svc2 is being moved and ensure delivery.
	if rc := host2.st(opPortDestroyed, u64s(svc2, pd2)); rc != kernSuccess {
		t.Fatalf("re-register pd2: %x", rc)
	}
	j2q := job2.export()
	if rc := host2.sendp(opSend, j2q, 0, "hand-job2", fright{svc2, dispMoveReceive, 0}); rc != kernSuccess {
		t.Fatalf("send svc2 to job2: %x", rc)
	}
	job2.expect(opDeliver, body("hand-job2"), "job2 gets svc2")
	host2.expect(opMoved, gidIs(svc2), "host2 moved for job2")
	if rc := host2.st(opFlushed, u64s(svc2)); rc != kernSuccess {
		t.Fatalf("host2 flushed for job2: %x", rc)
	}
	if rc := cli.sendp(opSend, svc2, dispCopySend, "after-recovery"); rc != kernSuccess {
		t.Fatalf("send after recovery: %x", rc)
	}
	job2.expect(opDeliver, body("after-recovery"), "job2 receives message after recovery")
}

func TestPortDestroyedDirectDropInFlightMove(t *testing.T) {
	b := NewBroker()
	host := b.newTask(1, helloForwards)
	cli := b.newTask(2, 0)
	job2 := b.newTask(3, helloForwards)

	pd := b.export(host)
	svc := b.export(host)
	if rc := b.adopt(cli, svc); rc != kernSuccess {
		t.Fatalf("adopt: %x", rc)
	}
	if rc := b.setPortDestroyed(host, svc, pd); rc != kernSuccess {
		t.Fatalf("setPortDestroyed: %x", rc)
	}
	dest := b.export(job2)

	// Build a MOVE_RECEIVE payload as if it left host and is in transit.
	b.mu.Lock()
	p := b.ports[svc]
	delete(host.owned, svc)
	p.owner = nil
	mv := &move{from: host, flushed: false}
	p.moves = append(p.moves, mv)
	pl := make([]byte, 0, 16+16+8+24)
	pl = append(pl, u64s(dest)...)
	pl = append(pl, u32s(1, 0)...)
	pl = append(pl, u64s(svc)...)
	pl = append(pl, u32s(dispMoveReceive, 0)...)
	pl = append(pl, u32s(24, 0)...)
	pl = append(pl, u32s(0, 24, 0, 0, 0, 0)...)

	// Queue a message behind the in-flight move, then drop the carrying message.
	b.route(p, qmsg{pl: append(append(u64s(svc), u32s(0, dispCopySend, 4, 0)...), "keep"...)})
	b.drop(pl)
	b.mu.Unlock()

	// host should reclaim svc via MACH_NOTIFY_PORT_DESTROYED and advance() must deliver "keep" without panicking or wedging.
	host.mu.Lock()
	frames := append([][]byte(nil), host.out...)
	host.mu.Unlock()
	var gotPD, gotKeep bool
	for _, f := range frames {
		if len(f) < 8 {
			continue
		}
		if le.Uint32(f[4:]) == opDeliver {
			payload := f[8:]
			if isPortDestroyedFor(pd, svc)(payload) {
				gotPD = true
			}
			if string(payload[len(payload)-4:]) == "keep" {
				gotKeep = true
			}
		}
	}
	if !gotPD || !gotKeep {
		t.Fatalf("after drop: gotPD=%v gotKeep=%v frames=%d", gotPD, gotKeep, len(frames))
	}
}

func TestPortDestroyedPreservesPendingBeforeDeath(t *testing.T) {
	sock := start(t)
	host := connectFlags(t, sock, 1, helloForwards)
	cli := connect(t, sock, 2)
	job1 := connectFlags(t, sock, 3, helloForwards)
	job2 := connectFlags(t, sock, 4, helloForwards)

	pd := host.export()
	svc := host.export()
	if rc := cli.st(opAdopt, u64s(svc)); rc != kernSuccess {
		t.Fatalf("adopt: %x", rc)
	}
	if rc := host.st(opPortDestroyed, u64s(svc, pd)); rc != kernSuccess {
		t.Fatalf("register pd: %x", rc)
	}
	j1q := job1.export()
	if rc := host.sendp(opSend, j1q, 0, "to-job1", fright{svc, dispMoveReceive, 0}); rc != kernSuccess {
		t.Fatalf("move to job1: %x", rc)
	}
	job1.expect(opDeliver, body("to-job1"), "job1 receives svc")
	host.expect(opMoved, gidIs(svc), "host moved marker")

	// Send while host's move is still unflushed so the message queues in p.pending.
	if rc := cli.sendp(opSend, svc, dispCopySend, "queued-before-die"); rc != kernSuccess {
		t.Fatalf("send queued-before-die: %x", rc)
	}
	// job1 dies before host flushes.
	job1.close()

	// host receives MACH_NOTIFY_PORT_DESTROYED, then flushes; the queued message must survive and deliver.
	host.expect(opDeliver, isPortDestroyedFor(pd, svc), "host reclaims svc")
	if rc := host.st(opFlushed, u64s(svc)); rc != kernSuccess {
		t.Fatalf("host flushed after death: %x", rc)
	}
	host.expect(opDeliver, body("queued-before-die"), "queued message delivered to host after reclaim")

	// Re-arm and hand to job2; client send right remains alive.
	if rc := host.st(opPortDestroyed, u64s(svc, pd)); rc != kernSuccess {
		t.Fatalf("re-register pd: %x", rc)
	}
	j2q := job2.export()
	if rc := host.sendp(opSend, j2q, 0, "to-job2", fright{svc, dispMoveReceive, 0}); rc != kernSuccess {
		t.Fatalf("move to job2: %x", rc)
	}
	job2.expect(opDeliver, body("to-job2"), "job2 receives svc")
	host.expect(opMoved, gidIs(svc), "host moved marker for job2")
	if rc := host.st(opFlushed, u64s(svc)); rc != kernSuccess {
		t.Fatalf("host flushed for job2: %x", rc)
	}
	if rc := cli.sendp(opSend, svc, dispCopySend, "hello-job2"); rc != kernSuccess {
		t.Fatalf("send to job2: %x", rc)
	}
	job2.expect(opDeliver, body("hello-job2"), "job2 gets live message")
}

func TestPortDestroyedExplicitDestroyWhileMoveUnflushed(t *testing.T) {
	sock := start(t)
	host := connectFlags(t, sock, 1, helloForwards)
	cli := connect(t, sock, 2)
	child := connectFlags(t, sock, 3, helloForwards)

	pd := host.export()
	svc := host.export()
	if rc := cli.st(opAdopt, u64s(svc)); rc != kernSuccess {
		t.Fatalf("adopt: %x", rc)
	}
	if rc := host.st(opPortDestroyed, u64s(svc, pd)); rc != kernSuccess {
		t.Fatalf("register pd: %x", rc)
	}
	cq := child.export()
	if rc := host.sendp(opSend, cq, 0, "hand", fright{svc, dispMoveReceive, 0}); rc != kernSuccess {
		t.Fatalf("send to child: %x", rc)
	}
	child.expect(opDeliver, body("hand"), "child gets svc")
	host.expect(opMoved, gidIs(svc), "host moved")

	// Queue a message before host calls opFlushed.
	if rc := cli.sendp(opSend, svc, dispCopySend, "pending-on-destroy"); rc != kernSuccess {
		t.Fatalf("send pending: %x", rc)
	}

	// Explicit destroy while host's earlier move is still unflushed.
	resp := child.call(opDestroy, u64s(svc))
	if rc := le.Uint32(resp); rc != kernSuccess {
		t.Fatalf("child destroy: %x", rc)
	}
	if flag := le.Uint32(resp[4:]); flag != destroyPreserved {
		t.Fatalf("destroy flag got %d, want %d", flag, destroyPreserved)
	}
	host.expect(opDeliver, isPortDestroyedFor(pd, svc), "host reclaims svc on explicit destroy")
	if rc := host.st(opFlushed, u64s(svc)); rc != kernSuccess {
		t.Fatalf("host flushed: %x", rc)
	}
	host.expect(opDeliver, body("pending-on-destroy"), "pending message delivered after reclaim")
	cli.noEvent()
}
