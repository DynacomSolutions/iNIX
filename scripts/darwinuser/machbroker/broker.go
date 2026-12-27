// Package main is machbroker (10.INIX-622, 10.INIX-659): the Mach IPC broker that lets the dxrun processes of one simulator pass messages and
// port rights to each other. Each dxrun keeps its own port name space (scripts/darwinuser/dxrun/mach.c); a port becomes global, with a broker id
// (gid), the first time one of its rights leaves its process. The broker knows which task holds the receive right of each gid, routes messages
// to that task, moves the receive right when a message carries it, counts the send and send-once rights other tasks hold, and tells the
// holders of a gid when its receive right goes away (dead name).
//
// Wire format, little endian, over a Unix stream socket: frames of u32 length (of what follows), u32 op, payload. A task opens two
// connections: the request connection (HELLO, then requests, each answered by one frame that starts with a u32 status) and the event
// connection (ATTACH, then DELIVER, DEAD, MOVED and NOSENDERS frames pushed by the broker, in order). The protocol is documented in
// docs/research/inix-622-simulator-services.md and docs/research/inix-659-broker-completeness.md; dxrun's side is the "cross-process ports"
// section of mach.c. Everything 10.INIX-659 added is optional for a client: a task that never sends the new requests and does not set the
// forwarding flag in HELLO sees the 10.INIX-622 protocol unchanged.
package main

import (
	"bufio"
	"crypto/rand"
	"encoding/binary"
	"errors"
	"fmt"
	"io"
	"net"
	"sync"
)

const (
	opHello   = 1
	opAttach  = 2
	opExport  = 3
	opAdopt   = 4
	opSend    = 5
	opDestroy = 6
	// 10.INIX-659
	opRelease = 7  // u64 gid, u32 send rights, u32 send-once rights: the task no longer holds them
	opArm     = 8  // u64 gid: owner asks for NOSENDERS when no other task holds a send right; answers status, u32 count now
	opForward = 9  // like SEND, from a task that moved the receive right away: goes to where the right went, ahead of newer messages
	opFlushed = 10 // u64 gid: the old owner has forwarded everything it had for a receive right it moved (answer to MOVED)
	opGift    = 11 // u64 gid: a send right held for a child that will ADOPT it (posix_spawn, fork, exec)

	// 10.INIX-670, additions only: a task that never sends these sees the broker exactly as before
	opIdentify    = 12 // u32 pid, u32 pidversion, u32 flags: the audit identity the task's messages carry; identifyFrom asks for DELIVERFROM
	opForwardFrom = 13 // u32 pid, u32 pidversion, then a FORWARD payload: a forward that keeps the original sender's identity
	opMemPut      = 14 // u64 gid, then bytes: the read-only snapshot a memory-entry port the task owns stands for
	opMemGet      = 15 // u64 gid: answers status, u32 0, u64 size, then the snapshot bytes
	// mo-76p7c2: MACH_NOTIFY_PORT_DESTROYED backup receive-right return
	opPortDestroyed = 16 // u64 gid, u64 notify_gid (0 clears): owner registers a backup port to receive gid's receive right on destroy/exit
	opDeliverFrom   = 68 // u32 pid, u32 pidversion, then a DELIVER payload: pushed instead of DELIVER to a task that asked (identifyFrom)

	destroyPreserved = 1 // reply flag on opDestroy when receive right returned to backup port (mo-76p7c2)

	opDeliver   = 64
	opDead      = 65
	opMoved     = 66 // u64 gid: pushed to the old owner after the last message it will get for a receive right it moved
	opNoSenders = 67 // u64 gid: pushed to the owner when the remote send-right count of an armed gid reaches 0

	identifyFrom = 1 // IDENTIFY flag (10.INIX-670): push DELIVERFROM, with the sender's identity, instead of DELIVER

	helloForwards = 1     // HELLO flag: the task forwards (opForward) and answers MOVED with FLUSHED
	padRaw        = 0x100 // FORWARD header pad flag: the payload is a DELIVER the task got and passes on unread

	kernSuccess          = 0
	kernInvalidArgument  = 4
	kernFailure          = 5
	kernInvalidRight     = 17
	machSendInvalidDest  = 0x10000003
	machSendInvalidRight = 0x1000000a

	dispMoveReceive  = 16
	dispMoveSend     = 17
	dispMoveSendOnce = 18
	dispCopySend     = 19
	dispMakeSend     = 20
	dispMakeSendOnce = 21

	msghComplex         = 0x80000000
	notifyPortDestroyed = 69 // MACH_NOTIFY_PORT_DESTROYED
	notifySendOnce      = 71 // MACH_NOTIFY_SEND_ONCE
	maxFrame            = 64 << 20
)

