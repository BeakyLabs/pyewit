// Package runner owns the runner's storage configuration.
package runner

import "github.com/BeakyLabs/pyewit/internal/shared"

// Validate checks the private storage destination.
func Validate() error {
	return shared.Path("PYEWIT_RUNNER_DATA")
}
