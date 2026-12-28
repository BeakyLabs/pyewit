package platform

import (
	"context"
	"database/sql"
	"errors"
	"flag"
	"fmt"
	"os"
	"strings"
	"sync"
	"syscall"
	"testing"
	"time"

	"github.com/lib/pq"
)

var integration = flag.Bool("postgres", false, "use only a disposable test cluster")
var scale = flag.Bool("scale", false, "include scale workload")

type lab struct {
	t                                *testing.T
	admin, app, provision, scheduler *sql.DB
	cfg                              pq.Config
	store                            Store
}

func must(t *testing.T, err error) {
	t.Helper()
	if err != nil {
		t.Fatalf("unexpected failure: %T", err)
	}
}

func denied(t *testing.T, err error) {
	t.Helper()
	if err == nil {
		t.Fatal("expected rejection")
	}
}

func connect(t *testing.T, cfg pq.Config, user, secret string) *sql.DB {
	cfg.User = user
	cfg.Password = secret
	db := open(cfg)
	t.Cleanup(func() {
		err := db.Close()
		// The migration deliberately disconnects tenant backends. TLS can report
		// the peer's close when pq sends Terminate on a still-idle socket.
		if user == "forgia_1" || user == "forgia_2" {
			if errors.Is(err, syscall.EPIPE) || errors.Is(err, syscall.ECONNRESET) {
				return
			}
		}
		must(t, err)
	})
	must(t, db.Ping())
	return db
}

func run(t *testing.T, db *sql.DB, query string) {
	t.Helper()
	_, err := db.Exec(query)
	must(t, err)
}

func expect(t *testing.T, db *sql.DB, q string, want int) {
	t.Helper()
	var n int
	must(t, db.QueryRow(q).Scan(&n))
	if n != want {
		t.Fatalf("wrong result %d, want %d", n, want)
	}
}

func forbidden(t *testing.T, db *sql.DB, queries ...string) {
	t.Helper()
	for _, q := range queries {
		_, err := db.Exec(q)
		var pg *pq.Error
		if !errors.As(err, &pg) || pg.Code != "42501" {
			t.Fatalf("expected insufficient_privilege for %s", q)
		}
	}
}

func fixture(t *testing.T) *lab {
	cfg, err := endpoint()
	must(t, err)
	role := func(name string) *sql.DB {
		return connect(t, cfg, "forgia_"+name, os.Getenv("FORGIA_"+strings.ToUpper(name)+"_PASSWORD"))
	}
	l := &lab{t: t, cfg: cfg, admin: connect(t, cfg, "postgres", os.Getenv("FORGIA_TEST_ADMIN")), app: role("app"), provision: role("provision"), scheduler: role("scheduler")}
	l.store = Store{l.app, cfg}
	return l
}

func (l *lab) migrate(g, o []string) error {
	cfg := l.cfg
	cfg.User = "forgia_migrator"
	cfg.Password = os.Getenv("FORGIA_MIGRATOR_PASSWORD")
	db := open(cfg)
	defer func() { must(l.t, db.Close()) }()
	conn, err := db.Conn(context.Background())
	if err != nil {
		return err
	}
	defer func() { _ = conn.Close() }()
	return upgrade(conn, g, o)
}

func (l *lab) success() {
	l.t.Helper()
	must(l.t, l.migrate(globalScripts, organizationScripts))
	must(l.t, check(l.app))
}

func (l *lab) login(id int) *sql.DB {
	var secret string
	must(l.t, l.app.QueryRow("SELECT credential FROM forgia.directory WHERE id=$1", id).Scan(&secret))
	return connect(l.t, l.cfg, fmt.Sprint("forgia_", id), secret)
}

func (l *lab) initialize() {
	t := l.t
	denied(t, check(l.app))
	run(t, l.admin, "ALTER ROLE forgia_migrator NOCREATEROLE")
	denied(t, l.migrate(globalScripts, organizationScripts))
	run(t, l.admin, "ALTER ROLE forgia_migrator CREATEROLE")
	// Upgrade from the actual first migration in both namespaces.
	run(t, l.admin, "SET ROLE forgia_migrator;"+bootstrap+batch("forgia", globalScripts[:1])+"RESET ROLE")
	expect(t, l.admin, "SELECT count(*) FROM forgia.organizations", 0)
	run(t, l.provision, "INSERT INTO forgia.organizations(id) VALUES(1),(2),(3); SELECT forgia.activate(1)")
	must(t, l.migrate(globalScripts, organizationScripts[:1]))
	expect(t, l.admin, "SELECT count(*) FROM org_1.history", 1)
	denied(t, check(l.app))
	run(t, l.provision, "SELECT forgia.activate(1); SELECT forgia.activate(2)")
	done := make(chan error, 2)
	for range 2 {
		go func() { done <- l.migrate(globalScripts, organizationScripts) }()
	}
	must(t, <-done)
	must(t, <-done)
	l.success()
	expect(t, l.admin, "SELECT count(*) FROM org_1.history", 2)
	expect(t, l.admin, "SELECT count(*) FROM forgia.organizations WHERE state='pending' AND id=3 AND secret IS NULL AND to_regnamespace('org_3') IS NULL AND to_regrole('forgia_3') IS NULL", 1)
	expect(t, l.app, "SELECT count(*) FROM forgia.directory WHERE state='ready'", 2)
}

