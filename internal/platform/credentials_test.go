package platform

import (
	"context"
	"database/sql"
	"fmt"
	"os"
	"path/filepath"
	"testing"
)

// Reconstruct only the old test boundary. The original owner created the
// login and retained a reusable plaintext value in the directory.
func (l *lab) legacy() {
	t := l.t
	run(t, l.admin, `SET ROLE forgia_migrator;`+batch("forgia", globalScripts[:2])+`
 DO $old$
 DECLARE pw text:='obsolete-'||gen_random_uuid();
 BEGIN
 EXECUTE format('CREATE ROLE forgia_1 LOGIN NOINHERIT PASSWORD %L',pw);
 UPDATE forgia.organizations SET state='ready',secret=pw WHERE id=1;
 END $old$;
 GRANT CONNECT ON DATABASE forgia TO forgia_1;
 CREATE SCHEMA org_1;
 CREATE TABLE org_1.history(version int PRIMARY KEY,checksum text NOT NULL);
 GRANT USAGE ON SCHEMA org_1 TO forgia_1;`+batch("org_1", organizationScripts[:1])+`
 GRANT SELECT ON org_1.identity TO forgia_1;
 UPDATE forgia.installation SET compatible=true;
 RESET ROLE`)
	var pw string
	must(t, l.app.QueryRow("SELECT credential FROM forgia.directory WHERE id=1").Scan(&pw))
	old := connect(t, l.cfg, "forgia_1", pw)
	old.SetMaxIdleConns(0)
	must(t, l.migrate(globalScripts, organizationScripts[:1]))
	denied(t, old.Ping())
	expect(t, l.admin, "SELECT count(*) FROM information_schema.columns WHERE table_schema='forgia' AND column_name IN ('secret','credential')", 0)
}

func (l *lab) secret(id int64) string {
	pw, err := login(context.Background(), l.app, id)
	must(l.t, err)
	return pw
}

func (l *lab) unavailable() {
	denied(l.t, l.store.Within(context.Background(), 1, 1, func(*sql.Tx) error { l.t.Fatal("unenforced credential boundary"); return nil }))
}

func (l *lab) secrets() {
	t := l.t
	ctx := context.Background()
	var m master
	must(t, m.read(ctx, l.app))
	must(t, m.load(false))
	pw := l.secret(1)
	if pw == l.secret(2) {
		t.Fatal("shared password")
	}
	var encrypted []byte
	must(t, l.admin.QueryRow("SELECT sealed FROM forgia.organizations WHERE id=1").Scan(&encrypted))
	for _, q := range []string{
		"UPDATE forgia.organizations SET sealed=set_byte(sealed,4,get_byte(sealed,4)#1) WHERE id=1",
		"UPDATE forgia.organizations SET sealed=(SELECT sealed FROM forgia.organizations WHERE id=2) WHERE id=1",
	} {
		run(t, l.admin, q)
		l.unavailable()
		_ = l.secret(2)
	}
	run(t, l.admin, "UPDATE forgia.organizations SET sealed=decode('00','hex') WHERE id=1")
	l.unavailable()
	_, err := l.admin.Exec("UPDATE forgia.organizations SET sealed=$1 WHERE id=1", encrypted)
	must(t, err)
	run(t, l.admin, "UPDATE forgia.organizations SET generation=generation+1 WHERE id=1")
	l.unavailable()
	run(t, l.admin, "UPDATE forgia.organizations SET generation=generation-1 WHERE id=1")
	l.fileFailures(m)
	l.rotate(m)
	l.revocation(pw)
}

func (l *lab) fileFailures(m master) {
	t := l.t
	path := m.path()
	original, err := os.ReadFile(path)
	must(t, err)
	must(t, os.Rename(path, path+".offline"))
	l.unavailable()
	denied(t, check(l.app))
	denied(t, l.migrate(globalScripts, organizationScripts))
	if _, err = os.Stat(path); !os.IsNotExist(err) {
		t.Fatal("regenerated missing key")
	}
	must(t, os.WriteFile(path, randomBytes(32), 0600))
	denied(t, l.migrate(globalScripts, organizationScripts))
	must(t, os.WriteFile(path, original[:5], 0600))
	denied(t, m.load(false))
	must(t, os.Chmod(path, 0644))
	denied(t, m.load(false))
	must(t, os.Rename(path+".offline", path))
	l.success()
	t.Run("inaccessible", func(t *testing.T) {
		t.Setenv("FORGIA_KEY_DIR", "")
		denied(t, m.load(true))
		t.Setenv("FORGIA_KEY_DIR", filepath.Join(t.TempDir(), "absent"))
		denied(t, m.load(true))
	})
}

