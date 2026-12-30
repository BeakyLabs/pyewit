package platform

import (
	"context"
	"database/sql"
	"fmt"
	"os"
	"path/filepath"
	"strconv"
	"syscall"
)

// Rewrap every credential (including disabled accounts) and publish its key
// version atomically. Never replace the database marker on a missing key.
func (m master) rewrap(ctx context.Context, tx *sql.Tx, next master, id int64) error {
	var generation int64
	var sealed []byte
	if err := tx.QueryRowContext(ctx, "SELECT generation,sealed FROM forgia.organizations WHERE id=$1 FOR UPDATE", id).Scan(&generation, &sealed); err != nil {
		return err
	}
	if generation == 0 {
		return nil
	}
	password, err := m.decrypt(id, generation, sealed)
	if err != nil {
		return errDatabase
	}
	_, err = tx.ExecContext(ctx, "UPDATE forgia.organizations SET sealed=$1 WHERE id=$2", next.seal(id, generation, password), id)
	return err
}

func (m master) rotate(ctx context.Context, conn *sql.Conn, ids []int64) (master, error) {
	next := master{installation: m.installation, version: m.version + 1}
	if err := next.load(true); err != nil {
		return master{}, err
	}
	tx, err := conn.BeginTx(ctx, nil)
	if err != nil {
		return master{}, err
	}
	defer rollback(tx)
	for i := 0; i < len(ids); i++ {
		if err = m.rewrap(ctx, tx, next, ids[i]); err != nil {
			return master{}, err
		}
	}
	if _, err = tx.ExecContext(ctx, "UPDATE forgia.installation SET key_version=$1,key_check=$2", next.version, next.proof); err != nil {
		return master{}, err
	}
	if err = tx.Commit(); err != nil {
		return master{}, errDatabase
	}
	next.remind(m.version)
	return next, nil
}

func (m master) remind(previous int64) {
	fmt.Fprintf(os.Stderr, "Platform %s master key %d -> %d: back up the new version separately and retain versions needed by existing backups\n", m.installation, previous, m.version)
}

func privateDirectory(dir string, uid int) bool {
	info, err := os.Lstat(dir)
	return err == nil && info.Mode() == os.ModeDir|0700 && int(info.Sys().(*syscall.Stat_t).Uid) == uid
}

// Only an empty directory or a retry of this installation may start a key set.
func (m master) validStorage(initial bool) bool {
	dir := os.Getenv("FORGIA_KEY_DIR")
	if !privateDirectory(dir, os.Geteuid()) {
		return false
	}
	if !initial {
		return true
	}
	entries, err := os.ReadDir(dir)
	return err == nil && (len(entries) == 0 || len(entries) == 1 && entries[0].Name() == filepath.Base(m.path()))
}

func loadMaster(ctx context.Context, conn *sql.Conn, ids []int64) (master, error) {
	var m master
	if err := conn.QueryRowContext(ctx, metadata+`
 WHERE key_check IS NOT NULL OR (key_version=1 AND NOT EXISTS
 (SELECT FROM forgia.organizations WHERE sealed IS NOT NULL))`).Scan(&m.installation, &m.version, &m.proof); err != nil {
		return m, err
	}
	initial := m.proof == nil
	if !m.validStorage(initial) {
		return m, errDatabase
	}
	if err := m.load(initial); err != nil {
		return m, err
	}
	if initial {
		var version int64
		if err := conn.QueryRowContext(ctx, `UPDATE forgia.installation SET key_check=$1
 WHERE key_version=1 AND key_check IS NULL AND NOT EXISTS (SELECT FROM forgia.organizations WHERE sealed IS NOT NULL)
 RETURNING key_version`, m.proof).Scan(&version); err != nil {
			return m, err
		}
		m.remind(0)
	}
	return m.requested(ctx, conn, ids, os.Getenv("FORGIA_MASTER_ROTATE_FROM"))
}

func (m master) requested(ctx context.Context, conn *sql.Conn, ids []int64, from string) (master, error) {
	if from == strconv.FormatInt(m.version, 10) {
		return m.rotate(ctx, conn, ids)
	}
	if from != "" && from != strconv.FormatInt(m.version-1, 10) {
		return master{}, errDatabase
	}
	return m, nil
}

func (m master) issue(ctx context.Context, s session, id, generation int64) error {
	password := []byte(randPassword())
	_, err := s.ExecContext(ctx, "SELECT forgia.install_login($1,$2,$3,$4)", id, generation, m.seal(id, generation+1, password), verifier(string(password)))
	return err
}

func randPassword() string {
	return fmt.Sprintf("tenant-login-%x", randomBytes(32))
}
