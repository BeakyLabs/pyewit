package shared

import (
	"encoding/json"
	"flag"
	"os"
	"path/filepath"
	"strings"
	"syscall"
	"testing"
)

var isolated = flag.Bool("volumes", false, "run in disposable container with private tmpfs")

func pass(t *testing.T, err error) {
	t.Helper()
	if err != nil {
		t.Fatal(err)
	}
}
func fail(t *testing.T, err error) {
	t.Helper()
	if err == nil {
		t.Fatal("unsafe operation accepted")
	}
}

type simulated struct {
	reject bool
	crash  bool
}

const testSQL = "98f0cbac-f6e0-47ee-ba2e-0b9dc35171ab"

func (b simulated) Installation() string {
	if b.crash {
		return ""
	}
	return testSQL
}
func (b simulated) Check(_ []byte, _ int64) error {
	if b.reject {
		return errState
	}
	return nil
}
func (b simulated) Enroll(_ []byte) error { return nil }
func (b simulated) Change(_ []byte, _ []byte, _ int64) error {
	if b.crash {
		return errState
	}
	return nil
}

func setup(t *testing.T, role, base string) Store {
	t.Helper()
	key := "PYEWIT_" + strings.ToUpper(role)
	id := map[string]string{"platform": "10001", "gateway": "10002", "runner": "10003", "sandboxmanager": "10004"}[role]
	t.Setenv(key+"_UID", id)
	t.Setenv(key+"_GID", id)
	s := layout(role, base)
	for _, p := range s.roots() {
		pass(t, os.MkdirAll(p, 0755))
	}
	return s
}

func TestVolumes(t *testing.T) {
	if !*isolated {
		t.Skip("requires private tmpfs")
	}
	t.Setenv("PYEWIT_PROJECT", "a")
	t.Run("markers", testMarkers)
	t.Run("fields", testMarkerFields)
	t.Run("manifest", testManifest)
	t.Run("interruptions", testPublication)
	t.Run("membership", testBinding)
	t.Run("package", testPackage)
	t.Run("database", testCluster)
	t.Run("keys", testRotation)
	t.Run("committed", testCompleted)
	t.Run("retry", testRetryLoss)
	t.Run("interrupt", testInterrupt)
	t.Run("faults", testFaults)
	t.Run("readers", testReaders)
}

func testPackage(t *testing.T) {
	dir := t.TempDir()
	g := setup(t, "gateway", dir)
	r := setup(t, "runner", dir)
	roles := []string{"gateway", "runner"}
	manifest := directory(t, dir)
	args := append([]string{"init"}, roles...)
	for _, k := range []string{"UID", "GID"} {
		t.Run(k, func(t *testing.T) {
			name := "PYEWIT_RUNNER_" + k
			for _, v := range []string{"10002", "0", "999", "bad", "98765432109"} {
				t.Setenv(name, v)
				fail(t, inspect(dir, roles))
			}
		})
	}
	pass(t, inspect(dir, roles))
	pass(t, g.manage(manifest, args, nil))
	pass(t, g.manage(manifest, args, nil))
	fail(t, inspect(dir, roles))
	if !r.fresh() {
		t.Fatal("another volume changed")
	}
	pass(t, r.manage(manifest, args, nil))
	pass(t, inspect(dir, roles))
	m, e := loadMembership(manifest)
	pass(t, e)
	fail(t, g.execute([]string{"owner", "1", "2"}, nil, m))
	for _, args := range [][]string{{}, {"unknown"}, {"bad", "v"}, {"bad", "a", "b"}, {"owner", "0", "1"}, {"owner", "1", "0"}, {"rotate", "1"}} {
		fail(t, r.execute(args, nil, m))
	}
	pass(t, g.rotate("1", nil))
	newG := g
	newG.owner = owner{101, 202}
	pass(t, newG.execute([]string{"owner", "10002", "10002"}, nil, m))
	fail(t, g.existing())
	pass(t, g.reassign(newG.owner))
	pass(t, r.reassign(r.owner))
	held, e := acquire(g.roots(), syscall.LOCK_EX)
	pass(t, e)
	fail(t, inspect(dir, roles))
	held.release()
	t.Setenv("PYEWIT_PROJECT", "other")
	fail(t, inspect(dir, roles))
	t.Setenv("PYEWIT_PROJECT", "")
	fail(t, Manage("runner", []string{"init"}, nil))
	fail(t, inspect(dir, roles))
	// Reproduce loss of data and current key with only administrative state remaining.
	for _, p := range []string{g.data, g.keys} {
		pass(t, os.RemoveAll(p))
		pass(t, os.Mkdir(p, 0755))
		fail(t, g.start(nil, randomID()))
		if !pristine(p) {
			t.Fatal("regenerated")
		}
	}
	pass(t, os.RemoveAll(g.admin))
	pass(t, os.Mkdir(g.admin, 0755))
	pass(t, g.start(nil, randomID()))
}

