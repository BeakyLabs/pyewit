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
func (l *lab) seedLogin(id int, scripts []string) {
	run(l.t, l.admin, fmt.Sprintf(`SET ROLE forgia_migrator;
 DO $old$
 DECLARE pw text:='obsolete-'||gen_random_uuid();
 BEGIN
 EXECUTE format('CREATE ROLE forgia_%[1]d LOGIN NOINHERIT PASSWORD %%L',pw);
 UPDATE forgia.organizations SET state='ready',secret=pw WHERE id=%[1]d;
 END $old$;
 GRANT CONNECT ON DATABASE forgia TO forgia_%[1]d;
 CREATE SCHEMA org_%[1]d;
 CREATE TABLE org_%[1]d.history(version int PRIMARY KEY,checksum text NOT NULL);
 GRANT USAGE ON SCHEMA org_%[1]d TO forgia_%[1]d;`, id)+batch(fmt.Sprint("org_", id), scripts)+fmt.Sprintf(`
 GRANT SELECT ON identity TO forgia_%d;
 UPDATE forgia.installation SET compatible=true;
 RESET ROLE`, id))
}

func (l *lab) oldLogin() *sql.DB {
	t := l.t
	var pw string
	must(t, l.app.QueryRow("SELECT credential FROM forgia.directory WHERE id=1").Scan(&pw))
	old := connect(t, l.cfg, "forgia_1", pw)
	old.SetMaxIdleConns(0)
	return old
}

func (l *lab) legacy() {
	t := l.t
	run(t, l.admin, "SET ROLE forgia_migrator;"+batch("forgia", globalScripts[:2])+"RESET ROLE")
	l.seedLogin(1, organizationScripts[:1])
	old := l.oldLogin()
	run(t, l.admin, "SET ROLE forgia_migrator;"+batch("forgia", globalScripts)+"ALTER TABLE forgia.installation ADD CONSTRAINT no_marker CHECK(key_check IS NULL); RESET ROLE")
	denied(t, l.migrate(globalScripts, organizationScripts[:1]))
	denied(t, old.Ping())
	run(t, l.admin, "ALTER TABLE forgia.installation DROP CONSTRAINT no_marker")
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
	l.driftA(true)
	l.success()
	l.driftA(false)
	run(t, l.admin, "UPDATE forgia.organizations SET sealed=decode('00','hex') WHERE id=1")
	l.success()
	expect(t, l.admin, "SELECT count(*) FROM pg_roles WHERE rolname='forgia_1' AND rolcanlogin", 0)
	_ = l.secret(2)
	l.unavailable()
	_, err := l.admin.Exec("UPDATE forgia.organizations SET sealed=$1 WHERE id=1", encrypted)
	must(t, err)
	l.success()
	run(t, l.admin, "UPDATE forgia.organizations SET generation=generation+1 WHERE id=1")
	l.unavailable()
	run(t, l.admin, "UPDATE forgia.organizations SET generation=generation-1 WHERE id=1")
	l.fileFailures(m)
	l.rotate(m)
	l.revocation(pw)
	run(t, l.admin, "REVOKE USAGE ON SCHEMA org_1 FROM forgia_1")
	l.success()
	l.success()
	l.unavailable()
	run(t, l.admin, "UPDATE forgia.organizations SET suspended=false WHERE id=1")
	l.success()
}