var le = binary.LittleEndian

// move is one transfer of a receive right: from the task that sent it, to the task that got the message carrying it (nil while that
// message waits). Until it is flushed (the old owner forwarded what it held, or died) and delivered, messages sent to the port wait.
type move struct {
	from, to *task
	flushed  bool
	fwd      []qmsg // forwards that arrived before the carrying message was delivered
}

type port struct {
	gid     uint64
	owner   *task // nil while the receive right is in transit, or dead
	dead    bool
	holders map[*task]bool // tasks to tell when it dies

	sends, sos map[*task]uint32 // send and send-once rights other tasks hold (the owner's own are not counted)
	transit    uint32           // send rights inside messages not yet delivered
	gifts      uint32           // send rights held for a child
	armed      bool             // the owner wants NOSENDERS
	pdDest     *port            // mo-76p7c2: backup port for MACH_NOTIFY_PORT_DESTROYED (nil if none)
	moves      []*move
	pending    []qmsg // messages to this port that wait for its moves
	snapshot   []byte // 10.INIX-670: a memory entry's bytes (MEMPUT), kept while any task still names the port
}

// ident is the audit identity of a message's sender (10.INIX-670): the pid and pidversion its receiver's trailer names. A zero ident is the
// kernel (a notification).
type ident struct{ pid, ver uint32 }

// qmsg is a message the broker holds: a SEND payload and who sent it.
type qmsg struct {
	pl   []byte
	from ident
}

type task struct {
	id       uint32
	pid      uint32
	cookie   uint64
	forwards bool
	id670    ident // the identity its messages carry (IDENTIFY; its HELLO pid until then)
	wantFrom bool  // push DELIVERFROM, with the sender's identity, instead of DELIVER
	gone     bool  // set under Broker.mu when the request connection closes
	b        *Broker

	mu      sync.Mutex
	cond    *sync.Cond
	out     [][]byte // event frames not yet written
	ev      net.Conn
	closed  bool
	owned   map[uint64]*port
	holding map[uint64]*port
}

// Broker routes messages between the tasks of one simulator. Every event is pushed with mu held, so the order of a task's events is the
// order in which the broker decided them.
type Broker struct {
	mu      sync.Mutex
	nextGID uint64
	nextID  uint32
	tasks   map[uint32]*task
	ports   map[uint64]*port
	Logf    func(format string, a ...any)
}

func NewBroker() *Broker {
	return &Broker{nextGID: 1, nextID: 1, tasks: map[uint32]*task{}, ports: map[uint64]*port{}, Logf: func(string, ...any) {}}
}

// Serve accepts connections until the listener is closed.
func (b *Broker) Serve(l net.Listener) error {
	for {
		c, err := l.Accept()
		if err != nil {
			if errors.Is(err, net.ErrClosed) {
				return nil
			}
			return err
		}
		go b.conn(c)
	}
}

func readFrame(r io.Reader) (uint32, []byte, error) {
	var h [8]byte
	if _, err := io.ReadFull(r, h[:]); err != nil {
		return 0, nil, err
	}
	n := le.Uint32(h[0:])
	if n < 4 || n > maxFrame {
		return 0, nil, fmt.Errorf("bad frame length %d", n)
	}
	p := make([]byte, n-4)
	if _, err := io.ReadFull(r, p); err != nil {
		return 0, nil, err
	}
	return le.Uint32(h[4:]), p, nil
}

func frame(op uint32, payload ...[]byte) []byte {
	n := 4
	for _, p := range payload {
		n += len(p)
	}
	f := make([]byte, 8, 4+n)
	le.PutUint32(f[0:], uint32(n))
	le.PutUint32(f[4:], op)
	for _, p := range payload {
		f = append(f, p...)
	}
	return f
}

func u32s(v ...uint32) []byte {
	b := make([]byte, 4*len(v))
	for i, x := range v {
		le.PutUint32(b[4*i:], x)
	}
	return b
}

func u64s(v ...uint64) []byte {
	b := make([]byte, 8*len(v))
	for i, x := range v {
		le.PutUint64(b[8*i:], x)
	}
	return b
}

