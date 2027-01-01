package main

import (
	"os"

	"github.com/BeakyLabs/pyewit/internal/sandboxmanager"
	"github.com/BeakyLabs/pyewit/internal/shared"
)

func main() {
	os.Exit(shared.Run("sandboxmanager", sandboxmanager.Validate))
}
