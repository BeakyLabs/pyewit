package main

import (
	"context"
	"fmt"
	"os"
	"os/signal"
	"syscall"

	"github.com/FucinaLabs/forgIA/internal/platform"
)

func main() {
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
