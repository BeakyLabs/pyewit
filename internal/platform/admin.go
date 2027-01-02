package platform

import (
	"context"
	"database/sql"
	"github.com/BeakyLabs/pyewit/internal/shared"
	"github.com/lib/pq"
)

// Only the explicit administrative process can enroll or replace a key.
// One physical session owns the migration lock until this process exits.
type adminSession struct{ *sql.Conn }

func Admin(args []string) error {
	if args[0] == "check" && len(args) > 1 {
		return shared.Command("platform", args)
	}
	if args[0] == "owner" {
		return shared.Manage("platform", args, nil)
	}
	cfg, err := credentials("pyewit_migrator")
	if err != nil {
		return errDatabase
	}
	db := open(cfg)
	defer release(db)
	conn, err := db.Conn(context.Background())
	if err != nil {
		return errDatabase
	}
	defer release(conn)
	a := adminSession{conn}
	if a.reserve() != nil {
		return errDatabase
	}
	return shared.Manage("platform", args, a)
}
func (a adminSession) reserve() error {
	ctx := context.Background()
	var ok int
	if err := a.QueryRowContext(ctx, "SELECT 1 WHERE pg_try_advisory_lock(724009)").Scan(&ok); err != nil {
		return errDatabase
	}
	return a.QueryRowContext(ctx, isolation+" AND current_user='pyewit_migrator'").Scan(&ok)
}

// An unreadable, missing or ambiguous identity can never match a valid UUID.
func (a adminSession) Installation() string {
	var id string
	if a.QueryRowContext(context.Background(), "SELECT (SELECT installation_id FROM pyewit.installation)").Scan(&id) != nil {
		return ""
	}
	return id
}

func (a adminSession) Check(key []byte, version int64) error {
	ctx := context.Background()
	if version == 0 {
		var ok int
		return a.QueryRowContext(ctx, `SELECT 1 WHERE NOT EXISTS (
   SELECT FROM pg_namespace WHERE nspname NOT LIKE 'pg\_%' AND nspname NOT IN ('information_schema','public'))
   AND NOT EXISTS (SELECT FROM pg_roles WHERE rolname ~ '^pyewit_[0-9]+$')
   AND NOT EXISTS (SELECT FROM pg_class WHERE relnamespace='public'::regnamespace)
   AND NOT EXISTS (SELECT FROM pg_proc WHERE pronamespace='public'::regnamespace)
   AND NOT EXISTS (SELECT FROM pg_type WHERE typnamespace='public'::regnamespace)`).Scan(&ok)
	}
	var m master
	if m.read(ctx, a) != nil || version != m.version {
		return errDatabase
	}
	return m.bind(key, false)
}
func (a adminSession) Enroll(key []byte) error {
	ctx := context.Background()
	if _, err := a.ExecContext(ctx, checkpoint(globalScripts, organizationScripts)); err != nil {
		return errDatabase
	}
	return a.register(key)
}
func (a adminSession) register(key []byte) error {
	ctx := context.Background()
	var m master
	if err := m.read(ctx, a); err != nil {
		return errDatabase
	}
	_ = m.bind(key, true)
	if err := a.QueryRowContext(ctx, "UPDATE pyewit.installation SET key_check=$1 WHERE key_check IS NULL AND key_version=1 RETURNING key_version", m.proof).Scan(&m.version); err != nil {
		return errDatabase
	}
	m.remind(0)
	return nil
}
func (a adminSession) Change(old, next []byte, from int64) error {
	ctx := context.Background()
	var m master
	if err := m.read(ctx, a); err != nil {
		return errDatabase
	}
	if m.version == from+1 {
		return m.bind(next, false)
	}
	if m.version != from || m.bind(old, false) != nil {
		return errDatabase
	}
	var ids pq.Int64Array
	if err := a.QueryRowContext(ctx, "SELECT array_agg(id ORDER BY id) FROM pyewit.organizations WHERE generation>0").Scan(&ids); err != nil {
		return errDatabase
	}
	return m.rotate(ctx, a.Conn, ids, next)
}