func putReply1(buf *[24]byte, op, st uint32) []byte {
	le.PutUint32(buf[0:], 8)
	le.PutUint32(buf[4:], op)
	le.PutUint32(buf[8:], st)
	return buf[:12]
}

func putReply2(buf *[24]byte, op, a, b uint32) []byte {
	le.PutUint32(buf[0:], 12)
	le.PutUint32(buf[4:], op)
	le.PutUint32(buf[8:], a)
	le.PutUint32(buf[12:], b)
	return buf[:16]
}

func putReplyU64(buf *[24]byte, op, a, b uint32, v uint64) []byte {
	le.PutUint32(buf[0:], 20)
	le.PutUint32(buf[4:], op)
	le.PutUint32(buf[8:], a)
	le.PutUint32(buf[12:], b)
	le.PutUint64(buf[16:], v)
	return buf[:24]
}

func (b *Broker) conn(c net.Conn) {
	defer c.Close()
	r := bufio.NewReaderSize(c, 32*1024)
	op, p, err := readFrame(r)
	if err != nil {
		return
	}
	switch op {
	case opHello:
		if len(p) < 4 {
			return
		}
		flags := uint32(0)
		if len(p) >= 8 {
			flags = le.Uint32(p[4:])
		}
		t := b.newTask(le.Uint32(p), flags)
		if _, err := c.Write(frame(opHello, u32s(kernSuccess, t.id), u64s(t.cookie))); err != nil {
			b.taskDied(t)
			return
		}
		b.requests(t, c, r)
	case opAttach:
		if len(p) < 12 {
			return
		}
		b.mu.Lock()
		t := b.tasks[le.Uint32(p)]
		b.mu.Unlock()
		if t == nil || t.cookie != le.Uint64(p[4:]) {
			c.Write(frame(opAttach, u32s(kernInvalidArgument)))
			return
		}
		if _, err := c.Write(frame(opAttach, u32s(kernSuccess))); err != nil {
			return
		}
		t.writer(c)
	}
}

// newCookie returns the secret that ties an event connection to its task. A process that did not
// get it in the hello reply cannot guess it from the task id and the pid.
func newCookie() uint64 {
	var p [8]byte
	_, _ = rand.Read(p[:]) // it never fails on Linux: the program stops when the system has no random source
	return le.Uint64(p[:])
}

func (b *Broker) newTask(pid, flags uint32) *task {
	b.mu.Lock()
	defer b.mu.Unlock()
	t := &task{id: b.nextID, pid: pid, id670: ident{pid, pid}, forwards: flags&helloForwards != 0, b: b, owned: map[uint64]*port{}, holding: map[uint64]*port{}}
	t.cookie = newCookie()
	t.cond = sync.NewCond(&t.mu)
	b.nextID++
	b.tasks[t.id] = t
	b.Logf("task %d (pid %d) connected", t.id, pid)
	return t
}

// writer pushes the task's event frames, in order, to its event connection; it returns when the task dies.
func (t *task) writer(c net.Conn) {
	t.mu.Lock()
	t.ev = c
	for {
		for len(t.out) == 0 && !t.closed {
			t.cond.Wait()
		}
		if t.closed && len(t.out) == 0 {
			t.mu.Unlock()
			return
		}
		batch := t.out
		t.out = nil
		t.mu.Unlock()
		bufs := net.Buffers(batch)
		if _, err := bufs.WriteTo(c); err != nil {
			t.mu.Lock()
			t.out = nil
			t.mu.Unlock()
			return
		}
		t.mu.Lock()
	}
}

func (t *task) push(f []byte) {
	t.mu.Lock()
	if !t.closed {
		t.out = append(t.out, f)
		t.cond.Signal()
	}
	t.mu.Unlock()
}

