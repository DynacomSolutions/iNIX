package main

import (
	"bufio"
	"bytes"
	"fmt"
	"net"
	"os"
	"path/filepath"
	"testing"
	"time"
)

type client struct {
	t   *testing.T
	req net.Conn
	ev  net.Conn
	id  uint32
}

func start(t *testing.T) string {
	t.Helper()
	// Unix-domain socket names are limited to 104 bytes on Darwin. Go's
	// t.TempDir includes the full test name, which makes the port-destroyed
	// cases exceed that limit on the CI scratch path. Keep the socket parent
	// independent of the test name while retaining automatic cleanup.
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
	go NewBroker().Serve(l)
	return sock
}

func connect(t *testing.T, sock string, pid uint32) *client {
	t.Helper()
	c := &client{t: t}
	var err error
	if c.req, err = net.Dial("unix", sock); err != nil {
		t.Fatal(err)
	}
	c.req.Write(frame(opHello, u32s(pid)))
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

func (c *client) close() { c.req.Close(); c.ev.Close() }

func (c *client) read(conn net.Conn) (uint32, []byte) {
	c.t.Helper()
	conn.SetReadDeadline(time.Now().Add(5 * time.Second))
	op, p, err := readFrame(conn)
	if err != nil {
		c.t.Fatal(err)
	}
	return op, p
}

func (c *client) call(op uint32, payload ...[]byte) []byte {
	c.t.Helper()
	c.req.Write(frame(op, payload...))
	rop, p := c.read(c.req)
	if rop != op {
		c.t.Fatalf("reply op %d to %d", rop, op)
	}
	return p
}

func (c *client) export() uint64 { return le.Uint64(c.call(opExport)[8:]) }

type right struct {
	gid  uint64
	disp uint32
}

func msg(dest uint64, body string, rights ...right) []byte {
	p := append(u64s(dest), u32s(uint32(len(rights)), 0)...)
	for _, r := range rights {
		p = append(p, u64s(r.gid)...)
		p = append(p, u32s(r.disp, 0)...)
	}
	return append(p, body...)
}

func (c *client) send(dest uint64, body string, rights ...right) uint32 {
	return le.Uint32(c.call(opSend, msg(dest, body, rights...)))
}

func (c *client) event() (uint32, []byte) { c.t.Helper(); return c.read(c.ev) }

func (c *client) noEvent() {
	c.t.Helper()
	c.ev.SetReadDeadline(time.Now().Add(200 * time.Millisecond))
	if _, _, err := readFrame(c.ev); err == nil {
		c.t.Fatal("unexpected event")
	}
}

func TestRouteAndReply(t *testing.T) {
	sock := start(t)
	srv, cli := connect(t, sock, 100), connect(t, sock, 101)
	svc := srv.export()
	if rc := le.Uint32(cli.call(opAdopt, u64s(svc))); rc != kernSuccess {
		t.Fatalf("adopt %x", rc)
	}
	reply := cli.export()
	if rc := cli.send(svc, "hello", right{reply, 21}); rc != kernSuccess {
		t.Fatalf("send %x", rc)
	}
	op, p := srv.event()
	if op != opDeliver || !bytes.Equal(p, msg(svc, "hello", right{reply, 21})) {
		t.Fatalf("deliver op %d %q", op, p)
	}
	if rc := srv.send(reply, "answer"); rc != kernSuccess {
		t.Fatalf("reply %x", rc)
	}
	if op, p := cli.event(); op != opDeliver || !bytes.HasSuffix(p, []byte("answer")) {
		t.Fatalf("reply deliver op %d %q", op, p)
	}
	srv.noEvent()
}

func TestOrderPerSender(t *testing.T) {
	sock := start(t)
	srv, cli := connect(t, sock, 1), connect(t, sock, 2)
	svc := srv.export()
	for i := 0; i < 200; i++ {
		if rc := cli.send(svc, string(rune('A'+i%26))); rc != kernSuccess {
			t.Fatal(rc)
		}
	}
	for i := 0; i < 200; i++ {
		_, p := srv.event()
		if p[len(p)-1] != byte('A'+i%26) {
			t.Fatalf("message %d out of order", i)
		}
	}
}

func TestUnknownAndBadRights(t *testing.T) {
	sock := start(t)
	a, b := connect(t, sock, 1), connect(t, sock, 2)
	if rc := a.send(999, "x"); rc != machSendInvalidDest {
		t.Fatalf("unknown dest %x", rc)
	}
	pa, pb := a.export(), b.export()
	if rc := a.send(pb, "x", right{77, 17}); rc != machSendInvalidRight {
		t.Fatalf("unknown carried gid %x", rc)
	}
	// only the owner may move a receive right
	if rc := a.send(pb, "x", right{pb, dispMoveReceive}); rc != machSendInvalidRight {
		t.Fatalf("foreign move-receive %x", rc)
	}
	if rc := le.Uint32(a.call(opDestroy, u64s(pb))); rc != machSendInvalidRight {
		t.Fatalf("foreign destroy %x", rc)
	}
	if rc := le.Uint32(b.call(opAdopt, u64s(12345))); rc != machSendInvalidDest {
		t.Fatalf("adopt unknown %x", rc)
	}
	_ = pa
	b.noEvent()
}

// A receive right carried by a message moves to the receiving task: later messages to that gid go there, and the old owner's
// disappearance no longer kills it.
func TestMoveReceive(t *testing.T) {
	sock := start(t)
	launchd, job, other := connect(t, sock, 1), connect(t, sock, 2), connect(t, sock, 3)
	checkin := job.export()
	svc := launchd.export()
	if rc := launchd.send(checkin, "checkin-reply", right{svc, dispMoveReceive}); rc != kernSuccess {
		t.Fatalf("move %x", rc)
	}
	job.event()
	if rc := other.send(svc, "request"); rc != kernSuccess {
		t.Fatalf("send after move %x", rc)
	}
	if _, p := job.event(); !bytes.HasSuffix(p, []byte("request")) {
		t.Fatalf("request went elsewhere: %q", p)
	}
	launchd.noEvent()
	launchd.close()
	time.Sleep(100 * time.Millisecond)
	if rc := other.send(svc, "still"); rc != kernSuccess {
		t.Fatalf("send after old owner left %x", rc)
	}
	job.event()
	// the old owner can no longer destroy or move it
	l2 := connect(t, sock, 4)
	if rc := le.Uint32(l2.call(opDestroy, u64s(svc))); rc != machSendInvalidRight {
		t.Fatalf("destroy by non-owner %x", rc)
	}
}

func TestDeadNameOnDestroyAndExit(t *testing.T) {
	sock := start(t)
	srv, cli := connect(t, sock, 1), connect(t, sock, 2)
	p1, p2 := srv.export(), srv.export()
	cli.call(opAdopt, u64s(p1))
	cli.call(opAdopt, u64s(p2))
	if rc := le.Uint32(srv.call(opDestroy, u64s(p1))); rc != kernSuccess {
		t.Fatalf("destroy %x", rc)
	}
	if op, p := cli.event(); op != opDead || le.Uint64(p) != p1 {
		t.Fatalf("dead op %d %x", op, p)
	}
	if rc := cli.send(p1, "x"); rc != machSendInvalidDest {
		t.Fatalf("send to destroyed %x", rc)
	}
	srv.close()
	if op, p := cli.event(); op != opDead || le.Uint64(p) != p2 {
		t.Fatalf("dead on exit op %d %x", op, p)
	}
	if rc := cli.send(p2, "x"); rc != machSendInvalidDest {
		t.Fatalf("send to exited %x", rc)
	}
}

func TestBadAttach(t *testing.T) {
	sock := start(t)
	a := connect(t, sock, 1)
	c, err := net.Dial("unix", sock)
	if err != nil {
		t.Fatal(err)
	}
	defer c.Close()
	c.Write(frame(opAttach, u32s(a.id), u64s(1)))
	c.SetReadDeadline(time.Now().Add(5 * time.Second))
	op, p, err := readFrame(c)
	if err != nil || op != opAttach || le.Uint32(p) != kernInvalidArgument {
		t.Fatalf("wrong cookie accepted: %v %d %x", err, op, p)
	}
}

func TestBatchedWriterAndBufferedReaderBurst(t *testing.T) {
	sock := start(t)
	srv, cli := connect(t, sock, 10), connect(t, sock, 11)
	svc := srv.export()

	const n = 500
	// Pipeline all SEND frames in one write to exercise the 32 KiB buffered reader
	// coalescing multiple frames per read and the batched writev event writer.
	var burst bytes.Buffer
	for i := 0; i < n; i++ {
		burst.Write(frame(opSend, msg(svc, fmt.Sprintf("msg-%04d", i))))
	}
	if _, err := cli.req.Write(burst.Bytes()); err != nil {
		t.Fatal(err)
	}

	reqR := bufio.NewReaderSize(cli.req, 32*1024)
	cli.req.SetReadDeadline(time.Now().Add(5 * time.Second))
	for i := 0; i < n; i++ {
		op, p, err := readFrame(reqR)
		if err != nil {
			t.Fatalf("reply %d: %v", i, err)
		}
		if op != opSend || len(p) != 4 || le.Uint32(p) != kernSuccess {
			t.Fatalf("reply %d: op=%d p=%x", i, op, p)
		}
	}

	evR := bufio.NewReaderSize(srv.ev, 32*1024)
	srv.ev.SetReadDeadline(time.Now().Add(5 * time.Second))
	for i := 0; i < n; i++ {
		op, p, err := readFrame(evR)
		if err != nil {
			t.Fatalf("event %d: %v", i, err)
		}
		want := fmt.Sprintf("msg-%04d", i)
		if op != opDeliver || !bytes.HasSuffix(p, []byte(want)) {
			t.Fatalf("event %d: op=%d got %q want suffix %q", i, op, p, want)
		}
	}
	srv.noEvent()
}