func testRotation(t *testing.T) {
	s := setup(t, "platform", t.TempDir())
	db := simulated{}
	fail(t, s.rotate("1", db))
	fail(t, s.start(simulated{reject: true}, randomID()))
	if !s.fresh() {
		t.Fatal("database rejection changed disks")
	}
	pass(t, s.start(db, randomID()))
	pass(t, s.reuse(db))
	fail(t, s.rotate("0", db))
	fail(t, s.rotate("1", simulated{reject: true}))
	pass(t, s.existing())
	fail(t, s.rotate("1", simulated{crash: true}))
	fail(t, s.reuse(db))
	old, err := s.active()
	pass(t, err)
	pending := filepath.Join(s.admin, "pending")
	fail(t, s.rotate("1", simulated{crash: true}))
	next, err := s.read(pending, 0400)
	pass(t, err)
	pass(t, s.publish(s.current(), next))
	fail(t, s.existing())
	pass(t, s.rotate("1", db))
	fail(t, s.rotate("1", db))
	current, err := s.active()
	pass(t, err)
	if digest(current) != digest(next) || digest(old) == digest(next) {
		t.Fatal("version mismatch")
	}
	pass(t, s.publish(pending, current))
	fail(t, s.rotate("1", simulated{reject: true}))
	pass(t, s.rotate("1", db))
	pass(t, s.reassign(s.owner))
	pass(t, s.publish(s.archive(1), []byte("short")))
	fail(t, s.existing())
	pass(t, os.Chmod(s.archive(1), 0600))
	fail(t, s.existing())
	pass(t, s.publish(s.archive(1), old))
	pass(t, s.existing())
	fail(t, s.rotate("2", simulated{crash: true}))
	pass(t, os.Chmod(pending, 0600))
	fail(t, s.rotate("2", db))
	pass(t, s.publish(pending, []byte("short")))
	fail(t, s.rotate("2", db))
	// The staged key must be distinct from both versions. Otherwise the
	// duplicate-key guard masks a mismatched active key.
	pass(t, s.publish(pending, make([]byte, 32)))
	pass(t, s.publish(s.current(), old))
	fail(t, s.rotate("2", db))
	untouched, err := s.active()
	pass(t, err)
	if digest(untouched) != digest(old) {
		t.Fatal("overwrote mismatched current key")
	}
	pass(t, os.Remove(s.current()))
	fail(t, s.rotate("2", db))
	pass(t, s.publish(s.archive(2), old))
	fail(t, s.rotate("2", db))
}

func testCluster(t *testing.T) {
	dir := t.TempDir()
	pgdata := filepath.Join(dir, "cluster")
	cluster := filepath.Join(pgdata, "cluster")
	app, mig := filepath.Join(dir, "appauth"), filepath.Join(dir, "migratorauth")
	for _, path := range []string{pgdata, app, mig} {
		fail(t, checkPG(dir, "a", true))
		pass(t, os.Mkdir(path, 0755))
	}
	pass(t, checkPG(dir, "a", true))
	platform := setup(t, "platform", dir)
	manifest := directory(t, dir)
	pass(t, inspect(dir, []string{"platform", "postgres"}))
	fail(t, inspect(dir, []string{"postgres"}))
	fail(t, checkPG(dir, "a", false))
	makePG := func(path string, mode os.FileMode) {
		pass(t, os.Chown(path, 999, 999))
		pass(t, os.Chmod(path, mode))
	}
	makePG(pgdata, 0700)
	fail(t, checkPG(dir, "a", false))
	pass(t, os.Mkdir(cluster, 0700))
	fail(t, checkPG(dir, "a", false))
	makePG(cluster, 0700)
	fail(t, checkPG(dir, "a", false))
	file := func(path, content string, mode os.FileMode) {
		pass(t, os.WriteFile(path, []byte(content), mode))
		makePG(path, mode)
	}
	check := func() { fail(t, checkPG(dir, "a", false)) }
	version := filepath.Join(cluster, "PG_VERSION")
	file(version, "16\n", 0600)
	check()
	file(version, "17\n", 0600)
	check()
	seal := "a"
	for _, path := range []string{app, mig} {
		makePG(path, 0750)
		check()
		login := filepath.Join(path, "password")
		file(login, "bad", 0600)
		check()
		makePG(login, 0640)
		check()
		synthetic := strings.Repeat("x", 37)
		file(login, synthetic, 0640)
		seal += " " + digest([]byte(synthetic))
	}
	check()
	marker := filepath.Join(cluster, "pyewit-storage")
	file(marker, "bad", 0600)
	check()
	file(marker, seal+"\n", 0600)
	pass(t, checkPG(dir, "a", false))
	pass(t, platform.manage(manifest, []string{"init", "platform"}, simulated{}))
	pass(t, inspect(dir, []string{"platform", "postgres"}))
	pass(t, os.Chown(cluster, 999, 0))
	pass(t, checkPG(dir, "a", false))
}

