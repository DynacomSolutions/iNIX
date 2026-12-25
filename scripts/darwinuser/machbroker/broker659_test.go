package main

// Tests for what 10.INIX-659 added to the broker. Each one names the XNU behaviour it follows (osfmk/ipc in apple-oss-distributions/xnu):
// the broker is the only place where a right crosses from one dxrun to another, so it is where those rules have to hold across processes.

import (
	"bytes"
	"net"
	"testing"
)

func connectFlags(t *testing.T, sock string, pid, flags uint32) *client {
	t.Helper()
	c := &client{t: t}
	var err error
	if c.req, err = net.Dial("unix", sock); err != nil {
		t.Fatal(err)
	}
	c.req.Write(frame(opHello, u32s(pid, flags)))
	op, p := c.read(c.req)
	if op != opHello || le.Uint32(p) != kernSuccess {
		t.Fatalf("hello: op %d %x", op, p)
	}
	c.id = le.Uint32(p[4:])
	cookie := le.Uint64(p[8:])
	if c.ev, err = net.Dial("unix", sock); err != nil {
		t.Fatal(err)
	}
	c.ev.Write(frame(opAttach, u32s(c.id), u64s(cookie)))
	if op, p := c.read(c.ev); op != opAttach || le.Uint32(p) != kernSuccess {
		t.Fatalf("attach: op %d %x", op, p)
	}
	t.Cleanup(c.close)
	return c
}

type fright struct {
	gid         uint64
	disp, flags uint32
}

func fmsg(dest uint64, pad uint32, body string, rights ...fright) []byte {
	p := append(u64s(dest), u32s(uint32(len(rights)), pad)...)
	for _, r := range rights {
		p = append(p, u64s(r.gid)...)
		p = append(p, u32s(r.disp, r.flags)...)
	}
	return append(p, body...)
}

func (c *client) sendp(op uint32, dest uint64, pad uint32, body string, rights ...fright) uint32 {
	c.t.Helper()
	return le.Uint32(c.call(op, fmsg(dest, pad, body, rights...)))
}

func (c *client) st(op uint32, payload ...[]byte) uint32 {
	c.t.Helper()
	return le.Uint32(c.call(op, payload...))
}

func (c *client) expect(op uint32, check func([]byte) bool, what string) []byte {
	c.t.Helper()
	gop, p := c.event()
	if gop != op || (check != nil && !check(p)) {
		c.t.Fatalf("%s: got op %d %q", what, gop, p)
	}
	return p
}

func body(s string) func([]byte) bool {
	return func(p []byte) bool { return bytes.HasSuffix(p, []byte(s)) }
}
func gidIs(g uint64) func([]byte) bool {
	return func(p []byte) bool { return len(p) >= 8 && le.Uint64(p) == g }
}

// ipc_port_release_send: the no-senders notification is sent when ip_srights reaches 0, and mach_port_request_notification fires it at once
// when there are no send rights; a right in a message in flight still counts (it is in the kmsg), and so does a task that dies holding one
// until it is gone (ipc_space_terminate releases its rights).
func TestNoSenders(t *testing.T) {
	sock := start(t)
	own, a, b := connect(t, sock, 1), connect(t, sock, 2), connect(t, sock, 3)
	p := own.export()
	if st, n := own.call(opArm, u64s(p)), 0; le.Uint32(st) != kernSuccess || le.Uint32(st[4:]) != uint32(n) {
		t.Fatalf("arm with no senders: %x", st)
	}
	if rc := a.st(opAdopt, u64s(p)); rc != kernSuccess {
		t.Fatal(rc)
	}
	if r := own.call(opArm, u64s(p)); le.Uint32(r[4:]) != 1 {
		t.Fatalf("count after adopt: %x", r)
	}
	if rc := a.st(opArm, u64s(p)); rc != kernInvalidRight {
		t.Fatalf("arm by a non-owner: %x", rc)
	}
	// a passes its send right on to b: still one sender, nothing fires
	bq := b.export()
	if rc := a.sendp(opSend, bq, dispMoveSend, "carry", fright{p, dispMoveSend, 0}); rc != kernSuccess {
		t.Fatal(rc)
	}
	if rc := a.st(opRelease, u64s(p), u32s(1, 0)); rc != kernSuccess {
		t.Fatal(rc)
	}
	b.expect(opDeliver, body("carry"), "carried send right")
	own.noEvent()
	b.close()
	own.expect(opNoSenders, gidIs(p), "no-senders after the last holder died")
	// re-armed with a holder that releases
	a.st(opAdopt, u64s(p))
	if r := own.call(opArm, u64s(p)); le.Uint32(r[4:]) != 1 {
		t.Fatalf("count: %x", r)
	}
	a.st(opRelease, u64s(p), u32s(1, 0))
	own.expect(opNoSenders, gidIs(p), "no-senders after release")
	// the request is used up: another round trip does not fire again
	a.st(opAdopt, u64s(p))
	a.st(opRelease, u64s(p), u32s(1, 0))
	own.noEvent()
}

