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

func (s Store) start(db Database) error {
	if !s.fresh() {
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
	if db != nil {
		if err := db.Check(nil, 0); err != nil {
			return err
		}
	}
	if err := s.initialize(); err != nil {
		return err
	}
	if s.keys != "" {
		key, err := s.active()
		if err != nil {
			return err
		}
		if db != nil {
			return db.Enroll(key)
		}
		r, _ := s.marker(s.admin)
		r.remind()
	}
	return nil
}
func (r record) remind() {
	fmt.Fprintf(os.Stderr, "%s %s master key %d -> %d: back up the new version separately and retain versions needed by existing backups\n", r.Role, r.Instance, r.Version-1, r.Version)
}
func (s Store) rotationKeys(r record) ([]byte, []byte, error) {

	previous, err := s.read(s.archive(r.Version), 0400)
	if err != nil && s.existing() == nil {
		previous, err = s.active()
		if err != nil {
			return nil, nil, err
		}
		if err = s.publish(s.archive(r.Version), previous); err != nil {
			return nil, nil, err
		}
	}
	if len(previous) != 32 || digest(previous) != r.Digest {
		return nil, nil, errState
	}
	return s.stage(previous)
}
func (s Store) stage(previous []byte) ([]byte, []byte, error) {
	pending := filepath.Join(s.admin, "pending")
	if _, err := os.Lstat(pending); errors.Is(err, os.ErrNotExist) {
		next := make([]byte, 32)
		rand.Read(next)
		if err = s.publish(pending, next); err != nil {
			return nil, nil, err
		}
	}
	next, err := s.read(pending, 0400)
	if err != nil || len(next) != 32 {
		return nil, nil, errState
	}
	return previous, next, nil
}
func (s Store) rotate(from string, db Database) error {
	r, err := s.marker(s.admin)
	if err != nil || r.Version < 1 || strconv.FormatInt(r.Version, 10) != from {
		return errState
	}
	old, next, err := s.rotationKeys(r)
	if err != nil {
		return err
	}
	current, err := s.active()
	if err != nil || digest(current) != r.Digest && digest(current) != digest(next) {
		return errState
	}
	if db != nil {
		if err = db.Change(old, next, r.Version); err != nil {
			return err
		}
	}
	return s.finish(r, next)
}
func (s Store) finish(r record, next []byte) error {
	var err error
	r.Version++
	r.Digest = digest(next)
	if err = s.publish(s.current(), next); err != nil {
		return err
	}
	if err = s.mark(r); err != nil {
		return err
	}
	if err = os.Remove(filepath.Join(s.admin, "pending")); err != nil {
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
	return locked(s.roots(), mode, func() error { return s.execute(args, db) })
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
	defer func() { _ = f.Close() }()
	run()
	return 0
}