func testFaults(t *testing.T) {
	s := setup(t, "gateway", t.TempDir())
	pass(t, s.initialize(randomID()))
	info, err := s.marker(s.admin)
	pass(t, err)
	for _, damage := range []record{{}, {Role: s.role}, {Role: s.role, Project: s.project}} {
		b, _ := json.Marshal(damage)
		pass(t, s.publish(filepath.Join(s.data, "identity"), b))
		fail(t, s.existing())
	}
	pass(t, s.publish(filepath.Join(s.data, "identity"), nil))
	fail(t, s.existing())
	pass(t, s.mark(info))
	changed := info
	changed.Instance = strings.Repeat("0", 32)
	raw, _ := json.Marshal(changed)
	pass(t, s.publish(filepath.Join(s.data, "identity"), raw))
	fail(t, s.existing())
	pass(t, s.mark(info))
	path := s.current()
	b, err := s.active()
	pass(t, err)
	pass(t, os.Chmod(path, 0600))
	fail(t, s.existing())
	pass(t, s.publish(path, []byte("short")))
	fail(t, s.existing())
	pass(t, s.publish(path, make([]byte, 32)))
	fail(t, s.existing())
	pass(t, s.publish(path, b))
	pass(t, s.existing())
	pass(t, os.Rename(path, path+"x"))
	fail(t, s.existing())
	pass(t, os.Link(path+"x", path))
	fail(t, s.existing())
	pass(t, os.Remove(path))
	pass(t, os.Rename(path+"x", path))
	pass(t, os.Mkdir(path+".new", 0700))
	fail(t, s.initialize(randomID()))
	pass(t, os.Remove(path+".new"))
	pass(t, os.Mkdir(s.archive(1), 0700))
	fail(t, s.publish(s.archive(1), b))
	fail(t, s.publish(filepath.Join(s.admin, "missing", "test"), nil))
	_, e := acquire([]string{"/absent"}, syscall.LOCK_EX)
	fail(t, e)
	pass(t, os.Mkdir(filepath.Join(s.data, "identity.new"), 0700))
	fail(t, s.mark(info))
	pass(t, os.RemoveAll(s.data))
	fail(t, s.initialize(randomID()))
	fail(t, s.start(nil, randomID()))
	pass(t, os.RemoveAll(s.admin))
	if s.history(info) || exact(s.admin) {
		t.Fatal("inaccessible treated as empty")
	}
}