func (l *lab) fileFailures(m master) {
	t := l.t
	path := m.path()
	f, err := os.Open(path)
	must(t, err)
	must(t, f.Close())
	_, err = readKey(f)
	denied(t, err)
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
	run(t, l.admin, "ALTER TABLE forgia.installation RENAME key_check TO missing")
	denied(t, check(l.app))
	run(t, l.admin, "ALTER TABLE forgia.installation RENAME missing TO key_check")
	run(t, l.admin, "UPDATE forgia.installation SET key_check=NULL")
	denied(t, l.migrate(globalScripts, organizationScripts))
	_, err := l.admin.Exec("UPDATE forgia.installation SET key_check=$1", first.proof)
	must(t, err)
	t.Setenv("FORGIA_MASTER_ROTATE_FROM", "invalid")
	denied(t, l.migrate(globalScripts, organizationScripts))
	t.Setenv("FORGIA_MASTER_ROTATE_FROM", "1")
	l.transitionFailures()
	// Abort at publication. Neither the old envelope nor its version may change.
	run(t, l.admin, "ALTER TABLE forgia.installation ADD CONSTRAINT old_only CHECK(key_version=1)")
	denied(t, l.migrate(globalScripts, organizationScripts))
	expect(t, l.admin, "SELECT key_version FROM forgia.installation", 1)
	run(t, l.admin, "ALTER TABLE forgia.installation DROP CONSTRAINT old_only")
	run(t, l.admin, "UPDATE forgia.organizations SET sealed=decode('10','hex') WHERE id=1")
	denied(t, l.migrate(globalScripts, organizationScripts))
	_, err = l.admin.Exec("UPDATE forgia.organizations SET sealed=$1 WHERE id=1", prior)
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
	run(t, l.admin, "UPDATE forgia.organizations SET suspended=true WHERE id=1")
	l.blockedRotation()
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
	expect(t, l.admin, "SELECT count(*) FROM pg_roles WHERE rolname='forgia_1' AND rolcanlogin", 1)
}

func (l *lab) transitionFailures() {
	t := l.t
	// A deferred trigger rejects COMMIT, after all envelopes were rewritten.
	run(t, l.admin, `SET ROLE forgia_migrator;
 CREATE FUNCTION forgia.stop_rotation() RETURNS trigger LANGUAGE plpgsql AS $$
 BEGIN RAISE EXCEPTION 'fixture abort'; END $$;
 CREATE CONSTRAINT TRIGGER stop AFTER UPDATE OF key_version ON forgia.installation DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION forgia.stop_rotation();
 RESET ROLE`)
	denied(t, l.migrate(globalScripts, organizationScripts))
	expect(t, l.admin, "SELECT key_version FROM forgia.installation", 1)
	run(t, l.admin, "DROP TRIGGER stop ON forgia.installation; DROP FUNCTION forgia.stop_rotation()")
}

func (l *lab) blockedRotation() {
	t := l.t
	run(t, l.admin, "UPDATE forgia.organizations SET reissue=true WHERE id=1")
	for _, predicate := range []string{"NOT isolating", "generation=1"} {
		run(t, l.admin, "ALTER TABLE forgia.organizations ADD CONSTRAINT refuse CHECK ("+predicate+") NOT VALID")
		denied(t, l.migrate(globalScripts, organizationScripts))
		denied(t, check(l.app))
		expect(t, l.admin, "SELECT generation FROM forgia.organizations WHERE id=1 AND reissue", 1)
		run(t, l.admin, "ALTER TABLE forgia.organizations DROP CONSTRAINT refuse")
	}
}

// The Python fixture restores the actual registry dump to a separate database
// and advances the live key. Only the archived version can recover a login.
func TestRestored(t *testing.T) {
	if !*integration || os.Getenv("FORGIA_TEST_RESTORE") != "yes" {
		t.Skip("requires disposable restore")
	}
	cfg, err := endpoint()
	must(t, err)
	copyCfg := cfg
	copyCfg.Database = "recovery"
	restored := connect(t, copyCfg, "forgia_app", os.Getenv("FORGIA_APP_PASSWORD"))
	ctx := context.Background()
	var old master
	must(t, old.read(ctx, restored))
	current := old
	current.version++
	newer, err := os.ReadFile(current.path())
	must(t, err)
	t.Run("wrong version", func(t *testing.T) {
		t.Setenv("FORGIA_KEY_DIR", t.TempDir())
		must(t, os.WriteFile(old.path(), newer, 0600))
		_, e := login(ctx, restored, 1)
		denied(t, e)
	})
	secret, err := login(ctx, restored, 1)
	must(t, err)
	tenant := connect(t, cfg, "forgia_1", secret)
	expect(t, tenant, "SELECT organization_id FROM org_1.identity", 1)
}