func (b *Broker) requests(t *task, c net.Conn, r *bufio.Reader) {
	defer b.taskDied(t)
	var buf [24]byte
	for {
		op, p, err := readFrame(r)
		if err != nil {
			return
		}
		var resp []byte
		switch op {
		case opExport:
			resp = putReplyU64(&buf, op, kernSuccess, 0, b.export(t))
		case opAdopt:
			if len(p) < 8 {
				return
			}
			resp = putReply1(&buf, op, b.adopt(t, le.Uint64(p)))
		case opSend, opForward:
			resp = putReply1(&buf, op, b.send(t, p, op == opForward, t.id670))
		case opIdentify:
			if len(p) < 12 {
				return
			}
			b.mu.Lock()
			t.id670, t.wantFrom = ident{le.Uint32(p), le.Uint32(p[4:])}, le.Uint32(p[8:])&identifyFrom != 0
			b.mu.Unlock()
			resp = putReply1(&buf, op, kernSuccess)
		case opForwardFrom:
			if len(p) < 8 {
				return
			}
			resp = putReply1(&buf, op, b.send(t, p[8:], true, ident{le.Uint32(p), le.Uint32(p[4:])}))
		case opMemPut:
			if len(p) < 8 {
				return
			}
			resp = putReply1(&buf, op, b.memPut(t, le.Uint64(p), p[8:]))
		case opMemGet:
			if len(p) < 8 {
				return
			}
			st, data := b.memGet(t, le.Uint64(p))
			resp = frame(op, u32s(st, 0), u64s(uint64(len(data))), data)
		case opDestroy:
			if len(p) < 8 {
				return
			}
			st, flag := b.destroy(t, le.Uint64(p))
			resp = putReply2(&buf, op, st, flag)
		case opRelease:
			if len(p) < 16 {
				return
			}
			resp = putReply1(&buf, op, b.release(t, le.Uint64(p), le.Uint32(p[8:]), le.Uint32(p[12:])))
		case opArm:
			if len(p) < 8 {
				return
			}
			st, n := b.arm(t, le.Uint64(p))
			resp = putReply2(&buf, op, st, n)
		case opFlushed:
			if len(p) < 8 {
				return
			}
			resp = putReply1(&buf, op, b.flushed(t, le.Uint64(p)))
		case opGift:
			if len(p) < 8 {
				return
			}
			resp = putReply1(&buf, op, b.gift(t, le.Uint64(p)))
		case opPortDestroyed:
			if len(p) < 16 {
				return
			}
			resp = putReply1(&buf, op, b.setPortDestroyed(t, le.Uint64(p), le.Uint64(p[8:])))
		default:
			return
		}
		if _, err := c.Write(resp); err != nil {
			return
		}
	}
}

func (b *Broker) export(t *task) uint64 {
	b.mu.Lock()
	defer b.mu.Unlock()
	p := &port{gid: b.nextGID, owner: t, holders: map[*task]bool{}, sends: map[*task]uint32{}, sos: map[*task]uint32{}}
	b.nextGID++
	b.ports[p.gid] = p
	t.owned[p.gid] = p
	return p.gid
}

func (b *Broker) hold(t *task, p *port) {
	if p.owner != t {
		p.holders[t] = true
		t.holding[p.gid] = p
	}
}

// senders is what no-senders counts: send rights outside the owner (ipc_port_t ip_srights, less the owner's own name space).
func (p *port) senders() uint32 {
	n := p.transit + p.gifts
	for _, c := range p.sends {
		n += c
	}
	return n
}

func dec(m map[*task]uint32, t *task, n uint32) uint32 {
	c := m[t]
	if n > c {
		n = c
	}
	if c-n == 0 {
		delete(m, t)
	} else {
		m[t] = c - n
	}
	return n
}

// nsCheck pushes NOSENDERS when an armed port has no senders left (ipc_port_release_send: ip_srights reaching 0 sends the no-senders
// notification and clears ip_nsrequest).
func (b *Broker) nsCheck(p *port) {
	if p.armed && !p.dead && p.owner != nil && p.senders() == 0 {
		p.armed = false
		p.owner.push(frame(opNoSenders, u64s(p.gid)))
	}
}

// adopt: a task starts with a send right to gid (its bootstrap or another inherited port), taking a gift if one is held.
func (b *Broker) adopt(t *task, gid uint64) uint32 {
	b.mu.Lock()
	defer b.mu.Unlock()
	p := b.ports[gid]
	if p == nil || p.dead {
		return machSendInvalidDest
	}
	if p.gifts > 0 {
		p.gifts--
	}
	if p.owner != t {
		p.sends[t]++
	}
	b.hold(t, p)
	b.nsCheck(p)
	return kernSuccess
}

func (b *Broker) gift(t *task, gid uint64) uint32 {
	b.mu.Lock()
	defer b.mu.Unlock()
	p := b.ports[gid]
	if p == nil || p.dead {
		return machSendInvalidDest
	}
	if p.owner != t && !p.holders[t] {
		return machSendInvalidRight
	}
	p.gifts++
	return kernSuccess
}

