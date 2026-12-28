package main

import (
	"fmt"
	"os"

	"github.com/FucinaLabs/forgIA/internal/platform"
	"github.com/FucinaLabs/forgIA/internal/shared"
)

func main() {
	if len(os.Args) == 2 && os.Args[1] == "migrate" {
		if err := platform.Migrate(); err != nil {
			fmt.Fprintln(os.Stderr, err)
			os.Exit(2)
		}
		fmt.Println("migrations complete")
		return
	}
	os.Exit(shared.Run("platform", platform.Validate))
}
