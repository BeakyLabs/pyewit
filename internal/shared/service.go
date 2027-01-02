// Package shared provides the foreground process used by all four services.
package shared

import (
	"fmt"
	"os"
	"os/signal"
	"path/filepath"
	"syscall"
)

// Run waits for shutdown only after command and role configuration validation.
func Run(role string, validate func() error) int {
	if len(os.Args) > 1 && os.Args[1] != "serve" && os.Getenv("PYEWIT_PROJECT") != "" {
		if Command(role, os.Args[1:]) != nil {
			return StorageError(role)
		}
		return 0
	}
	if len(os.Args) != 2 || os.Args[1] != "serve" {
		fmt.Fprintln(os.Stderr, "expected command: serve")
		return 2
	}
	if err := validate(); err != nil {
		fmt.Fprintln(os.Stderr, role, err)
		return 2
	}
	if os.Getenv("PYEWIT_PROJECT") != "" {
		lease, err := reader(role)
		if err != nil {
			return StorageError(role)
		}
		defer func() { _ = lease.Close() }()
	}
	stop := make(chan os.Signal, 1)
	signal.Notify(stop, os.Interrupt, syscall.SIGTERM)
	defer signal.Stop(stop)
	fmt.Println(role, "started (process only)")
	<-stop
	fmt.Println(role, "stopped")
	return 0
}

// Path validates an in-container destination without disclosing its value.
func Path(name string) error {
	path := os.Getenv(name)
	if !filepath.IsAbs(path) || path == "/" || path != filepath.Clean(path) {
		return fmt.Errorf("%s must be a clean absolute path below root", name)
	}
	return nil
}
