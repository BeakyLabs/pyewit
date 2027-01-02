package main

import (
	"context"
	"fmt"
	"os"
	"os/signal"
	"syscall"

	"github.com/BeakyLabs/pyewit/internal/platform"
	"github.com/BeakyLabs/pyewit/internal/shared"
)

func main() {
	if len(os.Args) > 1 && os.Getenv("PYEWIT_PROJECT") != "" && os.Args[1] != "health" {
		os.Exit(managed(os.Args[1:]))
	}
	run()
}
func managed(args []string) int {
	if args[0] == "serve" || args[0] == "migrate" {
		return shared.WithKey(run)
	}
	if platform.Admin(args) != nil {
		return shared.StorageError("platform")
	}
	return 0
}
func run() {
	if len(os.Args) == 2 && os.Args[1] == "health" {
		if !platform.Ready() {
			fmt.Fprintln(os.Stderr, "not ready")
			os.Exit(2)
		}
		return
	}
	if len(os.Args) == 2 && os.Args[1] == "migrate" {
		if err := platform.Migrate(); err != nil {
			fmt.Fprintln(os.Stderr, err)
			os.Exit(2)
		}
		fmt.Println("migrations complete")
		return
	}
	if len(os.Args) != 2 || os.Args[1] != "serve" {
		fmt.Fprintln(os.Stderr, "expected command: serve")
		os.Exit(2)
	}
	ctx, cancel := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	err := platform.Serve(ctx)
	cancel()
	if err != nil {
		fmt.Fprintln(os.Stderr, "platform", err)
		os.Exit(2)
	}
}
