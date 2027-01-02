package shared

import (
	"bytes"
	"os"
	"path/filepath"
	"syscall"
	"testing"
)

func directory(t *testing.T, base string) string {
	t.Helper()
	dir := filepath.Join(base, "membership")
	pass(t, os.Mkdir(dir, 0755))
	return dir
}

func testManifest(t *testing.T) {
	base := t.TempDir()
	g := setup(t, "gateway", base)
	dir := directory(t, base)
	roles := []string{"gateway"}
	args := []string{"init", "gateway"}
	pass(t, g.manage(dir, args, nil))
	m, e := loadMembership(dir)
	pass(t, e)
	path := filepath.Join(dir, "manifest")
	pristineFile := m.encode()
	fail(t, m.publish(filepath.Join(dir, "missing")))
	pass(t, os.Chmod(path, 0600))
	fail(t, inspect(base, roles))
	pass(t, os.Chmod(path, 0400))
	pass(t, os.Link(path, path+".new"))
	fail(t, inspect(base, roles))
	pass(t, os.Remove(path+".new"))
	pass(t, os.Link(path, filepath.Join(base, "linked")))
	fail(t, inspect(base, roles))
	pass(t, os.Remove(filepath.Join(base, "linked")))
	broken := bytes.Clone(pristineFile)
	broken[20] = 'z'
	for _, b := range [][]byte{nil, broken, append([]byte(`{"Roles":{},`), pristineFile[1:]...)} {
		pass(t, (Store{}).publish(path, b))
		fail(t, inspect(base, roles))
	}
	id := m.Roles["gateway"]
	for _, r := range []map[string]string{
		{}, {"unexpected": id}, {"gateway": "x"}, {"gateway": id, "runner": id},
		{"runner": id}, {"gateway": randomID()}, {"gateway": id, "runner": randomID()},
	} {
		other := membership{Roles: r}
		pass(t, other.publish(dir))
		fail(t, inspect(base, roles))
		fail(t, g.manage(dir, args, nil))
		got, err := os.ReadFile(path)
		pass(t, err)
		if !bytes.Equal(got, other.encode()) {
			t.Fatal("manifest replaced")
		}
	}
	foreign := membership{Roles: map[string]string{"gateway": randomID()}}
	pass(t, foreign.publish(dir))
	fail(t, g.manage(dir, []string{"rotate", "1"}, nil))
	fail(t, g.manage(dir, []string{"owner", "10002", "10002"}, nil))
	if !exact(g.admin, "identity") {
		t.Fatal("modified role from another installation")
	}
	m.SQL = testSQL
	pass(t, m.publish(dir))
	fail(t, inspect(base, roles))
	pass(t, (Store{}).publish(path, pristineFile))
	pass(t, inspect(base, roles))
}

func testPublication(t *testing.T) {
	dir := t.TempDir()
	p := setup(t, "platform", dir)
	r := setup(t, "runner", dir)
	roles := []string{"platform", "runner"}
	args := append([]string{"init"}, roles...)
	d := directory(t, dir)
	held, e := lock(d, syscall.LOCK_SH)
	pass(t, e)
	fail(t, p.manage(d, args, simulated{}))
	pass(t, held.Close())
	fail(t, r.manage(d, args, nil))
	fail(t, p.manage(d, args, simulated{reject: true}))
	pass(t, inspect(dir, roles))
	fail(t, p.manage(d, args, simulated{crash: true}))
	fail(t, inspect(dir, roles))
	fail(t, p.manage(d, args, simulated{}))
	if !pristine(d) || !r.fresh() {
		t.Fatal("reconstructed after interruption")
	}
	pass(t, os.Chmod(d, 0700))
	pass(t, os.WriteFile(filepath.Join(d, "manifest.new"), nil, 0400))
	fail(t, inspect(dir, roles))
	fail(t, p.manage(d, args, simulated{}))
	fail(t, r.manage(d, args, nil))
	if !exact(d, "manifest.new") {
		t.Fatal("replaced interrupted publication")
	}
}

func testBinding(t *testing.T) {
	base := t.TempDir()
	p := setup(t, "platform", base)
	d := directory(t, base)
	args := []string{"init", "platform"}
	db := simulated{}
	pass(t, p.manage(d, args, db))
	pass(t, p.manage(d, args, db))
	m, e := loadMembership(d)
	pass(t, e)
	mismatch := m
	mismatch.SQL = "f8f0cbac-f6e0-47ee-ba2e-0b9dc35171ab"
	pass(t, mismatch.publish(d))
	fail(t, p.manage(d, args, db))
	fail(t, p.manage(d, []string{"rotate", "1"}, db))
	if !exact(p.admin, "identity") {
		t.Fatal("version created before checking SQL")
	}
	pass(t, m.publish(d))
	fail(t, p.manage(d, args, simulated{crash: true}))
	pass(t, p.manage(d, []string{"rotate", "1"}, db))
	pass(t, p.manage(d, args, db))
	fail(t, p.manage(d, []string{"init", "platform", "gateway"}, db))
	fail(t, p.manage(d, []string{"rotate", "2"}, simulated{crash: true}))
	fail(t, p.join(filepath.Join(base, "empty"), args[1:], db, true))
	other := setup(t, "runner", base)
	fail(t, other.manage(d, args, nil))
	if !other.fresh() {
		t.Fatal("unexpected role initialized")
	}
	testSurvivor(t, m)
}

func testSurvivor(t *testing.T, m membership) {
	base := t.TempDir()
	d := directory(t, base)
	p := setup(t, "platform", base)
	pass(t, m.publish(d))
	fail(t, inspect(base, []string{"platform"}))
	fail(t, p.manage(d, []string{"init", "platform"}, simulated{}))
	if !p.fresh() {
		t.Fatal("surviving manifest ignored")
	}
	other := directory(t, t.TempDir())
	pass(t, p.initialize(randomID()))
	fail(t, p.join(other, []string{"platform"}, simulated{}, true))
	newP := setup(t, "platform", t.TempDir())
	fail(t, newP.create(other, []string{"platform"}, interrupted{simulated{}, newP, t}))
	p = setup(t, "platform", t.TempDir())
	fail(t, p.create(other, []string{"platform", "platform"}, simulated{}))
}

type interrupted struct {
	simulated
	s Store
	t *testing.T
}

func (b interrupted) Installation() string {
	pass(b.t, os.Remove(filepath.Join(b.s.admin, "identity")))
	return testSQL
}
