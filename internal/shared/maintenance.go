package shared

import (
	"crypto/rand"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strconv"
	"syscall"
)

// Database is present only for the Platform. The caller holds one SQL
// session lock across inspection, enrollment or rewrapping.
type Database interface {
	Check(key []byte, version int64) error
	Enroll(key []byte) error
	Change(previous, next []byte, from int64) error
}

func (s Store) reuse(db Database) error {
	if err := s.existing(); err != nil {
		return err
	}
	if db != nil {
		key, _ := s.active()
		r, _ := s.marker(s.admin)
		return db.Check(key, r.Version)
	}
	return nil
}
func (s Store) start(db Database) error {
	if !s.fresh() {
		return s.reuse(db)
	}
	if db != nil {
		if err := db.Check(nil, 0); err != nil {
			return err
		}
	}
	if err := s.initialize(); err != nil {
		return err
	}
	if s.keys != "" {
		return s.enroll(db)
	}
	return nil
}
func (s Store) enroll(db Database) error {
	key, err := s.active()
	if err != nil {
		return err
	}
	if db != nil {
		return db.Enroll(key)
	}
	r, _ := s.marker(s.admin)
	r.remind()
	return nil
}
func (r record) remind() {
	fmt.Fprintf(os.Stderr, "%s %s master key %d -> %d: back up the new version separately and retain versions needed by existing backups\n", r.Role, r.Instance, r.Version-1, r.Version)
}
func (s Store) rotationKeys(r record, db Database) ([]byte, []byte, error) {
	current, err := s.active()
	if err != nil {
		return nil, nil, err
	}
	if s.history(r) {
		if err = s.reuse(db); err != nil {
			return nil, nil, err
		}
		return s.archiveCurrent(r, current)
	}
	previous, err := s.read(s.archive(r.Version), 0400)
	if err != nil || digest(previous) != r.Digest {
		return nil, nil, errState
	}
	archive := filepath.Base(s.archive(r.Version))
	if s.history(r, archive) {
		if digest(current) != r.Digest || s.confirm(r, db, current) != nil {
			return nil, nil, errState
		}
		return s.stage(previous)
	}
	if !s.history(r, archive, "pending") {
		return nil, nil, errState
	}
	return s.staged(r, previous, current)
}
func (s Store) archiveCurrent(r record, key []byte) ([]byte, []byte, error) {
	if err := s.publish(s.archive(r.Version), key); err != nil {
		return nil, nil, err
	}
	return s.stage(key)
}
func (s Store) stage(previous []byte) ([]byte, []byte, error) {
	next := make([]byte, 32)
	rand.Read(next)
	if err := s.publish(filepath.Join(s.admin, "pending"), next); err != nil {
		return nil, nil, err
	}
	return previous, next, nil
}
func (s Store) staged(r record, previous, current []byte) ([]byte, []byte, error) {
	next, err := s.read(filepath.Join(s.admin, "pending"), 0400)
	if err != nil || len(next) != 32 || digest(next) == r.Digest || digest(current) != r.Digest && digest(current) != digest(next) {
		return nil, nil, errState
	}
	// Publication writes the key, then the data marker, then the admin marker.
	// Only these two data identities are reachable from the recorded operation.
	if !s.matchesData(r) && (digest(current) != digest(next) || !s.matchesData(r.successor(next))) {
		return nil, nil, errState
	}
	return previous, next, nil
}
func (s Store) rotatable(r record, from string) bool {
	return r.Version > 0 && strconv.FormatInt(r.Version, 10) == from && s.owners() == nil
}
func (s Store) rotate(from string, db Database) error {
	r, err := s.marker(s.admin)
	if err != nil {
		return errState
	}
	if strconv.FormatInt(r.Version-1, 10) == from && r.Version > 1 {
		return s.completed(r, db)
	}
	if !s.rotatable(r, from) {
		return errState
	}
	old, next, err := s.rotationKeys(r, db)
	if err != nil {
		return err
	}
	if db != nil {
		if err = db.Change(old, next, r.Version); err != nil {
			return err
		}
	}
	return s.finish(r, next)
}

func (s Store) matchesData(r record) bool {
	if s.data == "" {
		return true
	}
	data, e := s.marker(s.data)
	return e == nil && data == r
}

