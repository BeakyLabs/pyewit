package platform

import (
	"context"
	"database/sql"
	"fmt"
	"os"
	"path/filepath"
	"testing"
)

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
	must(t, l.admin.QueryRow("SELECT sealed FROM pyewit.organizations WHERE id=1").Scan(&encrypted))
	for _, q := range []string{
		"UPDATE pyewit.organizations SET sealed=set_byte(sealed,4,get_byte(sealed,4)#1) WHERE id=1",
		"UPDATE pyewit.organizations SET sealed=(SELECT sealed FROM pyewit.organizations WHERE id=2) WHERE id=1",
	} {
		run(t, l.admin, q)
		l.unavailable()
		_ = l.secret(2)
	}
	l.driftA(true)
	l.success()
	l.driftA(false)
	run(t, l.admin, "UPDATE pyewit.organizations SET sealed=decode('00','hex') WHERE id=1")
	l.success()
	expect(t, l.admin, "SELECT count(*) FROM pg_roles WHERE rolname='pyewit_1' AND rolcanlogin", 0)
	_ = l.secret(2)
	l.unavailable()
	_, err := l.admin.Exec("UPDATE pyewit.organizations SET sealed=$1 WHERE id=1", encrypted)
	must(t, err)
	l.success()
	run(t, l.admin, "UPDATE pyewit.organizations SET generation=generation+1 WHERE id=1")
	l.unavailable()
	run(t, l.admin, "UPDATE pyewit.organizations SET generation=generation-1 WHERE id=1")
	l.fileFailures(m)
	l.rotate(m)
	l.revocation(pw)
	run(t, l.admin, "REVOKE USAGE ON SCHEMA org_1 FROM pyewit_1")
	l.success()
	l.success()
	l.unavailable()
	run(t, l.admin, "UPDATE pyewit.organizations SET suspended=false WHERE id=1")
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
	offline := t.TempDir() + "/offline"
	must(t, os.Remove(path))
	must(t, os.Symlink(offline, path))
	denied(t, m.load(false))
	must(t, os.Remove(path))
	must(t, os.WriteFile(path, original[:5], 0400))
	denied(t, l.migrate(globalScripts, organizationScripts))
	must(t, os.Remove(path))
	must(t, os.WriteFile(path+".offline", original, 0400))
	l.unavailable()
	denied(t, check(l.app))
	denied(t, l.migrate(globalScripts, organizationScripts))
	if _, err = os.Stat(path); !os.IsNotExist(err) {
		t.Fatal("regenerated missing key")
	}
	must(t, os.WriteFile(path, randomBytes(32), 0400))
	denied(t, l.migrate(globalScripts, organizationScripts))
	must(t, os.Remove(path))
	must(t, os.WriteFile(path, original[:5], 0400))
	denied(t, m.load(false))
	must(t, os.Remove(path))
	must(t, os.Symlink(path+".offline", path))
	denied(t, m.load(false))
	must(t, os.Remove(path))
	must(t, os.Link(path+".offline", path))
	denied(t, m.load(false))
	must(t, os.Remove(path))
	must(t, os.Rename(path+".offline", path))
	info, err := os.Stat(path)
	must(t, err)
	if keyFile(info, -1, os.Getegid()) || keyFile(info, os.Geteuid(), -1) {
		t.Fatal("foreign owner accepted")
	}
	for _, mode := range []os.FileMode{0600, 0644} {
		must(t, os.Chmod(path, mode))
		denied(t, m.load(false))
	}
	must(t, os.Chmod(path, 0400))
	l.success()
	t.Run("dedicated storage", func(t *testing.T) {
		dir := t.TempDir()
		t.Setenv("PYEWIT_KEY_DIR", dir)
		must(t, os.Chmod(dir, 0750))
		denied(t, m.load(false))
		denied(t, l.migrate(globalScripts, organizationScripts))
		must(t, os.Chmod(dir, 0700))
		if privateDirectory(dir, -1) || !m.validStorage(true) {
			t.Fatal("wrong owner or mode")
		}
		must(t, os.WriteFile(m.path(), randomBytes(32), 0400))
		if !m.validStorage(true) {
			t.Fatal("retry blocked")
		}
		must(t, os.Rename(m.path(), m.path()+".foreign"))
		if m.validStorage(true) {
			t.Fatal("foreign key accepted")
		}
	})
	l.success()
	t.Run("inaccessible", func(t *testing.T) {
		t.Setenv("PYEWIT_KEY_DIR", "")
		denied(t, m.load(true))
		t.Setenv("PYEWIT_KEY_DIR", filepath.Join(t.TempDir(), "absent"))
		denied(t, m.load(true))
	})
}

