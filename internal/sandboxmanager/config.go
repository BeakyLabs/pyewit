// Package sandboxmanager defines the sandbox manager's local configuration.
package sandboxmanager

import "github.com/BeakyLabs/pyewit/internal/shared"

// Validate checks the working directory destination.
func Validate() error {
	return shared.Path("PYEWIT_SANDBOX_ROOT")
}