func (l *lab) privileges() {
	t := l.t
	forbidden(t, l.app, "SELECT * FROM forgia.organizations", "UPDATE forgia.installation SET compatible=true", "SELECT forgia.activate(3)", "SELECT * FROM org_1.identity")
	forbidden(t, l.scheduler, "SELECT * FROM forgia.directory", "SELECT * FROM org_2.identity", "CREATE SCHEMA unsafe")
	forbidden(t, l.provision, "UPDATE forgia.organizations SET state='ready'", "SELECT * FROM forgia.directory", "CREATE ROLE unsafe", "SELECT * FROM org_1.identity")
	for _, id := range []int{1, 2} {
		run(t, l.admin, fmt.Sprintf("SET ROLE forgia_migrator; CREATE TABLE org_%[1]d.records(id int PRIMARY KEY,value int); GRANT SELECT,INSERT,UPDATE,DELETE ON org_%[1]d.records TO forgia_%[1]d; RESET ROLE", id))
	}
	// Existing own objects survive upgrades. Later objects receive no implicit rights.
	l.success()
	a, b := l.login(1), l.login(2)
	run(t, l.admin, "SET ROLE forgia_migrator; CREATE TABLE org_1.private(id int); CREATE SEQUENCE org_2.private; RESET ROLE")
	run(t, a, "INSERT INTO org_1.records VALUES (1,10)")
	run(t, b, "INSERT INTO org_2.records VALUES (1,20)")
	forbidden(t, a, "SELECT * FROM org_2.records", "DELETE FROM org_2.records", "SET ROLE forgia_2", "CREATE TEMP TABLE escape(id int)", "UPDATE org_1.identity SET organization_id=2", "SELECT * FROM org_1.history", "SELECT * FROM org_1.private", "SELECT * FROM forgia.directory")
	forbidden(t, b, "SELECT * FROM org_1.records", "INSERT INTO org_1.records VALUES(2,1)", "SELECT nextval('org_2.private')")
	run(t, a, "SET search_path=org_2,pg_catalog")
	forbidden(t, a, "UPDATE org_2.records SET value=0")
	expect(t, a, "SELECT value FROM org_1.records", 10)
	expect(t, b, "SELECT value FROM org_2.records", 20)
}

func (l *lab) unsafeGrants() {
	t := l.t
	for _, pair := range [][2]string{
		{"GRANT USAGE ON SCHEMA org_2 TO forgia_1", "REVOKE USAGE ON SCHEMA org_2 FROM forgia_1"},
		{"GRANT SELECT ON org_1.records TO PUBLIC", "REVOKE SELECT ON org_1.records FROM PUBLIC"},
		{"GRANT SELECT(id) ON org_1.records TO forgia_2", "REVOKE SELECT(id) ON org_1.records FROM forgia_2"},
		{"GRANT pg_read_all_data TO forgia_1", "REVOKE pg_read_all_data FROM forgia_1"},
		{"GRANT UPDATE ON org_1.identity TO forgia_1", "REVOKE UPDATE ON org_1.identity FROM forgia_1"},
		{"GRANT INSERT(secret) ON forgia.organizations TO forgia_provision", "REVOKE INSERT(secret) ON forgia.organizations FROM forgia_provision"},
		{"GRANT TEMP ON DATABASE forgia TO PUBLIC", "REVOKE TEMP ON DATABASE forgia FROM PUBLIC"},
		{"ALTER DEFAULT PRIVILEGES FOR ROLE forgia_migrator GRANT SELECT ON TABLES TO PUBLIC", "ALTER DEFAULT PRIVILEGES FOR ROLE forgia_migrator REVOKE SELECT ON TABLES FROM PUBLIC"},
	} {
		run(t, l.admin, pair[0])
		denied(t, check(l.app))
		denied(t, l.migrate(globalScripts, organizationScripts))
		run(t, l.admin, pair[1])
		must(t, check(l.app))
	}
}

