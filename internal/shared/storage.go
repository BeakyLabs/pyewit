// Package shared implements validation common to the four service images.
package shared

import (
	"crypto/rand"
	"crypto/sha256"
	"encoding/json/v2"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"syscall"
)

var errState = errors.New("incomplete or incompatible storage: stop writers, verify project, owners and backups")

type owner struct{ uid, gid int }
type record struct {
	Project, Role, Instance string
	Version                 int64
	Digest                  string
}

// Store represents only the mounts needed by one component. The package check
// uses separate read-only targets; a component never receives its peers' files.
type Store struct {
	role, project, data, keys, admin string
	owner
}

func (s Store) current() string { return filepath.Join(s.keys, s.role+".key") }
func (s Store) roots() []string {
	return slices.DeleteFunc([]string{s.data, s.keys, s.admin}, absent)
}
func absent(v string) bool   { return v == "" }
func digest(b []byte) string { return fmt.Sprintf("%x", sha256.Sum256(b)) }
func (o owner) accepts(path string, mode os.FileMode) bool {
	st, err := os.Lstat(path)
	if err != nil {
		return false
	}
	stat := st.Sys().(*syscall.Stat_t)
	return st.Mode() == mode && int(stat.Uid) == o.uid && int(stat.Gid) == o.gid && (st.IsDir() || stat.Nlink == 1)
}
func (o owner) read(path string, mode os.FileMode) ([]byte, error) {
	if !o.accepts(path, mode) {
		return nil, errState
	}
	return os.ReadFile(path)
}
func exact(path string, names ...string) bool {
	entries, err := os.ReadDir(path)
	if err != nil || len(entries) != len(names) {
		return false
	}
	for i := 0; i < len(entries); i++ {
		if !slices.Contains(names, entries[i].Name()) {
			return false
		}
	}
	return true
}
func pristine(path string) bool { return (owner{}).accepts(path, os.ModeDir|0755) && exact(path) }
func (s Store) fresh() bool {
	roots := s.roots()
	for i := 0; i < len(roots); i++ {
		if !pristine(roots[i]) {
			return false
		}
	}
	return true
}

var instanceID = regexp.MustCompile(`^[0-9a-f]{32}$`)
var keyDigest = regexp.MustCompile(`^[0-9a-f]{64}$`)

func (s Store) marker(root string) (record, error) {
	b, err := s.read(filepath.Join(root, "identity"), 0400)
	// An absent or null field is not an explicit zero or empty string.
	var fields struct {
		Project, Role, Instance string
		Version                 *int64
		Digest                  *string
	}
	if err != nil || json.Unmarshal(b, &fields, json.RejectUnknownMembers(true)) != nil {
		return record{}, errState
	}
	if fields.Role != s.role || fields.Project != s.project || !instanceID.MatchString(fields.Instance) {
		return record{}, errState
	}
	if fields.Version == nil || fields.Digest == nil {
		return record{}, errState
	}
	r := record{fields.Project, fields.Role, fields.Instance, *fields.Version, *fields.Digest}
	if !r.validKey(s.keys != "") {
		return record{}, errState
	}
	return r, nil
}

func (r record) validKey(keyed bool) bool {
	if !keyed {
		return r.Version == 0 && r.Digest == ""
	}
	return r.Version > 0 && keyDigest.MatchString(r.Digest)
}