// A send-once right destroyed without being used sends its port MACH_NOTIFY_SEND_ONCE (ipc_right_dealloc / ipc_right_destroy ->
// ipc_notify_send_once), also when the task holding it dies; a send-once right used as a destination is consumed and sends nothing.
func TestSendOnceNotification(t *testing.T) {
	sock := start(t)
	own, a := connect(t, sock, 1), connect(t, sock, 2)
	p, aq := own.export(), a.export()
	give := func() {
		if rc := own.sendp(opSend, aq, 0, "so", fright{p, dispMoveSendOnce, 0}); rc != kernSuccess {
			t.Fatal(rc)
		}
		a.expect(opDeliver, body("so"), "send-once right")
	}
	note := func(pl []byte) bool { return bytes.Equal(pl, sendOnceNote(p)) }
	give()
	a.st(opRelease, u64s(p), u32s(0, 1))
	pl := own.expect(opDeliver, note, "send-once notification on release")
	if h := pl[16+8:]; le.Uint32(h) != 0x1200 || le.Uint32(h[4:]) != 24 || le.Uint32(h[20:]) != 71 {
		t.Fatalf("notification header %x", h)
	}
	give()
	if rc := a.sendp(opSend, p, dispMoveSendOnce, "reply"); rc != kernSuccess {
		t.Fatal(rc)
	}
	own.expect(opDeliver, body("reply"), "reply on the send-once right")
	give()
	a.close()
	own.expect(opDeliver, note, "send-once notification when the holder dies")
	own.noEvent()
}

// A moved receive right takes its queue with it (ipc_port_t is one object; messages queued before the move are received by the new owner
// first). The old owner forwards what it had, the broker holds what others send meanwhile, and releases it after MOVED/FLUSHED.
func TestMoveOrdering(t *testing.T) {
	sock := start(t)
	a, b, c := connectFlags(t, sock, 1, helloForwards), connectFlags(t, sock, 2, helloForwards), connect(t, sock, 3)
	p, q := a.export(), b.export()
	c.st(opAdopt, u64s(p))
	if rc := a.sendp(opSend, q, dispMoveSend, "carry", fright{p, dispMoveReceive, 0}); rc != kernSuccess {
		t.Fatal(rc)
	}
	b.expect(opDeliver, body("carry"), "carrying message")
	a.expect(opMoved, gidIs(p), "moved marker")
	if rc := c.sendp(opSend, p, dispMoveSend, "c1"); rc != kernSuccess {
		t.Fatal(rc)
	}
	b.noEvent()
	if rc := a.sendp(opForward, p, 0, "queued-at-a"); rc != kernSuccess {
		t.Fatal(rc)
	}
	b.expect(opDeliver, body("queued-at-a"), "forwarded message")
	b.noEvent()
	if rc := a.st(opFlushed, u64s(p)); rc != kernSuccess {
		t.Fatal(rc)
	}
	b.expect(opDeliver, body("c1"), "held message after flush")
	if rc := c.sendp(opSend, p, dispMoveSend, "c2"); rc != kernSuccess {
		t.Fatal(rc)
	}
	b.expect(opDeliver, body("c2"), "direct message after the move")
	if rc := a.sendp(opForward, p, 0, "late"); rc != machSendInvalidDest {
		t.Fatalf("forward after flush: %x", rc)
	}
}

// Two moves in a row: A -> B -> C. B is told MOVED only once A has flushed, so everything A forwarded to B is ahead of B's marker.
func TestMoveChain(t *testing.T) {
	sock := start(t)
	a, b, c, s := connectFlags(t, sock, 1, helloForwards), connectFlags(t, sock, 2, helloForwards), connectFlags(t, sock, 3, helloForwards), connect(t, sock, 4)
	p, qb, qc := a.export(), b.export(), c.export()
	s.st(opAdopt, u64s(p))
	a.sendp(opSend, qb, 0, "to-b", fright{p, dispMoveReceive, 0})
	b.expect(opDeliver, body("to-b"), "carry to b")
	a.expect(opMoved, gidIs(p), "a's marker")
	s.sendp(opSend, p, 0, "s1")
	b.sendp(opSend, qc, 0, "to-c", fright{p, dispMoveReceive, 0})
	c.expect(opDeliver, body("to-c"), "carry to c")
	b.noEvent()
	a.sendp(opForward, p, 0, "a1")
	b.expect(opDeliver, body("a1"), "a's forward reaches b")
	a.st(opFlushed, u64s(p))
	b.expect(opMoved, gidIs(p), "b's marker after a flushed")
	c.noEvent()
	b.sendp(opForward, p, padRaw, "a1")
	c.expect(opDeliver, body("a1"), "b passes a's message on")
	b.st(opFlushed, u64s(p))
	c.expect(opDeliver, body("s1"), "held message last")
	s.sendp(opSend, p, 0, "s2")
	c.expect(opDeliver, body("s2"), "direct after both moves")
}

