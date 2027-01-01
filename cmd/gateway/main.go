package main

import (
	"os"

	"github.com/BeakyLabs/pyewit/internal/gateway"
	"github.com/BeakyLabs/pyewit/internal/shared"
)

func main() {
	os.Exit(shared.Run("gateway", gateway.Validate))
}