func (l *lab) rotate(first master) {
	t := l.t
	ctx := context.Background()
	var prior []byte
	must(t, l.admin.QueryRow("SELECT sealed FROM forgia.organizations WHERE id=1").Scan(&prior))
	password := l.secret(1)
	t.Setenv("FORGIA_MASTER_ROTATE_FROM", "1")
	// Abort at publication. Neither the old envelope nor its version may change.
	run(t, l.admin, "ALTER TABLE forgia.installation ADD CONSTRAINT old_only CHECK(key_version=1)")
	denied(t, l.migrate(globalScripts, organizationScripts))
	expect(t, l.admin, "SELECT key_version FROM forgia.installation", 1)
	run(t, l.admin, "ALTER TABLE forgia.installation DROP CONSTRAINT old_only")
	run(t, l.admin, "UPDATE forgia.organizations SET sealed=decode('10','hex') WHERE id=1")
	denied(t, l.migrate(globalScripts, organizationScripts))
	_, err := l.admin.Exec("UPDATE forgia.organizations SET sealed=$1 WHERE id=1", prior)
	must(t, err)
	l.success()
	l.success()
	expect(t, l.admin, "SELECT key_version FROM forgia.installation", 2)
	var current master
	must(t, current.read(ctx, l.app))
	must(t, current.load(false))
	_, err = current.decrypt(1, 1, prior)
	denied(t, err)
	restored, err := first.decrypt(1, 1, prior)
	must(t, err)
	if string(restored) != password || l.secret(1) != password {
		t.Fatal("wrong restored login")
	}
	l.masterFaults(current)
}

func (l *lab) masterFaults(m master) {
	t := l.t
	ctx := context.Background()
	c, err := l.app.Conn(ctx)
	must(t, err)
	must(t, c.Close())
	_, err = loadMaster(ctx, c, nil)
	denied(t, err)
	_, err = m.rotate(ctx, c, nil)
	denied(t, err)
	tx, err := l.admin.Begin()
	must(t, err)
	defer func() { _ = tx.Rollback() }()
	must(t, m.rewrap(ctx, tx, m, 3))
	denied(t, m.rewrap(ctx, tx, m, 99))
	must(t, tx.Rollback())
	t.Run("cannot create next", func(t *testing.T) {
		t.Setenv("FORGIA_KEY_DIR", "")
		_, err := m.rotate(ctx, c, nil)
		denied(t, err)
	})
}

func (l *lab) revocation(pw string) {
	t := l.t
	b := l.secret(2)
	old := connect(t, l.cfg, "forgia_1", pw)
	old.SetMaxIdleConns(0)
	run(t, l.admin, "UPDATE forgia.organizations SET suspended=true,reissue=true WHERE id=1")
	l.unavailable()
	l.success()
	denied(t, old.Ping())
	expect(t, l.admin, "SELECT generation FROM forgia.organizations WHERE id=1 AND state='failed'", 2)
	l.driftA(true)
	run(t, l.admin, "UPDATE forgia.organizations SET suspended=false,reissue=true WHERE id=1")
	l.success()
	l.unavailable()
	expect(t, l.admin, "SELECT count(*) FROM pg_roles WHERE rolname='forgia_1' AND rolcanlogin", 0)
	l.driftA(false)
	l.success()
	denied(t, old.Ping())
	if l.secret(1) == pw || l.secret(2) != b {
		t.Fatal("wrong rotation scope")
	}
	expect(t, l.login(1), "SELECT value FROM org_1.records WHERE id=1", 11)
	run(t, l.admin, "ALTER ROLE forgia_1 NOLOGIN; UPDATE forgia.organizations SET reissue=true WHERE id=1")
	l.success()
	l.unavailable()
	run(t, l.admin, "ALTER ROLE forgia_1 LOGIN")
	l.success()
	expect(t, l.admin, fmt.Sprintf("SELECT count(*) FROM pg_roles WHERE rolname='forgia_%d' AND rolcanlogin", 1), 1)
}
