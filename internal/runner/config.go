// Package runner owns the runner's storage configuration.
package runner

import "github.com/FucinaLabs/forgIA/internal/shared"

// Validate checks the private storage destination.
func Validate() error {
	return shared.Path("FORGIA_RUNNER_DATA")
}
