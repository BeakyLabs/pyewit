package platform

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"io"
	"os"

	"github.com/lib/pq"
)

// Store holds the trusted installation pool. Each checkout reserves one
// organization session slot until the transaction and its login are closed.
type Store struct {
	registry *sql.DB
	endpoint pq.Config
}

// Within binds an already authorized organization to one requested resource.
// The callback must use this transaction for all module-owned writes.
func (s *Store) Within(ctx context.Context, authorized, target int64, work func(*sql.Tx) error) error {
	if authorized <= 0 || authorized != target {
		return errDatabase
	}
	slot, err := s.registry.Conn(ctx)
	if err != nil {
		return errDatabase
	}
	defer release(slot)
	cfg := s.endpoint
	cfg.User = fmt.Sprintf("forgia_%d", target)
	if err = slot.QueryRowContext(ctx, "SELECT credential FROM forgia.directory WHERE id=$1 AND state='ready'", target).Scan(&cfg.Password); err != nil {
		return errDatabase
	}
	tenant := open(cfg)
	defer release(tenant)
	tx, err := tenant.BeginTx(ctx, nil)
	if err != nil {
		return errDatabase
	}
	defer rollback(tx)
	schema := fmt.Sprintf("org_%d", target)
	var id int64
	if tx.QueryRowContext(ctx, "SELECT organization_id FROM "+schema+".identity WHERE current_user=$1", cfg.User).Scan(&id) != nil || id != target {
		return errDatabase
	}
	if err = work(tx); err != nil {
		return err
	}
	return tx.Commit()
}

// A rollback after Commit is a no-op. No failed session returns to a tenant pool.
func rollback(tx *sql.Tx) {
	if err := tx.Rollback(); err != nil && !errors.Is(err, sql.ErrTxDone) {
		fmt.Fprintln(os.Stderr, "database rollback failed")
	}
}
func release(resource io.Closer) {
	if err := resource.Close(); err != nil {
		fmt.Fprintln(os.Stderr, "database close failed")
	}
}
