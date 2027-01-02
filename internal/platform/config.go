// Package platform owns the installation and organization database boundary.
package platform

import (
	"context"
	"database/sql"
	"errors"
	"net"
	"os"
	"strconv"
	"strings"
	"time"

	"github.com/lib/pq"
)

var errDatabase = errors.New("database unavailable or incompatible")
var errAddress = errors.New("PYEWIT_DB_ADDRESS must contain host:port")

func endpoint() (pq.Config, error) {
	host, port, err := net.SplitHostPort(os.Getenv("PYEWIT_DB_ADDRESS"))
	if err != nil || host == "" || strings.ContainsAny(host, "@/, \t\r\n") {
		return pq.Config{}, errAddress
	}
	number, err := strconv.ParseUint(port, 10, 16)
	if err != nil || number == 0 {
		return pq.Config{}, errAddress
	}
	cfg := pq.Config{Host: host, Port: uint16(number), Database: "pyewit", ConnectTimeout: 5 * time.Second,
		SSLMode: pq.SSLModeVerifyFull, SSLRootCert: os.Getenv("PYEWIT_DB_CA"),
		Runtime: map[string]string{"search_path": "pg_catalog", "statement_timeout": "60000", "lock_timeout": "15000"}}
	if os.Getenv("PYEWIT_DB_TLS") == "disable" {
		cfg.SSLMode = pq.SSLModeDisable
	}
	return cfg, nil
}

func credentials(role string) (pq.Config, error) {
	cfg, err := endpoint()
	if err != nil {
		return cfg, err
	}
	cfg.User = role
	cfg.Password = os.Getenv("PYEWIT_DB_PASSWORD")
	if file := os.Getenv("PYEWIT_DB_PASSWORD_FILE"); file != "" {
		data, readErr := os.ReadFile(file)
		if readErr != nil {
			return cfg, errDatabase
		}
		cfg.Password = strings.TrimSpace(string(data))
	}
	if cfg.Password == "" {
		return cfg, errors.New("PYEWIT_DB_PASSWORD or private file required")
	}
	return cfg, nil
}

func open(cfg pq.Config) *sql.DB {
	// The typed constructor in pq v1.12.3 only wraps the supplied configuration.
	connector, _ := pq.NewConnectorConfig(cfg)
	db := sql.OpenDB(connector)
	db.SetMaxOpenConns(24)
	return db
}

// Validate checks compatibility with only the serving identity.
func Validate() error {
	cfg, err := credentials("pyewit_app")
	if err != nil {
		return err
	}
	db := open(cfg)
	defer release(db)
	return check(db)
}

// Migrate runs once in a dedicated process, never during ordinary startup.
func Migrate() error {
	cfg, err := credentials("pyewit_migrator")
	if err != nil {
		return err
	}
	db := open(cfg)
	defer release(db)
	conn, err := db.Conn(context.Background())
	if err != nil {
		return errDatabase
	}
	defer release(conn)
	var m master
	ctx := context.Background()
	if m.read(ctx, conn) != nil || m.load(false) != nil {
		return errDatabase
	}
	return upgrade(conn, globalScripts, organizationScripts)
}