// release: the task dropped send or send-once rights it held. A send-once right destroyed unused gets the owner a send-once notification
// (ipc_notify_send_once, from ipc_right_destroy and ipc_right_dealloc).
func (b *Broker) release(t *task, gid uint64, ns, nso uint32) uint32 {
	b.mu.Lock()
	defer b.mu.Unlock()
	p := b.ports[gid]
	if p == nil {
		return kernSuccess
	}
	dec(p.sends, t, ns)
	for n := dec(p.sos, t, nso); n > 0; n-- {
		b.notifySendOnce(p)
	}
	b.nsCheck(p)
	return kernSuccess
}

// arm: mach_port_request_notification(MACH_NOTIFY_NO_SENDERS) by the owner. Returns the remote count; 0 means the owner may fire now.
func (b *Broker) arm(t *task, gid uint64) (uint32, uint32) {
	b.mu.Lock()
	defer b.mu.Unlock()
	p := b.ports[gid]
	if p == nil || p.dead || p.owner != t {
		return kernInvalidRight, 0
	}
	n := p.senders()
	p.armed = n > 0
	return kernSuccess, n
}

// the message a send-once notification is: dest gid, no rights, then the header as received (MACH_MSGH_BITS(0, MOVE_SEND_ONCE), size 24,
// no reply port, local filled in by the receiver, no voucher, MACH_NOTIFY_SEND_ONCE).
func sendOnceNote(gid uint64) []byte {
	return append(append(u64s(gid), u32s(0, 0, 24, 0)...), u32s(dispMoveSendOnce<<8, 24, 0, 0, 0, notifySendOnce)...)
}

// the message a port-destroyed notification is (mo-76p7c2): dest notifyGID, one MOVE_RECEIVE right for portGID,
// then the header (MSGH_COMPLEX | MACH_MSGH_BITS(0, MOVE_SEND_ONCE), size 40, no reply, local filled by receiver, no voucher,
// MACH_NOTIFY_PORT_DESTROYED), descriptor count 1, and port descriptor referencing table index 1 (portGID).
func portDestroyedNote(notifyGID, portGID uint64) []byte {
	pl := make([]byte, 0, 16+16+8+40)
	pl = append(pl, u64s(notifyGID)...)
	pl = append(pl, u32s(1, dispMoveSendOnce)...)
	pl = append(pl, u64s(portGID)...)
	pl = append(pl, u32s(dispMoveReceive, 0)...)
	pl = append(pl, u32s(40, 0)...)
	pl = append(pl, u32s(msghComplex|(dispMoveSendOnce<<8), 40, 0, 0, 0, notifyPortDestroyed)...)
	pl = append(pl, u32s(1)...)
	pl = append(pl, u32s(1, 0, dispMoveReceive<<16)...)
	return pl
}

// setPortDestroyed registers or clears a backup port (MACH_NOTIFY_PORT_DESTROYED) for a receive right owned by t.
// The registration stays attached to the port across MOVE_RECEIVE transfers until the receive right is destroyed or its owner exits.
func (b *Broker) setPortDestroyed(t *task, gid, notifyGID uint64) uint32 {
	b.mu.Lock()
	defer b.mu.Unlock()
	p := b.ports[gid]
	if p == nil || p.dead || p.owner != t {
		return kernInvalidRight
	}
	if notifyGID == 0 {
		if old := p.pdDest; old != nil {
			p.pdDest = nil
			b.notifySendOnce(old)
		}
		return kernSuccess
	}
	if p.pdDest != nil {
		return kernFailure
	}
	np := b.ports[notifyGID]
	if np == nil || np.dead || np == p {
		return kernInvalidArgument
	}
	if np.owner != t {
		if np.sos[t] == 0 {
			return kernInvalidRight
		}
		dec(np.sos, t, 1)
	}
	p.pdDest = np
	return kernSuccess
}