// The carrying message itself waits behind a moving destination; the right it carries is in transit, and messages to it wait as well.
func TestMoveIntoMovingPort(t *testing.T) {
	sock := start(t)
	a, b, c := connectFlags(t, sock, 1, helloForwards), connectFlags(t, sock, 2, helloForwards), connect(t, sock, 3)
	q, r := b.export(), a.export()
	p := c.export()
	// q moves from b to a; until b flushes, messages to q wait
	b.sendp(opSend, r, 0, "q-to-a", fright{q, dispMoveReceive, 0})
	a.expect(opDeliver, body("q-to-a"), "q arrives at a")
	b.expect(opMoved, gidIs(q), "b's marker")
	c.st(opAdopt, u64s(p))
	c.sendp(opSend, q, 0, "p-in-q", fright{p, dispMoveReceive, 0})
	a.st(opAdopt, u64s(p))
	if rc := a.sendp(opSend, p, 0, "to-p"); rc != kernSuccess {
		t.Fatalf("send to a port in transit: %x", rc)
	}
	a.noEvent()
	b.st(opFlushed, u64s(q))
	a.expect(opDeliver, body("p-in-q"), "carrying message after flush")
	a.expect(opDeliver, body("to-p"), "message to the moved right after it")
}

// A task that dies before FLUSHED cannot forward any more: the held messages go on (ipc_space_terminate destroys only what it holds).
func TestMoveOldOwnerDies(t *testing.T) {
	sock := start(t)
	a, b, c := connectFlags(t, sock, 1, helloForwards), connect(t, sock, 2), connect(t, sock, 3)
	p, q := a.export(), b.export()
	c.st(opAdopt, u64s(p))
	a.sendp(opSend, q, 0, "carry", fright{p, dispMoveReceive, 0})
	b.expect(opDeliver, body("carry"), "carry")
	c.sendp(opSend, p, 0, "held")
	b.noEvent()
	a.close()
	b.expect(opDeliver, body("held"), "held message after the old owner died")
}

// A message that cannot be delivered is destroyed with the rights in it (ipc_kmsg_destroy): a receive right it carries dies, so the
// holders of that port get dead names.
func TestDropKillsCarriedReceive(t *testing.T) {
	sock := start(t)
	a, b, c := connectFlags(t, sock, 1, helloForwards), connect(t, sock, 2), connect(t, sock, 3)
	q, r := a.export(), b.export()
	p := c.export()
	b.st(opAdopt, u64s(p))
	a.sendp(opSend, r, 0, "q-to-b", fright{q, dispMoveReceive, 0})
	b.expect(opDeliver, body("q-to-b"), "q to b")
	a.expect(opMoved, gidIs(q), "marker")
	c.st(opAdopt, u64s(q))
	c.sendp(opSend, q, 0, "p-in-q", fright{p, dispMoveReceive, 0})
	b.st(opDestroy, u64s(q))
	b.expect(opDead, gidIs(p), "p died with the message that carried it")
	c.expect(opDead, gidIs(q), "q dead")
}

// A gift keeps the count up between the parent letting go and the child adopting (posix_spawn copies the port into the new task before
// the parent can release its own right).
func TestGiftAdopt(t *testing.T) {
	sock := start(t)
	own, parent := connect(t, sock, 1), connect(t, sock, 2)
	p := own.export()
	parent.st(opAdopt, u64s(p))
	if rc := parent.st(opGift, u64s(p)); rc != kernSuccess {
		t.Fatal(rc)
	}
	parent.st(opRelease, u64s(p), u32s(1, 0))
	if r := own.call(opArm, u64s(p)); le.Uint32(r[4:]) != 1 {
		t.Fatalf("gift not counted: %x", r)
	}
	child := connect(t, sock, 3)
	child.st(opAdopt, u64s(p))
	own.noEvent()
	child.st(opRelease, u64s(p), u32s(1, 0))
	own.expect(opNoSenders, gidIs(p), "no-senders after the child released")
	stranger := connect(t, sock, 4)
	if rc := stranger.st(opGift, u64s(p)); rc != machSendInvalidRight {
		t.Fatalf("gift without a right: %x", rc)
	}
}

// A message passed on unread (padRaw) moves the sender's counted rights with it.
func TestForwardRawAccounting(t *testing.T) {
	sock := start(t)
	a, b, own := connectFlags(t, sock, 1, helloForwards), connect(t, sock, 2), connect(t, sock, 3)
	p, q := a.export(), b.export()
	x := own.export()
	// a message with a send right to x is waiting at a when a moves p away
	own.sendp(opSend, p, 0, "x-right", fright{x, dispMakeSend, 0})
	a.expect(opDeliver, body("x-right"), "x right at a")
	a.sendp(opSend, q, 0, "carry", fright{p, dispMoveReceive, 0})
	b.expect(opDeliver, body("carry"), "carry")
	a.expect(opMoved, gidIs(p), "marker")
	a.sendp(opForward, p, padRaw, "x-right", fright{x, dispMoveSend, 0})
	b.expect(opDeliver, body("x-right"), "raw forward")
	a.st(opFlushed, u64s(p))
	if r := own.call(opArm, u64s(x)); le.Uint32(r[4:]) != 1 {
		t.Fatalf("x senders: %x", r)
	}
}
