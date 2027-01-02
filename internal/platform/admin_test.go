package platform

import (
	"database/sql"
	"os"
)

func (l *lab) administration() {
	t := l.t
	init := []string{"init"}
	denied(t, Admin([]string{"check", "platform"}))
	denied(t, Admin([]string{"check"}))
	denied(t, Admin([]string{"owner"}))
	denied(t, Admin(init))
	t.Setenv("PYEWIT_DB_PASSWORD", "bad")
	denied(t, Admin(init))
	t.Setenv("PYEWIT_DB_PASSWORD", os.Getenv("PYEWIT_MIGRATOR_PASSWORD"))
	denied(t, Admin(init))
	denied(t, Migrate())
	key, next := randomBytes(32), randomBytes(32)
	must(t, l.withMigrator(func(conn *sql.Conn) error {
		a := adminSession{conn}
		must(t, a.reserve())
		denied(t, Admin(init))
		must(t, a.Check(nil, 0))
		if a.Installation() != "" {
			t.Fatal("identity before enrollment")
		}
		denied(t, a.Check(key, 1))
		denied(t, a.Change(key, next, 1))
		run(t, l.admin, "CREATE TABLE public.foreign_table(i int)")
		denied(t, a.Check(nil, 0))
		run(t, l.admin, "DROP TABLE public.foreign_table")
		denied(t, a.register(key))
		must(t, a.Enroll(key))
		id := a.Installation()
		if id == "" {
			t.Fatal("missing installation")
		}
		denied(t, Migrate())
		denied(t, a.Enroll(key))
		denied(t, a.Check(nil, 0))
		denied(t, a.Check(next, 1))
		denied(t, a.Check(key, 2))
		must(t, a.Check(key, 1))
		denied(t, a.Change(next, key, 1))
		denied(t, a.Change(key, next, 2))
		run(t, l.admin, "ALTER TABLE pyewit.organizations RENAME TO saved")
		denied(t, a.Change(key, next, 1))
		run(t, l.admin, "ALTER TABLE pyewit.saved RENAME TO organizations")
		must(t, a.Change(key, next, 1))
		must(t, a.Change(key, next, 1))
		denied(t, a.Change(key, key, 1))
		must(t, a.Check(next, 2))
		if a.Installation() != id {
			t.Fatal("changed installation")
		}
		must(t, conn.Close())
		denied(t, a.Enroll(key))
		return nil
	}))
}
