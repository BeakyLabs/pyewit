package shared

import (
	"bytes"
	"crypto/rand"
	"encoding/json/v2"
	"fmt"
	"maps"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"syscall"
)

// Membership binds immutable role IDs, never keys, versions or project names.
type membership struct {
	Installation string
	Roles        map[string]string
	SQL          string
}

var sqlID = regexp.MustCompile(`^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$`)

func randomID() string {
	id := make([]byte, 16)
	rand.Read(id)
	return fmt.Sprintf("%x", id)
}

// Derive the installation ID from the canonical set. This detects damage,
// not deliberate replacement of both the manifest and the protected data.
func (m membership) encode() []byte {
	m.Installation = ""
	raw, _ := json.Marshal(m, json.Deterministic(true))
	m.Installation = digest(raw)
	b, _ := json.Marshal(m, json.Deterministic(true))
	return b
}

func (m membership) valid() bool {
	seen := map[string]bool{}
	names := slices.Collect(maps.Keys(m.Roles))
	for i := 0; i < len(names); i++ {
		name := names[i]
		id := m.Roles[name]
		if !slices.Contains([]string{"platform", "gateway", "runner", "sandboxmanager"}, name) || !instanceID.MatchString(id) || seen[id] {
			return false
		}
		seen[id] = true
	}
	if m.Roles["platform"] != "" {
		return sqlID.MatchString(m.SQL)
	}
	return m.SQL == ""
}

func (m membership) expects(roles []string) bool {
	if len(m.Roles) != len(roles) {
		return false
	}
	names := slices.Collect(maps.Keys(m.Roles))
	for i := 0; i < len(names); i++ {
		if !slices.Contains(roles, names[i]) {
			return false
		}
	}
	return true
}

func loadMembership(dir string) (membership, error) {
	var m membership
	root := owner{}
	if !root.accepts(dir, os.ModeDir|0700) || !exact(dir, "manifest") {
		return m, errState
	}
	b, err := root.read(filepath.Join(dir, "manifest"), 0400)
	if err != nil || json.Unmarshal(b, &m) != nil || !bytes.Equal(b, m.encode()) || !m.valid() {
		return membership{}, errState
	}
	return m, nil
}

func (m membership) matches(s Store) bool {
	root := s.admin
	if root == "" {
		root = s.data
	}
	r, err := s.marker(root)
	return err == nil && r.Instance == m.Roles[s.role]
}

func checkMembership(base string, roles []string) error {
	dir := filepath.Join(base, "membership")
	if layout(roles[0], base).fresh() {
		if pristine(dir) {
			return nil
		}
		return errState
	}
	if roles[len(roles)-1] == "postgres" {
		roles = roles[:len(roles)-1]
	}
	m, err := loadMembership(dir)
	if err != nil || !m.expects(roles) {
		return errState
	}
	for i := 0; i < len(roles); i++ {
		if !m.matches(layout(roles[i], base)) {
			return errState
		}
	}
	return nil
}

// Only the first init has this mount writable. Reserve every role ID before
// publishing, so no peer needs access to another role's keys or files.
func (s Store) create(dir string, roles []string, db Database) error {
	if !pristine(dir) {
		return errState
	}
	m := membership{Roles: map[string]string{}}
	for i := 0; i < len(roles); i++ {
		m.Roles[roles[i]] = randomID()
	}
	if err := s.start(db, m.Roles[s.role]); err != nil {
		return err
	}
	if db != nil {
		m.SQL = db.Installation()
	}
	if !m.valid() || !m.expects(roles) || !m.matches(s) {
		return errState
	}
	return m.publish(dir)
}

func (m membership) publish(dir string) error {
	if err := os.Chmod(dir, 0700); err != nil {
		return err
	}
	return (Store{}).publish(filepath.Join(dir, "manifest"), m.encode())
}

func (s Store) join(dir string, roles []string, db Database, write bool) error {
	primary := roles[0] == s.role
	if primary && write {
		return s.create(dir, roles, db)
	}
	m, err := loadMembership(dir)
	if err != nil || !m.expects(roles) || m.Roles[s.role] == "" {
		return errState
	}
	if write {
		return s.start(db, m.Roles[s.role])
	}
	if !m.matches(s) || !m.checkSQL(db) {
		return errState
	}
	return s.reuse(db)
}

func (m membership) checkSQL(db Database) bool {
	if db != nil && db.Installation() != m.SQL {
		fmt.Fprintln(os.Stderr, "SQL installation mismatch: verify the database and membership manifest")
		return false
	}
	return true
}

func (s Store) manage(dir string, args []string, db Database) error {
	init := len(args) > 1 && args[0] == "init"
	mode := syscall.LOCK_EX
	if init && !s.fresh() {
		mode = syscall.LOCK_SH
	}
	l, err := acquire(s.roots(), mode)
	if err != nil {
		return err
	}
	defer l.release()
	return s.withManifest(dir, args, db, mode, init)
}
func (s Store) withManifest(dir string, args []string, db Database, mode int, init bool) error {
	access := syscall.LOCK_SH
	if init && args[1] == s.role && mode == syscall.LOCK_EX {
		access = syscall.LOCK_EX
	}
	f, err := lock(dir, access)
	if err != nil {
		return errState
	}
	defer closeFile(f)
	if init {
		return s.join(dir, args[1:], db, mode == syscall.LOCK_EX)
	}
	m, err := loadMembership(dir)
	if err != nil || !m.checkSQL(db) {
		return errState
	}
	return s.execute(args, db, m)
}
