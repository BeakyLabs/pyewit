package main

import (
	"os"

	"github.com/FucinaLabs/forgIA/internal/platform"
	"github.com/FucinaLabs/forgIA/internal/shared"
)

func main() {
	os.Exit(shared.Run("platform", platform.Validate))
}