func (l *lab) transactions() {
	t := l.t
	ctx := context.Background()
	fail := func(*sql.Tx) error { t.Fatal("unexpected access"); return nil }
	for _, ids := range [][2]int64{{0, 1}, {1, 2}, {3, 3}, {99, 99}} {
		denied(t, l.store.Within(ctx, ids[0], ids[1], fail))
	}
	denied(t, l.store.Within(ctx, 1, 1, func(tx *sql.Tx) error {
		_, err := tx.Exec("UPDATE org_1.records SET value=0")
		must(t, err)
		_, err = tx.Exec("SELECT * FROM org_2.records")
		return err
	}))
	expect(t, l.admin, "SELECT value FROM org_1.records", 10)
	run(t, l.admin, "ALTER ROLE forgia_1 NOLOGIN")
	denied(t, l.store.Within(ctx, 1, 1, fail))
	l.success()
	expect(t, l.app, "SELECT count(*) FROM forgia.directory WHERE state='failed' AND id=1", 1)
	run(t, l.admin, "ALTER ROLE forgia_1 LOGIN")
	l.success()
	run(t, l.admin, "REVOKE SELECT ON org_1.identity FROM forgia_1")
	denied(t, l.store.Within(ctx, 1, 1, fail))
	run(t, l.admin, "GRANT SELECT ON org_1.identity TO forgia_1; UPDATE org_1.identity SET organization_id=2")
	denied(t, l.store.Within(ctx, 1, 1, fail))
	run(t, l.admin, "UPDATE org_1.identity SET organization_id=1")
	l.app.SetMaxOpenConns(1)
	defer l.app.SetMaxOpenConns(24)
	must(t, l.store.Within(ctx, 1, 1, func(tx *sql.Tx) error {
		deadline, cancel := context.WithTimeout(ctx, 25*time.Millisecond)
		defer cancel()
		denied(t, l.store.Within(deadline, 2, 2, fail))
		_, err := tx.Exec("UPDATE org_1.records SET value=value+1; SET application_name='session_one'")
		return err
	}))
	var workers sync.WaitGroup
	for i := range 12 {
		workers.Go(func() {
			id := int64(1 + i%2)
			if err := l.store.Within(ctx, id, id, func(tx *sql.Tx) error {
				var value int
				if err := tx.QueryRow(fmt.Sprintf("SELECT value FROM org_%d.records WHERE current_setting('application_name')<>'session_one'", id)).Scan(&value); err != nil {
					return err
				}
				if value != map[int64]int{1: 11, 2: 20}[id] {
					return errors.New("wrong organization")
				}
				return nil
			}); err != nil {
				t.Error(err)
			}
		})
	}
	workers.Wait()
	if l.app.Stats().InUse != 0 || l.app.Stats().WaitCount == 0 {
		t.Fatal("checkout leak or missing backpressure")
	}
}

func TestPostgreSQL(t *testing.T) {
	if !*integration {
		t.Skip("requires disposable test database")
	}
	l := fixture(t)
	l.initialize()
	l.privileges()
	l.unsafeGrants()
	l.transactions()
	l.disconnect()
	l.isolation()
	l.drift()
	l.interrupt()
	l.faults()
	if *scale {
		l.benchmark()
	}
}

func (l *lab) drift() {
	t := l.t
	for _, g := range [][]string{{initial}, {initial, directory + " "}} {
		denied(t, l.migrate(g, organizationScripts))
		expect(t, l.admin, "SELECT count(*) FROM forgia.history", len(globalScripts))
	}
	run(t, l.admin, "UPDATE forgia.history SET checksum='fault' WHERE version=1")
	denied(t, check(l.app))
	denied(t, l.migrate(globalScripts, organizationScripts))
	_, err := l.admin.Exec("UPDATE forgia.history SET checksum=$1 WHERE version=1", checksums(globalScripts)[0])
	must(t, err)
	for _, scripts := range [][]string{{identity}, {identity, creationTime + " "}} {
		must(t, l.migrate(globalScripts, scripts))
		expect(t, l.admin, "SELECT count(*) FROM forgia.organizations WHERE state='failed'", 2)
		l.success()
	}
	a := l.login(1)
	run(t, l.admin, "UPDATE org_1.history SET checksum='fault' WHERE version=2")
	l.success()
	expect(t, l.app, "SELECT count(*) FROM forgia.directory WHERE id=1 AND state='failed' AND credential IS NULL", 1)
	denied(t, a.Ping())
	denied(t, l.store.Within(context.Background(), 1, 1, nil))
	must(t, l.store.Within(context.Background(), 2, 2, func(tx *sql.Tx) error {
		_, err := tx.Exec("UPDATE org_2.records SET value=value+1")
		return err
	}))
	_, err = l.admin.Exec("UPDATE org_1.history SET checksum=$1 WHERE version=2", checksums(organizationScripts)[1])
	must(t, err)
	l.success()
	expect(t, a, "SELECT value FROM org_1.records", 11)
	expect(t, l.admin, "SELECT value FROM org_2.records", 21)
}

