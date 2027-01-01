package platform

import (
	"bufio"
	"context"
	"database/sql"
	"fmt"
	"os"
	"os/exec"
	"strings"
	"syscall"
	"time"
)

func (l *lab) driftA(broken bool) {
	value := checksums(organizationScripts)[0]
	if broken {
		value = "fault"
	}
	_, err := l.admin.Exec("UPDATE org_1.history SET checksum=$1 WHERE version=1", value)
	must(l.t, err)
}

func (l *lab) waitFor(query string) {
	for i := 0; i < 200; i++ {
		var ok bool
		must(l.t, l.admin.QueryRow(query).Scan(&ok))
		if ok {
			return
		}
		time.Sleep(10 * time.Millisecond)
	}
	l.t.Fatal("did not observe blocked session")
}

func (l *lab) startServer() func() {
	t := l.t
	file := os.Getenv("PYEWIT_TEST_SERVER")
	if file == "" {
		return func() {}
	}
	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	t.Cleanup(cancel)
	cmd := exec.CommandContext(ctx, file, "serve")
	cmd.Env = []string{"PYEWIT_WEB_ADDRESS=127.0.0.1:0", "PYEWIT_DB_PASSWORD=" + os.Getenv("PYEWIT_APP_PASSWORD")}
	for _, key := range []string{"PYEWIT_DB_ADDRESS", "PYEWIT_DB_TLS", "PYEWIT_DB_CA", "PYEWIT_KEY_DIR", "OBSERVED", "GOCOVERDIR"} {
		if value, ok := os.LookupEnv(key); ok {
			cmd.Env = append(cmd.Env, key+"="+value)
		}
	}
	pipe, err := cmd.StdoutPipe()
	must(t, err)
	must(t, cmd.Start())
	first, err := bufio.NewReader(pipe).ReadString('\n')
	must(t, err)
	if !strings.HasPrefix(first, "platform started 127.0.0.1:") {
		t.Fatal("server unavailable")
	}
	return func() { must(t, cmd.Process.Signal(syscall.SIGTERM)); must(t, cmd.Wait()) }
}

func (l *lab) suspendedWriter(ctx context.Context) func() {
	t := l.t
	lock, err := l.admin.BeginTx(ctx, nil)
	must(t, err)
	t.Cleanup(func() { _ = lock.Rollback() })
	_, err = lock.Exec("SELECT value FROM org_1.records WHERE id=4 FOR UPDATE")
	must(t, err)
	done := make(chan error, 1)
	go func() {
		done <- l.store.Within(ctx, 1, 1, func(tx *sql.Tx) error {
			_, err := tx.Exec("UPDATE org_1.records SET value=value+1 WHERE id=4")
			return err
		})
	}()
	l.waitFor("SELECT EXISTS(SELECT FROM pg_stat_activity WHERE usename='pyewit_1' AND cardinality(pg_blocking_pids(pid))>0)")
	return func() {
		must(t, lock.Commit())
		denied(t, <-done)
		expect(t, l.admin, "SELECT value FROM org_1.records WHERE id=4", 300)
	}
}

func (l *lab) oldSessions(ctx context.Context, a *sql.DB) func() {
	t := l.t
	c, err := a.Conn(ctx)
	must(t, err)
	_, err = c.ExecContext(ctx, "PREPARE read_a AS SELECT value FROM org_1.records WHERE id=1; PREPARE write_a AS UPDATE org_1.records SET value=value WHERE id=1; EXECUTE read_a; EXECUTE write_a")
	must(t, err)
	prepared, err := c.PrepareContext(ctx, "SELECT value FROM org_1.records WHERE id=$1")
	must(t, err)
	var n int
	must(t, prepared.QueryRow(1).Scan(&n))
	tx, err := a.BeginTx(ctx, nil)
	must(t, err)
	_, err = tx.Exec("UPDATE org_1.records SET value=101 WHERE id=2; DECLARE remaining CURSOR FOR SELECT value FROM org_1.records WHERE id>=3 ORDER BY id")
	must(t, err)
	must(t, tx.QueryRow("FETCH NEXT FROM remaining").Scan(&n))
	if n != 200 {
		t.Fatal("cursor fixture")
	}
	update, err := tx.Prepare("UPDATE org_1.records SET value=201 WHERE id=$1")
	must(t, err)
	_, err = update.Exec(3)
	must(t, err)
	return func() {
		for _, q := range []string{"SELECT * FROM org_1.records", "UPDATE org_1.records SET value=0", "EXECUTE read_a", "EXECUTE write_a"} {
			_, e := c.ExecContext(ctx, q)
			denied(t, e)
		}
		denied(t, prepared.QueryRow(1).Scan(&n))
		denied(t, tx.QueryRow("FETCH NEXT FROM remaining").Scan(&n))
		_, e := update.Exec(3)
		denied(t, e)
		denied(t, tx.Commit())
		expect(t, l.admin, "SELECT sum(value) FROM org_1.records WHERE id IN (2,3)", 300)
		_ = prepared.Close()
		_ = c.Close()
	}
}