func (l *lab) rotate(first master) {
	t := l.t
	ctx := context.Background()
	var prior []byte
	must(t, l.admin.QueryRow("SELECT sealed FROM pyewit.organizations WHERE id=1").Scan(&prior))
	password := l.secret(1)
	run(t, l.admin, "ALTER TABLE pyewit.installation RENAME key_check TO missing")
	denied(t, check(l.app))
	run(t, l.admin, "ALTER TABLE pyewit.installation RENAME missing TO key_check")
	run(t, l.admin, "UPDATE pyewit.installation SET key_check=NULL")
	denied(t, l.migrate(globalScripts, organizationScripts))
	_, err := l.admin.Exec("UPDATE pyewit.installation SET key_check=$1", first.proof)
	must(t, err)
	for _, value := range []string{"invalid", "1"} {
		t.Setenv("PYEWIT_MASTER_ROTATE_FROM", value)
		l.success()
		expect(t, l.admin, "SELECT key_version FROM pyewit.installation", 1)
	}
	denied(t, l.rotateSQL("invalid"))
	denied(t, l.rotateSQL("0"))
	must(t, l.withMigrator(func(c *sql.Conn) error {
		_, lockErr := c.ExecContext(ctx, "SELECT pg_advisory_lock(724009)")
		must(t, lockErr)
		denied(t, l.rotateSQL("1"))
		return nil
	}))
	l.transitionFailures()
	// Abort at publication. Neither the old envelope nor its version may change.
	run(t, l.admin, "ALTER TABLE pyewit.installation ADD CONSTRAINT old_only CHECK(key_version=1)")
	denied(t, l.rotateSQL("1"))
	expect(t, l.admin, "SELECT key_version FROM pyewit.installation", 1)
	run(t, l.admin, "ALTER TABLE pyewit.installation DROP CONSTRAINT old_only")
	run(t, l.admin, "UPDATE pyewit.organizations SET sealed=decode('10','hex') WHERE id=1")
	denied(t, l.rotateSQL("1"))
	_, err = l.admin.Exec("UPDATE pyewit.organizations SET sealed=$1 WHERE id=1", prior)
	must(t, err)
	must(t, l.rotateSQL("1"))
	must(t, l.rotateSQL("1"))
	denied(t, l.rotateSQL("invalid"))
	l.success()
	expect(t, l.admin, "SELECT key_version FROM pyewit.installation", 2)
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
	_, err = loadMaster(ctx, c)
	denied(t, err)
	err = m.rotate(ctx, c, nil, randomBytes(32))
	denied(t, err)
	tx, err := l.admin.Begin()
	must(t, err)
	defer func() { _ = tx.Rollback() }()
	must(t, m.rewrap(ctx, tx, m, 3))
	denied(t, m.rewrap(ctx, tx, m, 99))
	must(t, tx.Rollback())
	t.Run("cannot create next", func(t *testing.T) {
		t.Setenv("PYEWIT_KEY_DIR", "")
		err := m.rotate(ctx, c, nil, randomBytes(32))
		denied(t, err)
	})
}

func (l *lab) revocation(pw string) {
	t := l.t
	b := l.secret(2)
	old := connect(t, l.cfg, "pyewit_1", pw)
	old.SetMaxIdleConns(0)
	run(t, l.admin, "UPDATE pyewit.organizations SET suspended=true WHERE id=1")
	l.blockedRotation()
	l.unavailable()
	l.success()
	denied(t, old.Ping())
	expect(t, l.admin, "SELECT generation FROM pyewit.organizations WHERE id=1 AND state='failed'", 2)
	l.driftA(true)
	run(t, l.admin, "UPDATE pyewit.organizations SET suspended=false,reissue=true WHERE id=1")
	l.success()
	l.unavailable()
	expect(t, l.admin, "SELECT count(*) FROM pg_roles WHERE rolname='pyewit_1' AND rolcanlogin", 0)
	l.driftA(false)
	l.success()
	denied(t, old.Ping())
	if l.secret(1) == pw || l.secret(2) != b {
		t.Fatal("wrong rotation scope")
	}
	expect(t, l.login(1), "SELECT value FROM org_1.records WHERE id=1", 11)
	run(t, l.admin, "ALTER ROLE pyewit_1 NOLOGIN; UPDATE pyewit.organizations SET reissue=true WHERE id=1")
	l.success()
	l.unavailable()
	run(t, l.admin, "ALTER ROLE pyewit_1 LOGIN")
	l.success()
	expect(t, l.admin, "SELECT count(*) FROM pg_roles WHERE rolname='pyewit_1' AND rolcanlogin", 1)
}

