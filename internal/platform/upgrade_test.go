package platform

import (
	"context"
	"database/sql"
	"flag"
	"fmt"
	"testing"
)

func (l *lab) held() {
	expect(l.t, l.admin, `SELECT count(*) FROM pyewit.organizations JOIN pg_roles ON rolname='pyewit_'||id
	 WHERE id=1 AND state='failed' AND suspended AND NOT isolating AND NOT rolcanlogin
	 AND NOT has_schema_privilege(oid,'org_1','USAGE')`, 1)
}

func (l *lab) available(id int64) {
	must(l.t, l.store.Within(context.Background(), id, id, func(tx *sql.Tx) error {
		var actual int64
		err := tx.QueryRow(fmt.Sprintf("SELECT organization_id FROM org_%d.identity", id)).Scan(&actual)
		if actual != id {
			l.t.Fatal("wrong organization")
		}
		return err
	}))
}

var scenario = flag.String("scenario", "", "use only a disposable upgrade cluster")

// Test-only additions. Exercise the same lock, ledger, isolation and
// publication path as the production migrator, with a different manifest.
func TestUpgrade(t *testing.T) {
	if !*integration || *scenario == "" {
		t.Skip("requires a fresh disposable upgrade database")
	}
	l := fixture(t)
	if *scenario == "admin" {
		l.administration()
		return
	}
	if *scenario == "previews" {
		l.previewsRejected()
		return
	}
	l.success()
	run(t, l.provision, "INSERT INTO pyewit.organizations(id) VALUES(1),(2),(3),(4),(5); SELECT pyewit.activate(1); SELECT pyewit.activate(2); SELECT pyewit.activate(3); SELECT pyewit.activate(4)")
	l.success()
	l.success()
	expect(t, l.admin, "SELECT count(*) FROM pyewit.history", 1)
	expect(t, l.admin, "SELECT count(*) FROM org_1.identity WHERE created_at IS NOT NULL", 1)
	global := append(globalScripts, "ALTER TABLE installation ADD COLUMN upgrade_probe_global integer NOT NULL DEFAULT 11;")
	tenant := append(organizationScripts, "ALTER TABLE identity ADD COLUMN upgrade_probe_tenant integer NOT NULL DEFAULT 17;")
	switch *scenario {
	case "ordinary":
		l.interruptAtSecond(global, tenant)
		expect(t, l.admin, "SELECT count(*) FROM org_1.history", 2)
		expect(t, l.admin, "SELECT count(*) FROM org_2.history", 1)
		l.rejectBundle(global, tenant)
		l.concurrent(global, tenant)
		l.upgraded(global, tenant)
		for id := int64(1); id <= 4; id++ {
			l.available(id)
		}
	case "revoked":
		l.revokedUpgrade(global, tenant)
	default:
		t.Fatal("unknown upgrade case")
	}
	l.rejectBundle(global, tenant)
	l.available(1)
	l.available(2)
}

func (l *lab) concurrent(global, tenant []string) {
	done := make(chan error, 2)
	for range 2 {
		go func() { done <- l.migrate(global, tenant) }()
	}
	must(l.t, <-done)
	must(l.t, <-done)
}

func (l *lab) upgraded(global, tenant []string) {
	t := l.t
	must(t, l.migrate(global, tenant))
	must(t, verify(l.app, global, tenant))
	denied(t, check(l.app))
	expect(t, l.admin, "SELECT upgrade_probe_global FROM pyewit.installation", 11)
	expect(t, l.admin, "SELECT upgrade_probe_tenant FROM org_2.identity", 17)
	expect(t, l.admin, "SELECT count(*) FROM pyewit.history", 2)
	expect(t, l.admin, "SELECT count(*) FROM org_2.history", 2)
	expect(t, l.admin, "SELECT count(*) FROM pyewit.organizations WHERE id=5 AND state='pending' AND NOT suspended AND sealed IS NULL", 1)
	l.available(2)
}

func (l *lab) revokedUpgrade(global, tenant []string) {
	t := l.t
	old := l.login(1)
	old.SetMaxIdleConns(0)
	run(t, l.admin, `REVOKE USAGE ON SCHEMA org_1 FROM pyewit_1;
 ALTER ROLE pyewit_3 NOLOGIN;
 REVOKE SELECT ON org_4.identity FROM pyewit_4`)
	forbidden(t, old, "SELECT * FROM org_1.identity")
	expect(t, l.admin, `SELECT count(*) FROM pg_roles WHERE rolname='pyewit_1' AND rolcanlogin
  AND has_table_privilege(oid,'org_1.identity','SELECT') AND NOT has_schema_privilege(oid,'org_1','USAGE')`, 1)
	l.interruptAtSecond(global, tenant)
	l.held()
	l.unavailable()
	for range 2 {
		l.upgraded(global, tenant)
		l.held()
		l.unavailable()
		denied(t, old.Ping())
		expect(t, l.admin, "SELECT count(*) FROM org_1.history", 1)
		expect(t, l.admin, "SELECT count(*) FROM pyewit.organizations WHERE id IN (3,4) AND state='failed'", 2)
	}
	run(t, l.admin, "UPDATE pyewit.organizations SET reissue=true WHERE id=1")
	l.upgraded(global, tenant)
	l.held()
	l.unavailable()
	expect(t, l.admin, "SELECT generation FROM pyewit.organizations WHERE id=1", 2)
	run(t, l.admin, "UPDATE pyewit.organizations SET suspended=false WHERE id=1")
	l.upgraded(global, tenant)
	l.available(1)
	denied(t, old.Ping())
	expect(t, l.admin, "SELECT upgrade_probe_tenant FROM org_1.identity", 17)
	expect(t, l.admin, "SELECT count(*) FROM pyewit.organizations WHERE id=3 AND NOT suspended AND NOT reactivate AND state='failed'", 1)
	run(t, l.admin, "ALTER ROLE pyewit_3 LOGIN; GRANT SELECT ON org_4.identity TO pyewit_4")
	l.upgraded(global, tenant)
	l.available(3)
	l.available(4)
}