func (l *lab) isolation() {
	t := l.t
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	a := l.login(1)
	run(t, a, "INSERT INTO org_1.records VALUES(2,100),(3,200),(4,300)")
	sessions := l.oldSessions(ctx, a)
	writer := l.suspendedWriter(ctx)
	l.driftA(true)
	// Race new physical logins against the fence, without reusing pooled sessions.
	a.SetMaxIdleConns(0)
	started := make(chan error, 1)
	stop := make(chan struct{})
	done := make(chan struct{})
	go func() {
		defer close(done)
		started <- a.PingContext(ctx)
		for {
			select {
			case <-stop:
				return
			case <-ctx.Done():
				return
			default:
				_ = a.PingContext(ctx)
			}
		}
	}()
	must(t, <-started)
	err := l.migrate(globalScripts, organizationScripts)
	close(stop)
	<-done
	must(t, err)
	must(t, check(l.app))
	shutdown := l.startServer()
	defer shutdown()
	expect(t, l.admin, "SELECT count(*) FROM pg_stat_activity WHERE usename='pyewit_1'", 0)
	expect(t, l.admin, "SELECT count(*) FROM pg_roles WHERE rolname='pyewit_1' AND NOT rolcanlogin AND NOT pg_has_role('pyewit_migrator',oid,'USAGE')", 1)
	denied(t, a.Ping())
	sessions()
	writer()
	denied(t, l.store.Within(ctx, 1, 1, nil))
	must(t, l.store.Within(ctx, 2, 2, func(tx *sql.Tx) error {
		_, e := tx.Exec("UPDATE org_2.records SET value=value WHERE id=1")
		return e
	}))
	forbidden(t, l.login(2), "SELECT * FROM org_1.records")
	l.driftA(false)
	l.success()
	expect(t, a, "SELECT value FROM org_1.records WHERE id=1", 11)
	run(t, a, "DELETE FROM org_1.records WHERE id>1")
	l.uncertain()
}

func (l *lab) uncertain() {
	t := l.t
	a := l.login(1)
	run(t, a, "BEGIN; UPDATE org_1.records SET value=77 WHERE id=1; PREPARE TRANSACTION 'tenant_pending'")
	l.driftA(true)
	denied(t, l.migrate(globalScripts, organizationScripts))
	denied(t, check(l.app))
	expect(t, l.admin, "SELECT count(*) FROM pg_prepared_xacts WHERE owner='pyewit_1'", 1)
	expect(t, l.admin, "SELECT count(*) FROM pyewit.organizations WHERE id=1 AND isolating", 1)
	denied(t, l.migrate(globalScripts, organizationScripts))
	// Only the test coordinator knows this transaction must be rolled back.
	run(t, l.admin, "ROLLBACK PREPARED 'tenant_pending'")
	l.success()
	l.driftA(false)
	l.success()
	expect(t, l.admin, "SELECT value FROM org_1.records WHERE id=1", 11)
	run(t, l.admin, "REVOKE ADMIN OPTION FOR pyewit_1 FROM pyewit_migrator")
	l.driftA(true)
	denied(t, l.migrate(globalScripts, organizationScripts))
	denied(t, check(l.app))
	run(t, l.admin, "GRANT pyewit_1 TO pyewit_migrator WITH ADMIN TRUE, INHERIT FALSE, SET FALSE")
	l.success()
	l.driftA(false)
	l.success()
	l.interruptedDrain()
	l.lostConnection()
}

func (l *lab) interruptedDrain() {
	t := l.t
	l.driftA(true)
	// Hold confirmation after NOLOGIN commits. Exercise both timeout and loss.
	run(t, l.admin, `SET ROLE pyewit_migrator;
 CREATE FUNCTION pyewit.pause_confirmation() RETURNS trigger LANGUAGE plpgsql AS $$
 BEGIN IF OLD.isolating AND NOT NEW.isolating THEN SET LOCAL lock_timeout='50ms'; PERFORM pg_advisory_xact_lock(724010); END IF; RETURN NEW; END $$;
 CREATE TRIGGER pause BEFORE UPDATE ON pyewit.organizations FOR EACH ROW EXECUTE FUNCTION pyewit.pause_confirmation(); RESET ROLE`)
	lock, err := l.admin.Begin()
	must(t, err)
	defer func() { _ = lock.Rollback() }()
	_, err = lock.Exec("SELECT pg_advisory_xact_lock(724010)")
	must(t, err)
	denied(t, l.migrate(globalScripts, organizationScripts))
	denied(t, check(l.app))
	expect(t, l.admin, "SELECT count(*) FROM pyewit.organizations WHERE isolating AND id=1", 1)
	run(t, l.admin, "SET ROLE pyewit_migrator; CREATE OR REPLACE FUNCTION pyewit.pause_confirmation() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF OLD.isolating AND NOT NEW.isolating THEN PERFORM pg_advisory_xact_lock(724010); END IF; RETURN NEW; END $$; RESET ROLE")
	done := make(chan error, 1)
	go func() { done <- l.migrate(globalScripts, organizationScripts) }()
	where := " FROM pg_stat_activity WHERE usename='pyewit_migrator' AND wait_event='advisory'"
	l.waitFor(fmt.Sprintf("SELECT EXISTS(SELECT %s)", where))
	run(t, l.admin, "SELECT pg_terminate_backend(pid,2000)"+where)
	denied(t, <-done)
	denied(t, check(l.app))
	must(t, lock.Rollback())
	run(t, l.admin, "DROP TRIGGER pause ON pyewit.organizations; DROP FUNCTION pyewit.pause_confirmation()")
	l.driftA(false)
	l.success()
}

// The publication transaction and organization lookup must fail closed even
// when their reserved connection has already been lost.
func (l *lab) lostConnection() {
	ctx := context.Background()
	c, err := l.app.Conn(ctx)
	must(l.t, err)
	must(l.t, c.Close())
	denied(l.t, publish(c, globalScripts, organizationScripts))
	denied(l.t, master{}.migrateOne(ctx, c, 1, organizationScripts))
}
