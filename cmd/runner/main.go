package main

import (
	"os"

	"github.com/FucinaLabs/forgIA/internal/runner"
	"github.com/FucinaLabs/forgIA/internal/shared"
)

func main() {
	os.Exit(shared.Run("runner", runner.Validate))
}
