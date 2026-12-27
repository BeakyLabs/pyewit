package main

import (
	"os"

	"github.com/FucinaLabs/forgIA/internal/gateway"
	"github.com/FucinaLabs/forgIA/internal/shared"
)

func main() {
	os.Exit(shared.Run("gateway", gateway.Validate))
}
