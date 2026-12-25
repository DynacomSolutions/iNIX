package applepack

import (
	"bytes"
	"compress/gzip"
	"io"
	"runtime"
	"sync"
)

// gzipBlockSize is the input size of one gzip member. A block of this size loses well under
// one percent of the compression ratio, because deflate looks back only 32 KiB.
const gzipBlockSize = 1 << 20

type gzipJob struct {
	in   []byte
	out  bytes.Buffer
	err  error
	done chan struct{}
}

// parallelGzipWriter compresses blocks on all cores and writes them in order. The output is a
// sequence of gzip members (RFC 1952, section 2.2), which every gzip reader accepts as one stream.
type parallelGzipWriter struct {
	buf     []byte
	queue   chan *gzipJob
	drained chan struct{}
	wrote   bool

	mu  sync.Mutex
	err error
}

var gzipWriters = sync.Pool{New: func() any { return gzip.NewWriter(io.Discard) }}

func newParallelGzipWriter(w io.Writer) *parallelGzipWriter {
	p := &parallelGzipWriter{
		buf: make([]byte, 0, gzipBlockSize),
		// The queue length bounds both the memory and the number of blocks in progress.
		queue:   make(chan *gzipJob, runtime.GOMAXPROCS(0)),
		drained: make(chan struct{}),
	}
	go func() {
		defer close(p.drained)
		for job := range p.queue {
			<-job.done
			if p.firstError() != nil {
				continue
			}
			err := job.err
			if err == nil {
				_, err = w.Write(job.out.Bytes())
			}
			p.setError(err)
		}
	}()
	return p
}

func (p *parallelGzipWriter) firstError() error {
	p.mu.Lock()
	defer p.mu.Unlock()
	return p.err
}

func (p *parallelGzipWriter) setError(err error) {
	p.mu.Lock()
	defer p.mu.Unlock()
	if p.err == nil {
		p.err = err
	}
}

func (p *parallelGzipWriter) flush() {
	job := &gzipJob{in: p.buf, done: make(chan struct{})}
	p.buf = make([]byte, 0, gzipBlockSize)
	p.wrote = true
	p.queue <- job
	go func() {
		defer close(job.done)
		gz := gzipWriters.Get().(*gzip.Writer)
		defer gzipWriters.Put(gz)
		gz.Reset(&job.out)
		if _, job.err = gz.Write(job.in); job.err == nil {
			job.err = gz.Close()
		}
		job.in = nil
	}()
}

func (p *parallelGzipWriter) Write(data []byte) (int, error) {
	total := len(data)
	for len(data) > 0 {
		if err := p.firstError(); err != nil {
			return total - len(data), err
		}
		n := min(len(data), gzipBlockSize-len(p.buf))
		p.buf = append(p.buf, data[:n]...)
		data = data[n:]
		if len(p.buf) == gzipBlockSize {
			p.flush()
		}
	}
	return total, nil
}

// Close compresses the last block, waits for all blocks and returns the first error.
func (p *parallelGzipWriter) Close() error {
	if len(p.buf) > 0 || !p.wrote {
		p.flush()
	}
	close(p.queue)
	<-p.drained
	return p.firstError()
}