// Exercise rewrapping independently of migrations. This fixture owns the
// disposable installation and never supplies a request via the environment.
func (l *lab) rotateSQL(from string) error {
	return l.withMigrator(func(c *sql.Conn) error {
		ctx := context.Background()
		var v int64
		if _, err := fmt.Sscan(from, &v); err != nil {
			return err
		}
		action := adminSession{c}
		if err := action.reserve(); err != nil {
			return err
		}
		var m master
		must(l.t, m.read(ctx, c))
		if v > 0 && v+1 == m.version {
			return m.load(false)
		}
		old, err := os.ReadFile(m.path())
		must(l.t, err)
		next := randomBytes(32)
		if err = action.Change(old, next, v); err != nil {
			return err
		}
		must(l.t, os.Remove(m.path()))
		return os.WriteFile(m.path(), next, 0400)
	})
}

func (l *lab) transitionFailures() {
	t := l.t
	// A deferred trigger rejects COMMIT, after all envelopes were rewritten.
	run(t, l.admin, `SET ROLE pyewit_migrator;
 CREATE FUNCTION pyewit.stop_rotation() RETURNS trigger LANGUAGE plpgsql AS $$
 BEGIN RAISE EXCEPTION 'fixture abort'; END $$;
 CREATE CONSTRAINT TRIGGER stop AFTER UPDATE OF key_version ON pyewit.installation DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION pyewit.stop_rotation();
 RESET ROLE`)
	denied(t, l.rotateSQL("1"))
	expect(t, l.admin, "SELECT key_version FROM pyewit.installation", 1)
	run(t, l.admin, "DROP TRIGGER stop ON pyewit.installation; DROP FUNCTION pyewit.stop_rotation()")
}

func (l *lab) blockedRotation() {
	t := l.t
	run(t, l.admin, "UPDATE pyewit.organizations SET reissue=true WHERE id=1")
	for _, predicate := range []string{"NOT isolating", "generation=1"} {
		run(t, l.admin, "ALTER TABLE pyewit.organizations ADD CONSTRAINT refuse CHECK ("+predicate+") NOT VALID")
		denied(t, l.migrate(globalScripts, organizationScripts))
		denied(t, check(l.app))
		expect(t, l.admin, "SELECT generation FROM pyewit.organizations WHERE id=1 AND reissue", 1)
		run(t, l.admin, "ALTER TABLE pyewit.organizations DROP CONSTRAINT refuse")
	}
}

// The Python fixture restores the actual registry dump to a separate database
// and advances the live key. Only the archived version can recover a login.
func TestRestored(t *testing.T) {
	if !*integration || os.Getenv("PYEWIT_TEST_RESTORE") != "yes" {
		t.Skip("requires disposable restore")
	}
	cfg, err := endpoint()
	must(t, err)
	l := lab{t: t, cfg: cfg}
	saved, err := os.ReadFile(master{}.path())
	must(t, err)
	must(t, l.rotateSQL("2"))
	copyCfg := cfg
	copyCfg.Database = "recovery"
	restored := connect(t, copyCfg, "pyewit_app", os.Getenv("PYEWIT_APP_PASSWORD"))
	ctx := context.Background()
	var old master
	must(t, old.read(ctx, restored))
	current := old
	current.version++
	newer, err := os.ReadFile(current.path())
	must(t, err)
	t.Run("wrong version", func(t *testing.T) {
		t.Setenv("PYEWIT_KEY_DIR", t.TempDir())
		must(t, os.WriteFile(old.path(), newer, 0400))
		_, e := login(ctx, restored, 1)
		denied(t, e)
	})
	t.Setenv("PYEWIT_KEY_DIR", t.TempDir())
	must(t, os.WriteFile(old.path(), saved, 0400))
	secret, err := login(ctx, restored, 1)
	must(t, err)
	tenant := connect(t, cfg, "pyewit_1", secret)
	expect(t, tenant, "SELECT organization_id FROM org_1.identity", 1)
}
