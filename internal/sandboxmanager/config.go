// Package sandboxmanager defines the sandbox manager's local configuration.
package sandboxmanager

import "github.com/FucinaLabs/forgIA/internal/shared"

// Validate checks the working directory destination.
func Validate() error {
	return shared.Path("FORGIA_SANDBOX_ROOT")
}
