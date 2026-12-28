package platform

import (
	"context"
	"database/sql"
	"flag"
	"fmt"
	"testing"
)

var preview = flag.Int("preview", 0, "upgrade a disposable preview at this global version")

// Pin the published ledger independently of the scripts used by the fixtures.
func TestPreviewHistory(t *testing.T) {
	sums := checksums(globalScripts)
	for i, want := range []string{
		"ea2c301a5e3aaaf569201243482b5940c2ef91972b999cccb9b677f7bae6a79c",
		"b3bd39c2b745ff3395531f6ce2822d93030e0412f61ccdddae3e53803e826741",
		"251960596675292eceea51f39a23b15ee248816475bfc6f9717b723226279b67",
		"65db78a1e2a96f8ce352a1606a4980390212ba0a14dbbd8dd3eb90cbbc4f58e9",
	} {
		if sums[i] != want {
			t.Fatalf("changed global migration %d", i+1)
		}
	}
}

func TestUpgrade(t *testing.T) {
	if !*integration || *preview == 0 {
		t.Skip("requires a fresh disposable preview")
	}
	l := fixture(t)
	run(t, l.admin, "SET ROLE forgia_migrator;"+bootstrap+batch("forgia", globalScripts[:2])+"RESET ROLE")
	run(t, l.provision, "INSERT INTO forgia.organizations(id) VALUES(1),(2),(3),(4),(5),(6)")
	for id := 1; id <= 5; id++ {
		l.seedLogin(id, organizationScripts)
	}
	run(t, l.admin, `REVOKE USAGE ON SCHEMA org_1 FROM forgia_1;
	 ALTER ROLE forgia_3 NOLOGIN;
	 REVOKE USAGE ON SCHEMA org_4 FROM forgia_4;
	 UPDATE forgia.organizations SET state='failed' WHERE id IN (4,5)`)
	old := l.oldLogin()
	forbidden(t, old, "SELECT * FROM org_1.identity")
	expect(t, l.admin, `SELECT count(*) FROM pg_roles WHERE rolname='forgia_1' AND rolcanlogin
	 AND has_table_privilege(oid,'org_1.identity','SELECT') AND NOT has_schema_privilege(oid,'org_1','USAGE')`, 1)
	switch *preview {
	case 2:
		l.checkpoint(2)
		expect(t, l.admin, "SELECT count(*) FROM forgia.organizations WHERE id IN (1,5) AND suspended AND generation=0", 2)
		denied(t, old.Ping())
		l.interruptAtSecond()
		l.held()
	case 3:
		// 003 can distinguish its own NOLOGIN from the administrator's.
		run(t, l.admin, "SET ROLE forgia_migrator;"+batch("forgia", globalScripts[:3])+
			"ALTER ROLE forgia_4 NOLOGIN; UPDATE forgia.organizations SET reactivate=true WHERE id=4; RESET ROLE")
	case 4:
		l.converted()
	default:
		t.Fatal("unexpected preview")
	}
	for range 2 {
		l.success()
		l.held()
		l.unavailable()
		denied(t, old.Ping())
		l.available(2)
		l.available(4)
		expect(t, l.admin, "SELECT count(*) FROM forgia.organizations WHERE id=5 AND suspended AND state='failed'", 1)
		expect(t, l.admin, "SELECT count(*) FROM forgia.organizations WHERE id=6 AND state='pending' AND NOT suspended AND sealed IS NULL", 1)
	}
	run(t, l.admin, "UPDATE forgia.organizations SET reissue=true WHERE id=1")
	l.success()
	l.held()
	l.unavailable()
	expect(t, l.admin, "SELECT generation FROM forgia.organizations WHERE id=1", 2)
	run(t, l.admin, "UPDATE forgia.organizations SET suspended=false WHERE id=1")
	l.success()
	l.available(1)
	denied(t, old.Ping())
	expect(t, l.admin, "SELECT count(*) FROM forgia.organizations WHERE id=3 AND NOT suspended AND NOT reactivate AND state='failed'", 1)
	run(t, l.admin, "ALTER ROLE forgia_3 LOGIN")
	l.success()
	l.available(3)
}

func (l *lab) held() {
	expect(l.t, l.admin, `SELECT count(*) FROM forgia.organizations JOIN pg_roles ON rolname='forgia_'||id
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

func (l *lab) converted() {
	t := l.t
	// Reproduce a committed 004 whose directory has already lost the
	// distinction between the first two logins. No prior ACL can be inferred.
	must(t, l.migrate(globalScripts[:4], organizationScripts))
	l.available(1)
	l.available(2)
	denied(t, check(l.app))
	l.checkpoint(5)
	l.success()
	l.held()
	l.unavailable()
	expect(t, l.app, "SELECT count(*) FROM forgia.directory WHERE state='ready'", 0)
	run(t, l.admin, "UPDATE forgia.organizations SET suspended=false WHERE id IN (2,3,4)")
}

// Interrupt before key loading, issuance or per-organization recovery.
func (l *lab) checkpoint(holds int) {
	l.t.Run("checkpoint", func(t *testing.T) {
		t.Setenv("FORGIA_KEY_DIR", "")
		denied(t, l.migrate(globalScripts, organizationScripts))
		expect(t, l.admin, "SELECT count(*) FROM forgia.installation WHERE compatible", 0)
		expect(t, l.admin, "SELECT count(*) FROM forgia.organizations WHERE suspended", holds)
		expect(t, l.admin, `SELECT count(*) FROM forgia.organizations JOIN pg_roles ON rolname='forgia_'||id
		 WHERE isolating AND NOT rolcanlogin AND NOT has_schema_privilege(oid,'org_'||id,'USAGE')`, 5)
	})
}
