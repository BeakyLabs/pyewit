package platform

import (
	"context"
	"crypto/sha256"
	"database/sql"
	_ "embed"
	"fmt"
	"os"
	"strings"

	"github.com/lib/pq"
)

//go:embed sql/001_global.sql
var initial string

//go:embed sql/002_directory.sql
var directory string

//go:embed sql/001_organization.sql
var identity string

//go:embed sql/002_organization.sql
var creationTime string

//go:embed sql/global.sql
var bootstrap string

//go:embed sql/prepare.sql
var prepare string

//go:embed sql/isolation.sql
var isolation string

//go:embed sql/directory.sql
var compatible string

//go:embed sql/003_fence.sql
var fencing string

//go:embed sql/fence.sql
var fence string

//go:embed sql/drain.sql
var drain string

//go:embed sql/004_credentials.sql
var vault string

//go:embed sql/before_credentials.sql
var beforeCredentials string

//go:embed sql/005_holds.sql
var holds string

var globalScripts = []string{initial, directory, fencing, vault, holds}
var organizationScripts = []string{identity, creationTime}

func checksums(scripts []string) pq.StringArray {
	sums := make(pq.StringArray, len(scripts))
	for i := 0; i < len(scripts); i++ {
		sums[i] = fmt.Sprintf("%x", sha256.Sum256([]byte(scripts[i])))
	}
	return sums
}

// Only embedded scripts and generated identifiers enter this batch. PostgreSQL
// executes each simple-query message as one implicit transaction, ledger included.
func batch(schema string, scripts []string) string {
	sums := checksums(scripts)
	var b strings.Builder
	fmt.Fprintf(&b, "SET LOCAL search_path=%s,pg_catalog; DO $migrate$ DECLARE legacy_holds bigint[]; legacy_resume bigint[]; BEGIN\n", schema)
	for i := 0; i < len(scripts); i++ {
		script := scripts[i]
		// Capture permissions only when applying 004. Its original bytes and
		// ledger entry must remain valid for installations already at 004.
		if script == vault {
			script = beforeCredentials + script
		}
		fmt.Fprintf(&b, `IF (SELECT count(*) FROM history) < %[1]d THEN
 %[2]s
 INSERT INTO history VALUES(%[1]d,'%[3]s');
 ELSIF NOT EXISTS(SELECT FROM history WHERE version=%[1]d AND checksum='%[3]s') THEN
 RAISE EXCEPTION 'incompatible migration';
 END IF;
`, i+1, script, sums[i])
	}
	fmt.Fprintf(&b, "IF (SELECT count(*) FROM history) <> %d THEN RAISE EXCEPTION 'missing migration'; END IF; END $migrate$;", len(scripts))
	return b.String()
}

type session interface {
	QueryRowContext(context.Context, string, ...any) *sql.Row
	ExecContext(context.Context, string, ...any) (sql.Result, error)
}

func verify(s session, global, tenant []string) error {
	var ok int
	if err := s.QueryRowContext(context.Background(), isolation).Scan(&ok); err != nil {
		return errDatabase
	}
	ctx := context.Background()
	if err := s.QueryRowContext(ctx, compatible, checksums(global), checksums(tenant)).Scan(&ok); err != nil {
		return errDatabase
	}
	var m master
	if err := m.read(ctx, s); err != nil {
		return errDatabase
	}
	return m.load(false)
}

func check(db *sql.DB) error {
	if verify(db, globalScripts, organizationScripts) != nil {
		return errDatabase
	}
	return nil
}

// One physical session owns the lock until the short-lived migrator closes.
// A lost session cannot reconnect and silently continue without the lock.
func upgrade(conn *sql.Conn, global, tenant []string) error {
	ctx := context.Background()
	var ok int
	if err := conn.QueryRowContext(ctx, isolation+" AND current_user='forgia_migrator'").Scan(&ok); err != nil {
		return errDatabase
	}
	if _, err := conn.ExecContext(ctx, "SELECT pg_advisory_lock(724009);"+bootstrap+batch("forgia", global)+"UPDATE forgia.installation SET compatible=false;"); err != nil {
		return errDatabase
	}
	var ids pq.Int64Array
	if err := conn.QueryRowContext(ctx, "SELECT array_agg(id ORDER BY id) FROM forgia.organizations WHERE state <> 'pending'").Scan(&ids); err != nil {
		return errDatabase
	}
	m, err := loadMaster(ctx, conn, ids)
	if err != nil {
		return errDatabase
	}
	for i := 0; i < len(ids); i++ {
		if err := m.migrateOne(ctx, conn, ids[i], tenant); err != nil {
			return errDatabase
		}
	}
	return publish(conn, global, tenant)
}

func publish(conn *sql.Conn, global, tenant []string) error {
	ctx := context.Background()
	tx, err := conn.BeginTx(ctx, nil)
	if err != nil {
		return errDatabase
	}
	defer rollback(tx)
	if _, err := tx.ExecContext(ctx, "UPDATE forgia.installation SET compatible=true,tenant_version=$1", checksums(tenant)); err != nil {
		return errDatabase
	}
	if verify(tx, global, tenant) != nil {
		return errDatabase
	}
	return tx.Commit()
}

func (m master) migrateOne(ctx context.Context, s session, id int64, scripts []string) error {
	var box []byte
	var unfinished, reissue bool
	var generation int64
	if err := s.QueryRowContext(ctx, "SELECT isolating,reissue,generation,sealed FROM forgia.organizations WHERE id=$1", id).Scan(&unfinished, &reissue, &generation, &box); err != nil {
		return errDatabase
	}
	if unfinished {
		if _, err := s.ExecContext(ctx, fmt.Sprintf(drain, id)); err != nil {
			return errDatabase
		}
	}
	if generation == 0 || reissue {
		if err := m.replace(ctx, s, id, generation); err != nil {
			return errDatabase
		}
	} else {
		// A history repair alone cannot authorize an unreadable credential.
		_, err := m.decrypt(id, generation, box)
		if err != nil {
			fmt.Fprintln(os.Stderr, "organization credential unavailable", id)
			return isolate(ctx, s, id)
		}
	}
	return applySchema(ctx, s, id, scripts)
}

func (m master) replace(ctx context.Context, s session, id, generation int64) error {
	if generation > 0 {
		if err := isolate(ctx, s, id); err != nil {
			return errDatabase
		}
	}
	return m.issue(ctx, s, id, generation)
}

func applySchema(ctx context.Context, s session, id int64, scripts []string) error {
	schema := fmt.Sprintf("org_%d", id)
	sqlText := fmt.Sprintf(prepare, id) + batch(schema, scripts) + fmt.Sprintf(`
 DO $validate$ BEGIN
 IF (SELECT organization_id FROM identity) IS DISTINCT FROM %d THEN RAISE EXCEPTION 'wrong organization'; END IF;
 END $validate$;
 GRANT USAGE ON SCHEMA org_%[1]d TO forgia_%[1]d;
 GRANT SELECT ON identity TO forgia_%[1]d;
 UPDATE forgia.organizations SET state='ready',reactivate=false WHERE id=%[1]d;`, id)
	if _, err := s.ExecContext(ctx, sqlText); err == nil {
		return nil
	}
	fmt.Fprintln(os.Stderr, "organization unavailable", id)
	return isolate(ctx, s, id)
}

func isolate(ctx context.Context, s session, id int64) error {
	if _, err := s.ExecContext(ctx, fmt.Sprintf(fence, id)); err != nil {
		return errDatabase
	}
	_, err := s.ExecContext(ctx, fmt.Sprintf(drain, id))
	return err
}