func testReaders(t *testing.T) {
	s := setup(t, "gateway", "/storage")
	directory(t, "/storage")
	args := []string{"init", "gateway", "runner"}
	fail(t, Command("gateway", []string{"bad"}))
	fail(t, Command("gateway", []string{"bad", "x"}))
	pass(t, Command("gateway", args))
	pass(t, Command("gateway", args))
	fail(t, Command("gateway", []string{"check", "gateway"}))
	t.Setenv("PYEWIT_GATEWAY_DATA", s.data)
	_, err := reader("gateway")
	fail(t, err)
	t.Setenv("PYEWIT_RUNNER_DATA", "/missing")
	_, err = reader("runner")
	fail(t, err)
	r := setup(t, "runner", "/storage")
	pass(t, Manage("runner", args, nil))
	t.Setenv("PYEWIT_RUNNER_DATA", r.data)
	f, err := reader("runner")
	pass(t, err)
	fail(t, Manage("runner", []string{"owner", "10003", "10003"}, nil))
	pass(t, f.Close())
	pass(t, Manage("runner", []string{"owner", "10003", "10003"}, nil))
	t.Setenv("PYEWIT_KEY_DIR", "/absent")
	if WithKey(func() { t.Fatal("key unavailable") }) != 2 {
		t.Fatal("missing failure")
	}
	t.Setenv("PYEWIT_KEY_DIR", s.keys)
	if WithKey(func() { fail(t, Manage("gateway", []string{"rotate", "1"}, nil)) }) != 0 {
		t.Fatal("read lock")
	}
	pass(t, Manage("gateway", []string{"rotate", "1"}, nil))
}
func testInterrupt(t *testing.T) {
	dir := t.TempDir()
	s := setup(t, "gateway", dir)
	fail(t, s.enroll(nil))
	bad := s
	bad.role = "missing/subdir"
	fail(t, bad.start(nil, randomID()))
	fail(t, s.changeOwner([]string{"/absent"}))
	fail(t, s.publish("/failure/oversize", make([]byte, 32768)))
	s = setup(t, "gateway", t.TempDir())
	pass(t, s.start(nil, randomID()))
	r, e := s.marker(s.admin)
	pass(t, e)
	old, e := s.active()
	pass(t, e)
	next := make([]byte, 32)
	temp := s.archive(1) + ".new"
	pass(t, os.Mkdir(temp, 0700))
	_, _, e = s.archiveCurrent(r, old)
	fail(t, e)
	fail(t, s.rotate("1", nil))
	pass(t, os.Remove(temp))
	pass(t, s.publish(s.archive(1), next))
	fail(t, s.rotate("1", nil))
	pass(t, s.publish(s.archive(1), old))
	pass(t, s.publish(s.current(), next))
	fail(t, s.rotate("1", nil))
	pass(t, s.publish(s.current(), old))
	pending := filepath.Join(s.admin, "pending")
	pass(t, os.Mkdir(pending+".new", 0700))
	_, _, e = s.stage(old)
	fail(t, e)
	fail(t, s.rotate("1", nil))
	pass(t, os.Remove(pending+".new"))
	pass(t, s.rotate("1", nil))
	r, e = s.marker(s.admin)
	pass(t, e)
	pass(t, os.Mkdir(s.current()+".new", 0700))
	fail(t, s.finish(r, next))
	pass(t, os.Remove(s.current()+".new"))
	temp = filepath.Join(s.admin, "identity.new")
	pass(t, os.Mkdir(temp, 0700))
	fail(t, s.finish(r, next))
	pass(t, os.Remove(temp))
	fail(t, s.finish(r, next))
}

func testCompleted(t *testing.T) {
	s := setup(t, "gateway", t.TempDir())
	pass(t, s.start(nil, randomID()))
	pass(t, s.rotate("1", nil))
	r, e := s.marker(s.admin)
	pass(t, e)
	key, e := s.active()
	pass(t, e)
	tmp := filepath.Join(s.admin, "pending")
	wrong := make([]byte, 32)
	pass(t, s.publish(tmp, wrong))
	fail(t, s.rotate("1", nil))
	pass(t, os.Chmod(tmp, 0600))
	fail(t, s.rotate("1", nil))
	pass(t, s.publish(tmp, key))
	pass(t, os.Chmod(s.data, 0755))
	fail(t, s.rotate("1", nil))
	pass(t, os.Chmod(s.data, 0700))
	pass(t, s.publish(s.current(), wrong))
	fail(t, s.rotate("1", nil))
	pass(t, s.publish(s.current(), key))
	marker := filepath.Join(s.data, "identity")
	pass(t, os.Remove(marker))
	fail(t, s.rotate("1", nil))
	other := r
	other.Version = 1
	b, _ := json.Marshal(other)
	pass(t, s.publish(marker, b))
	fail(t, s.rotate("1", nil))
	pass(t, s.mark(r))
	pass(t, s.rotate("1", nil))
	pass(t, s.existing())
}

// A retried explicit command must never recreate missing state just because
// a staged key or the just-written archive still exists.
func testRetryLoss(t *testing.T) {
	s := setup(t, "gateway", t.TempDir())
	pass(t, s.start(nil, randomID()))
	r, e := s.marker(s.admin)
	pass(t, e)
	key, e := s.active()
	pass(t, e)
	pass(t, s.publish(s.archive(1), key))
	marker := filepath.Join(s.data, "identity")
	pending := filepath.Join(s.admin, "pending")
	pass(t, os.Remove(marker))
	fail(t, s.rotate("1", nil))
	if !exact(s.admin, "identity", "1.key") {
		t.Fatal("staged on missing data")
	}
	pass(t, s.mark(r))
	fail(t, s.rotate("1", simulated{reject: true}))
	if !exact(s.admin, "identity", "1.key") {
		t.Fatal("staged before SQL check")
	}
	pass(t, s.publish(pending, key))
	fail(t, s.rotate("1", nil))
	next := make([]byte, 32)
	pass(t, s.publish(pending, next))
	pass(t, os.Remove(marker))
	fail(t, s.rotate("1", nil))
	if !exact(s.data) {
		t.Fatal("replaced lost marker")
	}
	pass(t, s.publish(s.current(), next))
	fail(t, s.rotate("1", nil))
	r.Version++
	r.Digest = digest(next)
	b, _ := json.Marshal(r)
	pass(t, s.publish(marker, b))
	pass(t, s.rotate("1", nil))
	pass(t, s.existing())
}

