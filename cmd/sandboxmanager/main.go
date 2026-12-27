package main

import (
	"os"

	"github.com/FucinaLabs/forgIA/internal/sandboxmanager"
	"github.com/FucinaLabs/forgIA/internal/shared"
)

func main() {
	os.Exit(shared.Run("sandboxmanager", sandboxmanager.Validate))
}
