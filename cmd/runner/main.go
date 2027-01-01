package main

import (
	"os"

	"github.com/BeakyLabs/pyewit/internal/runner"
	"github.com/BeakyLabs/pyewit/internal/shared"
)

func main() {
	os.Exit(shared.Run("runner", runner.Validate))
}
