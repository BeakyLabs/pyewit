package platform

import (
	"context"
	"errors"
	"fmt"
	"io/fs"
	"net"
	"net/http"
	"os"
	"time"

	"github.com/go-chi/chi/v5"
)

func staticSite(files fs.FS) http.Handler {
	router := chi.NewRouter()
	site := http.FileServerFS(files)
	router.Get("/", site.ServeHTTP)
	router.Get("/{file:favicon[.]svg|Inter-LICENSE[.]txt|Lucide-LICENSE[.]txt}", site.ServeHTTP)
	router.Get("/brand/{file:mark[.]svg|auth-background[.]jpg}", site.ServeHTTP)
	router.Get("/assets/{file:[a-zA-Z0-9_-]+[.](css|js|woff2)}", site.ServeHTTP)
	return protectedSite{router}
}

type protectedSite struct{ router http.Handler }

func (site protectedSite) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("X-Content-Type-Options", "nosniff")
	w.Header().Set("Content-Security-Policy", "default-src 'self'; script-src 'self'; connect-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'; form-action 'none'")
	w.Header().Set("Referrer-Policy", "no-referrer")
	w.Header().Set("Cache-Control", "no-cache")
	site.router.ServeHTTP(w, r)
}

// Serve opens the static UI only after validating the installation.
func Serve(ctx context.Context) error {
	if err := Validate(); err != nil {
		return err
	}
	address := os.Getenv("FORGIA_WEB_ADDRESS")
	if address == "" {
		return errors.New("missing FORGIA_WEB_ADDRESS")
	}
	listener, err := net.Listen("tcp", address)
	if err != nil {
		return errors.New("invalid or unavailable FORGIA_WEB_ADDRESS")
	}
	server := &http.Server{Handler: staticSite(os.DirFS("web/dist")), ReadHeaderTimeout: 5 * time.Second, WriteTimeout: 30 * time.Second, IdleTimeout: 60 * time.Second, MaxHeaderBytes: 32768}
	ctx, stop := context.WithCancel(ctx)
	defer stop()
	done := make(chan error, 1)
	go listen(server, listener, done, stop)
	fmt.Println("platform started", listener.Addr())
	<-ctx.Done()
	deadline, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	shutdown := server.Shutdown(deadline)
	fmt.Println("platform stopped")
	return errors.Join(shutdown, unexpectedStop(<-done))
}

func unexpectedStop(err error) error {
	if errors.Is(err, http.ErrServerClosed) {
		return nil
	}
	return errors.New("web server stopped unexpectedly")
}

func listen(server *http.Server, listener net.Listener, done chan<- error, stop context.CancelFunc) {
	done <- server.Serve(listener)
	stop()
}

// Ready probes the same page as the proxy, only on the local interface.
func Ready() bool {
	_, port, _ := net.SplitHostPort(os.Getenv("FORGIA_WEB_ADDRESS"))
	client := http.Client{Timeout: 2 * time.Second, Transport: &http.Transport{}}
	response, err := client.Get("http://127.0.0.1:" + port + "/")
	if err != nil {
		return false
	}
	defer release(response.Body)
	return response.StatusCode == http.StatusOK
}