// returnPortDestroyed hands p's receive right back to its registered backup port (mo-76p7c2) instead of killing p.
// Queued messages on p stay intact and are delivered to the new owner after the notification transfers the right.
// Caller holds b.mu. Returns true if the receive right was transferred to the backup port.
func (b *Broker) returnPortDestroyed(p *port, oldOwner *task) bool {
	np := p.pdDest
	if np == nil || np.dead || np == p {
		return false
	}
	if np.owner == nil && len(np.moves) == 0 {
		return false
	}
	if np.owner != nil && np.owner.gone && len(np.moves) == 0 {
		return false
	}
	p.pdDest = nil
	if p.owner != nil {
		delete(p.owner.owned, p.gid)
	}
	p.owner = nil
	p.armed = false
	for _, m := range p.moves {
		if m.from == oldOwner {
			m.flushed = true
		}
	}
	if oldOwner == nil && len(p.moves) > 0 {
		// Redirect the abandoned trailing move instead of appending behind an undeliverable move (to == nil).
		tail := p.moves[len(p.moves)-1]
		tail.flushed = true
	} else {
		p.moves = append(p.moves, &move{from: oldOwner, flushed: true})
	}
	b.route(np, qmsg{pl: portDestroyedNote(np.gid, p.gid)})
	return true
}

func (b *Broker) notifySendOnce(p *port) {
	if !p.dead {
		b.route(p, qmsg{pl: sendOnceNote(p.gid)})
	}
}

type carried struct {
	p     *port
	disp  uint32
	flags uint32
}

func parseRights(b *Broker, pl []byte) ([]carried, bool) {
	if len(pl) < 16 {
		return nil, false
	}
	n := int(le.Uint32(pl[8:]))
	if n < 0 || n > 1<<20 || len(pl) < 16+16*n {
		return nil, false
	}
	cs := make([]carried, n)
	for i := range cs {
		e := pl[16+16*i:]
		cs[i] = carried{b.ports[le.Uint64(e)], le.Uint32(e[8:]), le.Uint32(e[12:])}
	}
	return cs, true
}

func isSend(d uint32) bool     { return d == dispMoveSend || d == dispCopySend || d == dispMakeSend }
func isSendOnce(d uint32) bool { return d == dispMoveSendOnce || d == dispMakeSendOnce }

// send routes one message (SEND) or forwards one (FORWARD). The payload is u64 dest gid, u32 nports, u32 pad (the destination
// disposition, and padRaw), nports x {u64 gid, u32 disposition, u32 flags}, then the message as dxrun encoded it, which the broker does not
// read. For a MOVE_RECEIVE entry, flags bit 0 says the sender keeps a send right and flags >> 1 is the number of send-once rights it keeps.
func (b *Broker) send(t *task, pl []byte, forward bool, from ident) uint32 {
	if len(pl) < 16 {
		return kernInvalidArgument
	}
	b.mu.Lock()
	defer b.mu.Unlock()
	dest, pad := le.Uint64(pl), le.Uint32(pl[12:])
	dp := b.ports[dest]
	if dp == nil || dp.dead {
		return machSendInvalidDest
	}
	var m *move
	if forward {
		for _, x := range dp.moves {
			if x.from == t && !x.flushed {
				m = x
				break
			}
		}
		if m == nil {
			return machSendInvalidDest
		}
	} else if dp.owner == nil && len(dp.moves) == 0 {
		return machSendInvalidDest
	}
	cs, ok := parseRights(b, pl)
	if !ok {
		return kernInvalidArgument
	}
	raw := forward && pad&padRaw != 0
	for i, c := range cs {
		if c.p == nil {
			return machSendInvalidRight
		}
		if c.disp == dispMoveReceive {
			if c.p.owner != t || c.p.dead || c.p == dp {
				return machSendInvalidRight
			}
			for _, d := range cs[:i] {
				if d.p == c.p && d.disp == dispMoveReceive {
					return machSendInvalidRight
				}
			}
		}
	}
	// the sender's side: what it gave up
	if !forward && isSendOnce(pad&0xff) && dp.owner != t {
		dec(dp.sos, t, 1)
	}
	for _, c := range cs {
		cp := c.p
		switch {
		case c.disp == dispMoveReceive:
			delete(t.owned, cp.gid)
			cp.owner = nil
			cp.armed = false
			if !raw {
				cp.sends[t] += c.flags & 1
				cp.sos[t] += c.flags >> 1
				if cp.sends[t] == 0 {
					delete(cp.sends, t)
				}
				if cp.sos[t] == 0 {
					delete(cp.sos, t)
				}
			}
			b.hold(t, cp)
			mv := &move{from: t, flushed: !t.forwards}
			cp.moves = append(cp.moves, mv)
			if len(cp.moves) == 1 && t.forwards {
				t.push(frame(opMoved, u64s(cp.gid)))
			}
		case isSend(c.disp):
			cp.transit++
			if raw {
				dec(cp.sends, t, 1)
			}
		case isSendOnce(c.disp):
			if raw || cp.owner != t {
				dec(cp.sos, t, 1)
			}
		}
	}
	if forward {
		if m.to == nil {
			m.fwd = append(m.fwd, qmsg{pl, from})
		} else {
			b.deliver(m.to, qmsg{pl, from})
		}
	} else {
		b.route(dp, qmsg{pl, from})
	}
	for _, c := range cs {
		b.nsCheck(c.p)
	}
	return kernSuccess
}