func (l *lab) interrupt() {
	t := l.t
	// Hold the second schema's ledger until the first is committed.
	run(t, l.admin, "ALTER TABLE org_1.identity DROP COLUMN created_at; ALTER TABLE org_2.identity DROP COLUMN created_at; DELETE FROM org_1.history WHERE version=2; DELETE FROM org_2.history WHERE version=2")
	lock, err := l.admin.Begin()
	must(t, err)
	defer func() { _ = lock.Rollback() }()
	_, err = lock.Exec("LOCK org_2.history IN ACCESS EXCLUSIVE MODE")
	must(t, err)
	done := make(chan error, 1)
	go func() { done <- l.migrate(globalScripts, organizationScripts) }()
	var killed bool
	for i := 0; i < 150 && !killed; i++ {
		time.Sleep(20 * time.Millisecond)
		must(t, l.admin.QueryRow("SELECT coalesce(bool_or(pg_terminate_backend(pid)),false) FROM pg_stat_activity WHERE usename='forgia_migrator' AND wait_event_type='Lock' AND wait_event='relation'").Scan(&killed))
	}
	if !killed {
		t.Fatal("did not interrupt migrator")
	}
	denied(t, <-done)
	must(t, lock.Rollback())
	denied(t, check(l.app))
	expect(t, l.admin, "SELECT count(*) FROM org_1.history", 2)
	expect(t, l.admin, "SELECT count(*) FROM org_2.history", 1)
	l.success()
	expect(t, l.admin, "SELECT count(*) FROM org_2.history", 2)
}

func (l *lab) faults() {
	t := l.t
	// A broken directory and a failed final checkpoint are global errors.
	run(t, l.admin, "ALTER TABLE forgia.organizations RENAME COLUMN state TO damaged")
	denied(t, l.migrate(globalScripts, organizationScripts))
	run(t, l.admin, "ALTER TABLE forgia.organizations RENAME COLUMN damaged TO state; ALTER TABLE forgia.installation ADD CONSTRAINT unavailable CHECK (NOT compatible) NOT VALID")
	denied(t, l.migrate(globalScripts, organizationScripts))
	run(t, l.admin, "ALTER TABLE forgia.installation DROP CONSTRAINT unavailable; SET ROLE forgia_migrator; CREATE SCHEMA org_999; RESET ROLE")
	denied(t, l.migrate(globalScripts, organizationScripts))
	denied(t, check(l.app))
	run(t, l.admin, "DROP SCHEMA org_999")
	l.success()
}

func (l *lab) workload(count int, mixed bool) {
	t := l.t
	start := time.Now()
	plans := count
	if mixed {
		plans = 500
	}
	var workers sync.WaitGroup
	tasks := make(chan int)
	for range 48 {
		workers.Go(func() {
			for i := range tasks {
				err := l.cycle(count, i, mixed)
				if err != nil {
					t.Error(err)
					continue
				}
			}
		})
	}
	peak := 0
	for i := range plans {
		tasks <- i
		if i%20 == 0 {
			var n int
			must(t, l.admin.QueryRow("SELECT count(*) FROM pg_stat_activity WHERE usename ~ '^forgia_[0-9]+$' AND state IN ('active','idle in transaction')").Scan(&n))
			peak = max(peak, n)
		}
	}
	close(tasks)
	workers.Wait()
	if l.app.Stats().InUse != 0 || peak > 24 || l.app.Stats().OpenConnections > 24 {
		t.Fatal("connection budget exceeded")
	}
	t.Logf("schemas=%d mixed=%t cycles=%d elapsed=%v waits=%d peak=%d", count, mixed, plans, time.Since(start), l.app.Stats().WaitCount, peak)
}