// Validate a single marker or both Gateway markers with the same damage.
// A pairwise comparison alone cannot establish that either one is valid.
func testMarkers(t *testing.T) {
	for _, role := range []string{"runner", "sandboxmanager", "gateway", "platform"} {
		t.Run(role, func(t *testing.T) {
			dir := t.TempDir()
			s := setup(t, role, dir)
			var db Database
			if role == "platform" {
				db = simulated{}
			}
			pass(t, s.manage(directory(t, dir), []string{"init", role}, db))
			root := s.data
			if root == "" {
				root = s.admin
			}
			valid, err := s.marker(root)
			pass(t, err)
			pass(t, inspect(dir, []string{role}))
			pass(t, s.manage(filepath.Join(dir, "membership"), []string{"init", role}, db))
			for _, first := range []string{"z", "A", "/", "é", ""} {
				bad := valid
				bad.Instance = first + valid.Instance[1:]
				pass(t, s.mark(bad))
				fail(t, inspect(dir, []string{role}))
				fail(t, s.manage(filepath.Join(dir, "membership"), []string{"init", role}, db))
				if s.keys != "" {
					fail(t, s.rotate("1", db))
				}
				fail(t, s.reassign(s.owner))
				unchangedMarker(t, s, bad)
			}
			pass(t, s.mark(valid))
			pass(t, s.manage(filepath.Join(dir, "membership"), []string{"init", role}, db))
			if s.keys != "" {
				pass(t, s.rotate("1", db))
				got, e := s.marker(root)
				pass(t, e)
				if got.Instance != valid.Instance || got.Version != 2 {
					t.Fatal("rotation changed identity")
				}
			}
		})
	}
}

func testMarkerFields(t *testing.T) {
	for _, role := range []string{"runner", "sandboxmanager", "platform", "gateway"} {
		t.Run(role, func(t *testing.T) {
			s := setup(t, role, t.TempDir())
			pass(t, s.initialize(randomID()))
			root := s.data
			if root == "" {
				root = s.admin
			}
			path := filepath.Join(root, "identity")
			// Zero is a possible random ID. Do not prescribe JSON field order or whitespace.
			fields := map[string]any{"Project": s.project, "Role": role, "Instance": strings.Repeat("0", 32), "Version": 0, "Digest": ""}
			invalid := map[string][]any{"Version": {nil, -1, 1}, "Digest": {nil, "a", strings.Repeat("1", 64)}}
			if s.keys != "" {
				fields["Version"] = 1
				fields["Digest"] = strings.Repeat("a", 64)
				invalid["Version"] = []any{nil, -1, 0}
				invalid["Digest"] = []any{nil, "", strings.Repeat("a", 63), strings.Repeat("A", 64), strings.Repeat("z", 64)}
			}
			publish := func() error {
				b, err := json.MarshalIndent(fields, "", " ")
				pass(t, err)
				pass(t, s.publish(path, b))
				_, err = s.marker(root)
				return err
			}
			pass(t, publish())
			for key, values := range invalid {
				good := fields[key]
				delete(fields, key)
				fail(t, publish())
				for _, v := range values {
					fields[key] = v
					fail(t, publish())
				}
				fields[key] = good
			}
			b, _ := json.Marshal(fields)
			for _, extra := range []string{`"Instance":"bad",`, `"instance":"bad",`, `"other":false,`} {
				pass(t, s.publish(path, []byte("{"+extra+string(b[1:]))))
				_, err := s.marker(root)
				fail(t, err)
			}
		})
	}
}

func unchangedMarker(t *testing.T, s Store, bad record) {
	t.Helper()
	for _, where := range []string{s.admin, s.data} {
		if where != "" {
			actual, err := s.read(filepath.Join(where, "identity"), 0400)
			pass(t, err)
			want, _ := json.Marshal(bad)
			if string(actual) != string(want) {
				t.Fatal("identity overwritten")
			}
		}
	}
}
