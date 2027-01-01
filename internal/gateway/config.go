// Package gateway defines the local storage layout of the gateway.
package gateway

import "github.com/BeakyLabs/pyewit/internal/shared"

// Validate checks destinations only. No key is created or read.
func Validate() error {
	if err := shared.Path("PYEWIT_GATEWAY_DATA"); err != nil {
		return err
	}
	return shared.Path("PYEWIT_GATEWAY_KEY_FILE")
}