func (l *lab) benchmark() {
	t := l.t
	for _, count := range []int{100, 500, 1000} {
		start := time.Now()
		run(t, l.admin, fmt.Sprintf("INSERT INTO forgia.organizations(id,state) SELECT n,'activating' FROM generate_series(3,%d) n ON CONFLICT(id) DO UPDATE SET state='activating' WHERE organizations.state='pending'", count))
		l.success()
		expect(t, l.app, "SELECT count(*) FROM forgia.directory WHERE state='ready'", count)
		run(t, l.admin, fmt.Sprintf(`SET ROLE forgia_migrator;
 DO $seed$ BEGIN FOR i IN 1..%d LOOP
 IF to_regclass('org_'||i||'.samples') IS NULL THEN
 EXECUTE format('CREATE TABLE org_%%s.samples(cycle int,step int,owner int,PRIMARY KEY(cycle,step))',i);
 EXECUTE format('INSERT INTO org_%%s.samples SELECT 0,j,%%s FROM generate_series(1,%%s) j',i,i,CASE WHEN i<=4 THEN 5000 ELSE 100 END);
 EXECUTE format('GRANT SELECT,INSERT ON org_%%s.samples TO forgia_%%s',i,i);
 END IF;
 END LOOP; END $seed$; RESET ROLE`, count))
		t.Logf("schemas=%d preparation=%v", count, time.Since(start))
		l.workload(count, false)
		l.workload(count, true)
		run(t, l.admin, fmt.Sprintf(`DO $verify$ DECLARE n int; h int; total int:=0; hot int:=0; BEGIN
 FOR i IN 1..%[1]d LOOP
 EXECUTE format('SELECT count(*) FILTER(WHERE cycle=%[1]d),count(*) FILTER(WHERE cycle=0) FROM org_%%s.samples WHERE owner=%%s',i,i) INTO n,h;
 IF h<>(CASE WHEN i<=4 THEN 5000 ELSE 100 END) THEN RAISE EXCEPTION 'history lost'; END IF;
 total:=total+n; IF i<=4 THEN hot:=hot+n; END IF;
 END LOOP;
 IF total<>500 OR hot<>400 THEN RAISE EXCEPTION 'write count mismatch'; END IF;
 END $verify$`, count))
	}
	run(t, l.admin, "UPDATE org_501.history SET checksum='fault' WHERE version=1")
	l.success()
	expect(t, l.app, "SELECT count(*) FROM forgia.directory WHERE state='ready'", 999)
	_, err := l.admin.Exec("UPDATE org_501.history SET checksum=$1 WHERE version=1", checksums(organizationScripts)[0])
	must(t, err)
	l.success()
	expect(t, l.app, "SELECT count(*) FROM forgia.directory WHERE state='ready'", 1000)
}

func (l *lab) cycle(count, i int, mixed bool) error {
	id := i + 1
	if mixed {
		id = 1 + i%4
		if i%5 == 0 {
			id = 5 + (i/5)%(count-4)
		}
	}
	return l.store.Within(context.Background(), int64(id), int64(id), func(tx *sql.Tx) error {
		var observed int
		if !mixed {
			err := tx.QueryRow(fmt.Sprintf("SELECT organization_id,pg_sleep(0.005) FROM org_%d.identity", id)).Scan(&observed, new(any))
			if observed != id {
				return errors.New("wrong schema")
			}
			return err
		}
		q := fmt.Sprintf("INSERT INTO org_%d.samples VALUES ($1,$2,$3)", id)
		if _, err := tx.Exec(q, count, i, id); err != nil {
			return err
		}
		err := tx.QueryRow(fmt.Sprintf("SELECT owner FROM org_%d.samples WHERE cycle=$1 AND step=$2", id), count, i).Scan(&observed)
		if observed != id {
			return errors.New("wrong owner")
		}
		return err
	})
}

func (l *lab) disconnect() {
	t := l.t
	ctx := context.Background()
	// Terminate a real transaction before rollback, then verify its write was lost.
	denied(t, l.store.Within(ctx, 1, 1, func(tx *sql.Tx) error {
		var pid int
		must(t, tx.QueryRow("UPDATE org_1.records SET value=44 RETURNING pg_backend_pid()").Scan(&pid))
		var killed bool
		must(t, l.admin.QueryRow("SELECT pg_terminate_backend($1,2000)", pid).Scan(&killed))
		if !killed {
			t.Fatal("failed to disconnect tenant")
		}
		return errors.New("connection lost")
	}))
	expect(t, l.admin, "SELECT value FROM org_1.records", 11)
	tx, err := l.app.Begin()
	must(t, err)
	rollback(tx)
	denied(t, tx.Commit())
	c, err := l.app.Conn(ctx)
	must(t, err)
	must(t, c.Close())
	release(c)
	denied(t, c.PingContext(ctx))
}