func (s Store) active() ([]byte, error) {
	if !exact(s.keys, s.role+".key") {
		return nil, errState
	}
	b, err := s.read(s.current(), 0400)
	if err != nil || len(b) != 32 {
		return nil, errState
	}
	return b, nil
}
func (s Store) history(r record, extra ...string) bool {
	entries, err := os.ReadDir(s.admin)
	if err != nil || int64(len(entries)-len(extra)) != r.Version {
		return false
	}
	for i := 0; i < len(extra); i++ {
		if _, err := os.Lstat(filepath.Join(s.admin, extra[i])); err != nil {
			return false
		}
	}
	for v := int64(1); v < r.Version; v++ {
		key, e := s.read(s.archive(v), 0400)
		if e != nil || len(key) != 32 {
			return false
		}
	}
	return true
}
func (s Store) owners() error {
	roots := s.roots()
	for i := 0; i < len(roots); i++ {
		if !s.accepts(roots[i], os.ModeDir|0700) {
			return errState
		}
	}
	return nil
}
func (s Store) existing() error {
	if err := s.owners(); err != nil {
		return err
	}
	return s.contents()
}
func (s Store) contents() error {
	var r record
	var err error
	if s.admin != "" {
		r, err = s.marker(s.admin)
		if err != nil || !s.history(r) {
			return errState
		}
	}
	if s.data != "" {
		data, e := s.marker(s.data)
		if e != nil {
			return errState
		}
		if s.admin == "" {
			r = data
		}
		if data != r {
			return errState
		}
	}
	return s.verifyKey(r)
}
func (s Store) verifyKey(r record) error {
	if s.keys != "" {
		key, e := s.active()
		if e != nil || digest(key) != r.Digest {
			return errState
		}
	}
	return nil
}
func (s Store) archive(v int64) string { return filepath.Join(s.admin, fmt.Sprintf("%d.key", v)) }
func lock(path string, mode int) (*os.File, error) {
	dir, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	if err = syscall.Flock(int(dir.Fd()), mode|syscall.LOCK_NB); err != nil {
		return nil, errors.Join(err, dir.Close())
	}
	return dir, nil
}
func closeFile(f *os.File) { _ = f.Close() }

type locks []*os.File

func (l locks) release() {
	for i := 0; i < len(l); i++ {
		closeFile(l[i])
	}
}
func acquire(paths []string, mode int) (locks, error) {
	var l locks
	for i := 0; i < len(paths); i++ {
		f, err := lock(paths[i], mode)
		if err != nil {
			l.release()
			return nil, errState
		}
		l = append(l, f)
	}
	return l, nil
}
func (s Store) publish(path string, content []byte) error {
	dir, err := os.Open(filepath.Dir(path))
	if err != nil {
		return err
	}
	defer closeFile(dir)
	tmp := path + ".new"
	f, err := os.OpenFile(tmp, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0400)
	if err != nil {
		return err
	}
	_, w := f.Write(content)
	if err = errors.Join(w, f.Chown(s.uid, s.gid), f.Sync(), f.Close()); err != nil {
		return err
	}
	if err = os.Rename(tmp, path); err != nil {
		return err
	}
	return dir.Sync()
}
func (s Store) mark(r record) error {
	content, _ := json.Marshal(r)
	if s.data != "" {
		if err := s.publish(filepath.Join(s.data, "identity"), content); err != nil {
			return err
		}
	}
	if s.admin != "" {
		return s.publish(filepath.Join(s.admin, "identity"), content)
	}
	return nil
}
func (s Store) initialize(id string) error {
	roots := s.roots()
	for i := 0; i < len(roots); i++ {
		if err := errors.Join(os.Chmod(roots[i], 0700), os.Chown(roots[i], s.uid, s.gid)); err != nil {
			return err
		}
	}
	r := record{Project: s.project, Role: s.role, Instance: id}
	if s.keys != "" {
		key := make([]byte, 32)
		rand.Read(key)
		if err := s.publish(s.current(), key); err != nil {
			return err
		}
		r.Digest = digest(key)
		r.Version = 1
	}
	return s.mark(r)
}

func number(name string) int {
	n, err := strconv.ParseUint(os.Getenv(name), 10, 31)
	if err != nil {
		return 0
	}
	return int(n)
}
func layout(role, base string) Store {
	stem := "PYEWIT_" + strings.ToUpper(role)
	s := Store{role: role, project: os.Getenv("PYEWIT_PROJECT"), owner: owner{number(stem + "_UID"), number(stem + "_GID")}}
	if role != "platform" {
		s.data = filepath.Join(base, role+"data")
	}
	if role == "gateway" || role == "platform" {
		s.keys = filepath.Join(base, role+"keys")
		s.admin = filepath.Join(base, role+"admin")
	}
	return s
}

