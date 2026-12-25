package cmd

import (
	"context"
	"errors"
	"os/signal"
	"syscall"
)

// exitInterrupted is the shell convention for a command that SIGINT stopped.
const exitInterrupted = 130

// interruptContext returns a context that the first SIGINT or SIGTERM cancels, so a long command
// can remove its partial files. A second signal then has its default effect and stops at once.
func interruptContext() (context.Context, func()) {
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	context.AfterFunc(ctx, stop)
	return ctx, stop
}

func isInterrupted(err error) bool { return errors.Is(err, context.Canceled) }