// The final admin record may already be durable after an interrupted rotation.
// A retry can only acknowledge exactly the already published key.
func (s Store) completed(r record, db Database) error {
	if s.owners() != nil || !s.history(r, "pending") {
		return errState
	}
	key, e := s.read(filepath.Join(s.admin, "pending"), 0400)
	if e != nil || digest(key) != r.Digest || s.verifyKey(r) != nil {
		return errState
	}
	if e = s.confirm(r, db, key); e != nil {
		return e
	}
	return s.complete(r)
}
func (s Store) confirm(r record, db Database, key []byte) error {
	if !s.matchesData(r) {
		return errState
	}
	if db != nil {
		if err := db.Check(key, r.Version); err != nil {
			return errState
		}
	}
	return nil
}
func (r record) successor(next []byte) record {
	r.Version++
	r.Digest = digest(next)
	return r
}
func (s Store) finish(r record, next []byte) error {
	var err error
	r = r.successor(next)
	if err = s.publish(s.current(), next); err != nil {
		return err
	}
	if err = s.mark(r); err != nil {
		return err
	}
	return s.complete(r)
}
func (s Store) complete(r record) error {
	if err := os.Remove(filepath.Join(s.admin, "pending")); err != nil {
		return err
	}
	r.remind()
	return s.existing()
}

// Reassign only verified entries of this role. Never recursively follow
// arbitrary data, links or another mount.
func (s Store) reassign(old owner) error {
	prev := s
	prev.owner = old
	if err := prev.existing(); err != nil {
		return err
	}
	files := s.roots()
	if s.data != "" {
		files = append(files, filepath.Join(s.data, "identity"))
	}
	if s.admin != "" {
		r, _ := prev.marker(s.admin)
		files = append(files, s.current(), filepath.Join(s.admin, "identity"))
		for i := int64(1); i < r.Version; i++ {
			files = append(files, s.archive(i))
		}
	}
	return s.changeOwner(files)
}
func (s Store) changeOwner(files []string) error {
	for i := 0; i < len(files); i++ {
		if err := os.Lchown(files[i], s.uid, s.gid); err != nil {
			return err
		}
	}
	return s.existing()
}
func (s Store) execute(args []string, db Database) error {
	if len(args) == 1 && args[0] == "init" {
		return s.start(db)
	}
	if len(args) == 2 && args[0] == "rotate" && s.keys != "" {
		return s.rotate(args[1], db)
	}
	if len(args) == 3 && args[0] == "owner" {
		uid, _ := strconv.Atoi(args[1])
		gid, _ := strconv.Atoi(args[2])
		if uid > 0 && gid > 0 {
			return s.reassign(owner{uid, gid})
		}
	}
	return errState
}
func Manage(role string, args []string, db Database) error {
	s := layout(role, "/storage")
	if !s.valid() {
		return errState
	}
	mode := syscall.LOCK_EX
	if len(args) == 1 && args[0] == "init" && !s.fresh() {
		mode = syscall.LOCK_SH
	}
	l, e := acquire(s.roots(), mode)
	if e != nil {
		return e
	}
	defer l.release()
	if mode == syscall.LOCK_SH {
		return s.reuse(db)
	}
	return s.execute(args, db)
}
func Command(role string, args []string) error {
	if len(args) > 1 && args[0] == "check" {
		return inspect("/check", args[1:])
	}
	return Manage(role, args, nil)
}
func StorageError(role string) int {
	fmt.Fprintln(os.Stderr, role, errState)
	return 2
}
func reader(role string) (*os.File, error) {
	s := layout(role, "/storage")
	s.admin = ""
	s.data = os.Getenv("PYEWIT_" + map[string]string{"gateway": "GATEWAY_DATA", "runner": "RUNNER_DATA", "sandboxmanager": "SANDBOX_ROOT"}[role])
	if role == "gateway" {
		s.keys = "/run/secrets"
	}
	f, err := lock(s.data, syscall.LOCK_SH)
	if err != nil {
		return nil, err
	}
	if s.existing() != nil {
		return nil, errors.Join(errState, f.Close())
	}
	return f, nil
}

// WithKey excludes maintenance while a client can use the current key.
func WithKey(run func()) int {
	f, err := lock(os.Getenv("PYEWIT_KEY_DIR"), syscall.LOCK_SH)
	if err != nil {
		return StorageError("platform")
	}
	defer closeFile(f)
	run()
	return 0
}