func (s Store) valid() bool {
	return s.project != "" && s.uid > 0 && s.gid > 0 && s.uid != 999 && s.gid != 999
}
func checkPG(base, project string, fresh bool) error {

	path := filepath.Join(base, "cluster")
	app, mig := filepath.Join(base, "appauth"), filepath.Join(base, "migratorauth")
	if fresh {
		if pristine(path) && pristine(app) && pristine(mig) {
			return nil
		}
		return errState
	}
	return checkCluster(path, app, mig, project)
}

var pg = owner{999, 999}

func checkCluster(path, app, mig, project string) error {
	dir := filepath.Join(path, "cluster")
	if !pg.accepts(path, os.ModeDir|0700) || !exact(path, "cluster") {
		return errState
	}
	if !pg.accepts(dir, os.ModeDir|0700) && !(owner{999, 0}).accepts(dir, os.ModeDir|0700) {
		return errState
	}
	version, err := pg.read(filepath.Join(dir, "PG_VERSION"), 0600)
	if err != nil || string(version) != "17\n" {
		return errState
	}
	return checkLogins(dir, project, []string{app, mig})
}
func checkLogins(dir, expected string, logins []string) error {

	for i := 0; i < len(logins); i++ {
		login := logins[i]
		if !pg.accepts(login, os.ModeDir|0750) || !exact(login, "password") {
			return errState
		}
		b, e := pg.read(filepath.Join(login, "password"), 0640)
		if e != nil || len(b) != 37 {
			return errState
		}
		expected += " " + digest(b)
	}
	marker, e := pg.read(filepath.Join(dir, "pyewit-storage"), 0600)
	if e != nil || string(marker) != expected+"\n" {
		return errState
	}
	return nil
}
func inspect(base string, roles []string) error {
	paths := []string{filepath.Join(base, "membership")}
	for i := 0; i < len(roles); i++ {
		if roles[i] == "postgres" {
			paths = append(paths, filepath.Join(base, "cluster"), filepath.Join(base, "appauth"), filepath.Join(base, "migratorauth"))
		} else {
			paths = append(paths, layout(roles[i], base).roots()...)
		}
	}
	l, e := acquire(paths, syscall.LOCK_SH)
	if e != nil {
		return e
	}
	defer l.release()
	if err := inspectAll(base, roles); err != nil {
		return err
	}
	if err := checkMembership(base, roles); err != nil {
		fmt.Fprintln(os.Stderr, "installation membership mismatch: restore all matching volumes, manifest and database together")
		return err
	}
	return nil
}

// Report only fixed mount targets and numeric owner configuration. An error
// from the filesystem or SQL can contain details unsuitable for service logs.
func (s Store) conflict() error {
	fmt.Fprintf(os.Stderr, "%s: verify %v (expected UID:GID %d:%d); preserve backups and stop readers. For an owner change only, run %s-init owner OLD_UID OLD_GID after verification\n", s.role, s.roots(), s.uid, s.gid, s.role)
	return errState
}
func inspectAll(base string, roles []string) error {
	uids, gids := map[int]bool{}, map[int]bool{}
	fresh := layout(roles[0], base).fresh()
	for i := 0; i < len(roles); i++ {
		s := layout(roles[i], base)
		if s.role == "postgres" {
			if err := checkPG(base, s.project, fresh); err != nil {
				fmt.Fprintln(os.Stderr, "postgres: check /check/cluster, /check/appauth and /check/migratorauth (database UID:GID 999:999); restore the matched set before retrying")
				return err
			}
			return nil
		}
		if !s.valid() || uids[s.uid] || gids[s.gid] {
			return errState
		}
		uids[s.uid], gids[s.gid] = true, true
		if fresh != s.fresh() {
			return s.conflict()
		}
		if fresh {
			continue
		}
		err := s.existing()
		if err != nil {
			return s.conflict()
		}
	}
	return nil
}
