package shared

import (
	"strings"
	"testing"
)

func TestPath(t *testing.T) {
	for path, valid := range map[string]bool{"": false, "/": false, "relative": false, "/a/../b": false, "/data/test": true} {
		t.Setenv("STORE", path)
		err := Path("STORE")
		if (err == nil) != valid {
			t.Fatalf("unexpected validation for %q", path)
		}
		if err != nil && !strings.Contains(err.Error(), "STORE") {
			t.Fatal("missing setting name")
		}
	}
}