// route sends a message to a port's owner, or keeps it while the port's receive right moves.
func (b *Broker) route(dp *port, m qmsg) {
	if dp.dead {
		b.drop(m.pl)
	} else if dp.owner != nil && len(dp.moves) == 0 && len(dp.pending) == 0 {
		b.deliver(dp.owner, m)
	} else {
		dp.pending = append(dp.pending, m)
	}
}

// deliver pushes a message to a task and gives it the rights the message carries.
func (b *Broker) deliver(to *task, m qmsg) {
	pl := m.pl
	if to.gone {
		b.drop(pl)
		return
	}
	cs, _ := parseRights(b, pl)
	var moved []*port
	for _, c := range cs {
		if c.p != nil && c.disp == dispMoveReceive {
			cp := c.p
			cp.owner = to
			to.owned[cp.gid] = cp
			delete(cp.sends, to)
			delete(cp.sos, to)
			delete(cp.holders, to)
			delete(to.holding, cp.gid)
			if n := len(cp.moves); n > 0 {
				cp.moves[n-1].to = to
			}
			moved = append(moved, cp)
		}
	}
	var dead []uint64
	for _, c := range cs {
		cp := c.p
		if cp == nil || c.disp == dispMoveReceive {
			continue
		}
		if isSend(c.disp) && cp.transit > 0 {
			cp.transit--
		}
		if cp.dead {
			dead = append(dead, cp.gid)
		}
		if cp.owner == to {
			continue
		}
		if isSend(c.disp) {
			cp.sends[to]++
		} else if isSendOnce(c.disp) {
			cp.sos[to]++
		}
		b.hold(to, cp)
	}
	if to.wantFrom {
		to.push(frame(opDeliverFrom, u32s(m.from.pid, m.from.ver), pl))
	} else {
		to.push(frame(opDeliver, pl))
	}
	for _, g := range dead {
		to.push(frame(opDead, u64s(g)))
	}
	for _, cp := range moved {
		mv := cp.moves[len(cp.moves)-1]
		fwd := mv.fwd
		mv.fwd = nil
		for _, f := range fwd {
			b.deliver(to, f)
		}
		b.advance(cp)
	}
}

// advance finishes the moves of a port that are flushed and delivered, tells the next old owner, and once none is left delivers what
// waited, in the order it was sent.
func (b *Broker) advance(p *port) {
	for len(p.moves) > 0 {
		m := p.moves[0]
		if !m.flushed || m.to == nil || p.dead {
			return
		}
		p.moves = p.moves[1:]
		if len(p.moves) > 0 {
			n := p.moves[0]
			if n.from == nil || n.flushed || n.from.gone || !n.from.forwards {
				n.flushed = true
			} else {
				n.from.push(frame(opMoved, u64s(p.gid)))
			}
		}
	}
	for len(p.pending) > 0 && p.owner != nil && len(p.moves) == 0 {
		f := p.pending[0]
		p.pending = p.pending[1:]
		b.deliver(p.owner, f)
	}
}

func (b *Broker) flushed(t *task, gid uint64) uint32 {
	b.mu.Lock()
	defer b.mu.Unlock()
	p := b.ports[gid]
	if p == nil {
		return machSendInvalidDest
	}
	for _, m := range p.moves {
		if m.from == t && !m.flushed {
			m.flushed = true
			b.advance(p)
			return kernSuccess
		}
	}
	return kernInvalidArgument
}

// drop destroys a message that cannot be delivered, as ipc_kmsg_destroy does: a receive right in it dies with it, a send right is
// released, a send-once right sends its port a send-once notification.
func (b *Broker) drop(pl []byte) {
	cs, _ := parseRights(b, pl)
	for _, c := range cs {
		cp := c.p
		if cp == nil {
			continue
		}
		switch {
		case c.disp == dispMoveReceive:
			if cp.owner == nil && !cp.dead {
				if !b.returnPortDestroyed(cp, nil) {
					b.kill(cp)
				}
			}
		case isSend(c.disp):
			if cp.transit > 0 {
				cp.transit--
			}
			b.nsCheck(cp)
		case isSendOnce(c.disp):
			b.notifySendOnce(cp)
		}
	}
}

