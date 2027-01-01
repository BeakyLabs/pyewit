package platform

import (
	"crypto/sha256"
	"embed"
	"fmt"
	"os"
	"path/filepath"
	"reflect"
	"strings"
)

//go:embed testdata/preview/*.sql
var previews embed.FS

func (l *lab) previewScript(name string) string {
	data, err := previews.ReadFile("testdata/preview/" + name + ".sql")
	must(l.t, err)
	// Keep the archived SQL byte-identical. Only the disposable negative fixture
	// uses the names of the isolated database created for this test.
	return strings.ReplaceAll(string(data), "forgia", "pyewit")
}

// Reconstruct only the old test boundary. The original owner created the
// login and retained a reusable plaintext value in the directory.
func (l *lab) seedLogin(scripts []string) {
	run(l.t, l.admin, `SET ROLE pyewit_migrator;
 DO $old$
 DECLARE pw text:='obsolete-'||gen_random_uuid();
 BEGIN
 EXECUTE format('CREATE ROLE pyewit_1 LOGIN NOINHERIT PASSWORD %L',pw);
 UPDATE pyewit.organizations SET state='ready',secret=pw WHERE id=1;
 END $old$;
 GRANT CONNECT ON DATABASE pyewit TO pyewit_1;
 CREATE TABLE org_1.history(version int PRIMARY KEY,checksum text NOT NULL);
 GRANT USAGE ON SCHEMA org_1 TO pyewit_1;`+batch("org_1", scripts)+`
 GRANT SELECT ON identity TO pyewit_1;
 UPDATE pyewit.installation SET compatible=true;
 RESET ROLE`)
}

// Hash inside the disposable server. Even the test process never receives
// historical login values or PostgreSQL verifiers from this comparison.
func (l *lab) snapshot() map[string]string {
	t := l.t
	state := map[string]string{}
	const namespaces = "(SELECT oid FROM pg_namespace WHERE nspname='pyewit' OR nspname LIKE 'org\\_%')"
	for _, table := range []string{
		"pyewit.history", "pyewit.installation", "pyewit.organizations", "org_1.history", "org_1.identity",
		"pg_authid", "pg_auth_members", "pg_namespace", "pg_database",
		"pg_class WHERE relnamespace IN " + namespaces,
		"pg_attribute WHERE attrelid IN (SELECT oid FROM pg_class WHERE relnamespace IN " + namespaces + ")",
		"pg_proc WHERE pronamespace IN " + namespaces,
	} {
		var sum string
		must(t, l.admin.QueryRow("SELECT encode(sha256(convert_to(coalesce(jsonb_agg(to_jsonb(x) ORDER BY row_id)::text,''),'UTF8')),'hex') FROM (SELECT ctid AS row_id, xmin AS revision, * FROM "+table+") x").Scan(&sum))
		state[table] = sum
	}
	dir := os.Getenv("PYEWIT_KEY_DIR")
	entries, err := os.ReadDir(dir)
	must(t, err)
	for _, file := range entries {
		data, e := os.ReadFile(filepath.Join(dir, file.Name()))
		must(t, e)
		info, e := file.Info()
		must(t, e)
		state["file/"+file.Name()] = fmt.Sprintf("%x/%d/%d", sha256.Sum256(data), info.Mode(), info.ModTime().UnixNano())
	}
	return state
}

func (l *lab) unchanged(global, tenant []string) {
	l.t.Helper()
	before := l.snapshot()
	if l.migrate(global, tenant) != errSchema {
		l.t.Fatal("expected migration history rejection")
	}
	if !reflect.DeepEqual(before, l.snapshot()) {
		l.t.Fatal("incompatible installation changed")
	}
}

func (l *lab) rejectBundle(global, tenant []string) {
	l.t.Helper()
	l.unchanged(global[:len(global)-1], tenant)
	l.unchanged(alteredScript(global), tenant)
	l.unchanged(global, tenant[:len(tenant)-1])
	l.unchanged(global, alteredScript(tenant))
}

func alteredScript(scripts []string) []string {
	altered := append([]string{}, scripts...)
	altered[len(altered)-1] += " "
	return altered
}

func (l *lab) previewsRejected() {
	t := l.t
	// With no global namespace, a leftover organization is not a blank installation.
	run(t, l.admin, "SET ROLE pyewit_migrator; CREATE SCHEMA org_1; RESET ROLE")
	if l.migrate(globalScripts, organizationScripts) != errSchema {
		t.Fatal("orphan installation accepted")
	}
	expect(t, l.admin, "SELECT count(*) FROM pg_namespace WHERE nspname='pyewit'", 0)
	old := []string{}
	for _, name := range []string{"001_global", "002_directory", "003_fence", "004_credentials", "005_holds"} {
		old = append(old, l.previewScript(name))
	}
	run(t, l.admin, `SET ROLE pyewit_migrator;
 CREATE SCHEMA pyewit;
 CREATE TABLE pyewit.history(version int PRIMARY KEY, checksum text NOT NULL);`+batch("pyewit", old[:1])+"RESET ROLE")
	run(t, l.provision, "INSERT INTO pyewit.organizations(id) VALUES(1)")
	l.seedLogin([]string{l.previewScript("001_organization"), l.previewScript("002_organization")})
	run(t, l.admin, "REVOKE USAGE ON SCHEMA org_1 FROM pyewit_1")
	for version := 1; version <= len(old); version++ {
		// Reconstruct successive historical checkpoints in the fixture only.
		// At 005 the preceding run has already committed 004.
		sqlText := strings.Replace(batch("pyewit", old[:version]), "$migrate$ BEGIN", "$migrate$ DECLARE legacy_holds bigint[]; legacy_resume bigint[]; BEGIN", 1)
		sqlText = strings.Replace(sqlText, old[3], l.previewScript("before_credentials")+old[3], 1)
		run(t, l.admin, "SET ROLE pyewit_migrator;"+sqlText+"RESET ROLE")
		expect(t, l.admin, "SELECT count(*) FROM pyewit.history", version)
		denied(t, check(l.app))
		l.unchanged(globalScripts, organizationScripts)
	}
}
