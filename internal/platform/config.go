// Package platform validates the database endpoint without opening a connection.
package platform

import (
	"errors"
	"net"
	"os"
	"strconv"
	"strings"
)

// Validate checks the host and port syntax only.
func Validate() error {
	host, port, err := net.SplitHostPort(os.Getenv("FORGIA_DB_ADDRESS"))
	if err != nil || host == "" || strings.ContainsAny(host, "@/ \t\r\n") {
		return errors.New("FORGIA_DB_ADDRESS must contain host:port")
	}
	number, err := strconv.ParseUint(port, 10, 16)
	if err != nil || number == 0 {
		return errors.New("FORGIA_DB_ADDRESS port must be 1..65535")
	}
	return nil
}