// destroy: the owner gave up the receive right; every holder gets a dead name unless a backup port reclaims it.
// Returns status and destroyPreserved when the receive right was handed back to its backup port.
func (b *Broker) destroy(t *task, gid uint64) (uint32, uint32) {
	b.mu.Lock()
	defer b.mu.Unlock()
	p := b.ports[gid]
	if p == nil || p.owner != t {
		return machSendInvalidRight, 0
	}
	// 10.INIX-860: a memory entry's owner destroys it when no other task holds a send right (dxrun, after NOSENDERS): no task can name it,
	// so its record and snapshot go now, not when the last task that once held it exits (backboardd lives for the session)
	if p.snapshot != nil && p.senders() == 0 && len(p.sos) == 0 {
		for h := range p.holders {
			delete(h.holding, gid)
		}
		p.holders = map[*task]bool{}
	}
	if p.snapshot == nil && b.returnPortDestroyed(p, t) {
		return kernSuccess, destroyPreserved
	}
	b.kill(p)
	return kernSuccess, 0
}

// kill marks p dead, destroys what waited for it and tells its holders; b.mu is held.
func (b *Broker) kill(p *port) {
	p.dead = true
	if p.owner != nil {
		delete(p.owner.owned, p.gid)
	}
	p.owner = nil
	p.armed = false
	waiting := p.pending
	for _, m := range p.moves {
		waiting = append(waiting, m.fwd...)
	}
	p.pending, p.moves = nil, nil
	for h := range p.holders {
		if !h.gone {
			h.push(frame(opDead, u64s(p.gid)))
		}
	}
	if len(p.holders) == 0 {
		delete(b.ports, p.gid)
	}
	for _, f := range waiting {
		b.drop(f.pl)
	}
}

func (b *Broker) taskDied(t *task) {
	b.mu.Lock()
	t.gone = true
	delete(b.tasks, t.id)
	n := 0
	for _, p := range t.owned {
		if !b.returnPortDestroyed(p, t) {
			b.kill(p)
		}
		n++
	}
	for gid, p := range t.holding {
		delete(p.holders, t)
		delete(p.sends, t)
		for k := dec(p.sos, t, p.sos[t]); k > 0; k-- {
			b.notifySendOnce(p)
		}
		b.nsCheck(p)
		if p.dead && len(p.holders) == 0 {
			delete(b.ports, gid)
		}
	}
	for _, p := range b.ports {
		for _, m := range p.moves {
			if m.from == t {
				m.flushed = true
			}
		}
		if len(p.moves) > 0 {
			b.advance(p)
		}
	}
	b.mu.Unlock()
	t.mu.Lock()
	t.closed = true
	t.cond.Broadcast()
	ev := t.ev
	t.mu.Unlock()
	if ev != nil {
		ev.Close()
	}
	b.Logf("task %d (pid %d) gone, %d receive rights destroyed", t.id, t.pid, n)
}

// memPut records the bytes a memory-entry port stands for (10.INIX-670): a read-only snapshot, taken by the owner when the entry first
// leaves it. Replacing it is allowed (the owner sends a fresh copy); the bytes go when the port record does.
func (b *Broker) memPut(t *task, gid uint64, data []byte) uint32 {
	b.mu.Lock()
	defer b.mu.Unlock()
	p := b.ports[gid]
	if p == nil || p.owner != t {
		return kernInvalidRight
	}
	p.snapshot = append([]byte(nil), data...)
	return kernSuccess
}

// memGet answers a memory entry's snapshot to a task that names the port, so it can map a copy (mach_vm_map with the entry as object).
// A dead port still answers while the record lives: the entry's memory outlives its maker, as a VM object does.
func (b *Broker) memGet(t *task, gid uint64) (uint32, []byte) {
	b.mu.Lock()
	defer b.mu.Unlock()
	p := b.ports[gid]
	if p == nil || (p.owner != t && !p.holders[t]) {
		return kernInvalidRight, nil
	}
	if p.snapshot == nil {
		return kernInvalidArgument, nil
	}
	return kernSuccess, p.snapshot
}
