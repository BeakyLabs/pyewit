package platform

import (
	"errors"
	"net/http"
	"net/http/httptest"
	"testing"
	"testing/fstest"
)

func TestWeb(t *testing.T) {
	files := fstest.MapFS{"index.html": {Data: []byte("home")}, "assets/main.js": {Data: []byte("asset")}, "brand/mark.svg": {Data: []byte("mark")}, "private.txt": {Data: []byte("private")}}
	site := staticSite(files)
	for path, want := range map[string]string{"/": "home", "/assets/main.js": "asset", "/brand/mark.svg?v=2": "mark", "/assets/": "", "/private.txt": "", "/api/identity": "", "/assets/../private.txt": "", "/lab": ""} {
		rec := httptest.NewRecorder()
		site.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, path, nil))
		if want == "" && rec.Code != 404 || want != "" && (rec.Code != 200 || rec.Body.String() != want) || rec.Header().Get("Content-Security-Policy") == "" {
			t.Fatalf("incorrect static response for %s", path)
		}
	}
	if unexpectedStop(errors.New("failed")) == nil || unexpectedStop(http.ErrServerClosed) != nil {
		t.Fatal("server error lost")
	}
}
