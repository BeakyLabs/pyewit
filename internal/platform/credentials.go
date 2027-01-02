package platform

import (
	"context"
	"crypto/aes"
	"crypto/cipher"
	"crypto/hmac"
	"crypto/pbkdf2"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"syscall"
)

// Files are outside the data volume. The migrator writes new versions only.
// Neither the key nor the login password is sent in SQL statements or arguments.
type master struct {
	installation string
	version      int64
	proof        []byte
	aead         cipher.AEAD
}

func (m master) path() string {
	return filepath.Join(os.Getenv("PYEWIT_KEY_DIR"), fmt.Sprintf("%s.%d.key", m.installation, m.version))
}

func randomBytes(n int) []byte {
	data := make([]byte, n)
	rand.Read(data)
	return data
}

func createKey(path string) error {
	dir, err := os.Open(filepath.Dir(path))
	if err != nil {
		return err
	}
	defer release(dir)
	file, err := os.OpenFile(path, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0400)
	if err != nil {
		return err
	}
	_, writeErr := file.Write(randomBytes(32))
	return errors.Join(writeErr, file.Sync(), file.Close(), dir.Sync())
}

func derive(key []byte, label string) []byte {
	mac := hmac.New(sha256.New, key)
	mac.Write([]byte(label))
	return mac.Sum(nil)
}

func (m master) prepareKey(create bool) error {
	if !filepath.IsAbs(os.Getenv("PYEWIT_KEY_DIR")) {
		return errDatabase
	}
	if !create && !m.validStorage(false) {
		return errDatabase
	}
	if create {
		err := createKey(m.path())
		if err != nil && !errors.Is(err, os.ErrExist) {
			return errDatabase
		}
	}
	return nil
}

func (m *master) load(create bool) error {
	if err := m.prepareKey(create); err != nil {
		return err
	}
	file, err := os.OpenFile(m.path(), os.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)
	if err != nil {
		return errDatabase
	}
	key, err := readKey(file)
	if err != nil {
		return errDatabase
	}
	label := fmt.Sprintf("%s/%d", m.installation, m.version)
	check := derive(key, "pyewit/key-check/"+label)
	if !create && !hmac.Equal(check, m.proof) {
		return errDatabase
	}
	m.proof = check
	// A SHA-256 MAC is always a valid AES-256 key. The standard library
	// random-nonce constructor accepts the resulting AES block unconditionally.
	block, _ := aes.NewCipher(derive(key, "pyewit/sql-login/"+label))
	m.aead, _ = cipher.NewGCMWithRandomNonce(block)
	return nil
}

func (m master) binding(id, generation int64) []byte {
	return fmt.Appendf(nil, "pyewit/login/%s/%d/%d/pyewit_%d/%d", m.installation, m.version, id, id, generation)
}

func (m master) seal(id, generation int64, password []byte) []byte {
	return m.aead.Seal(nil, nil, password, m.binding(id, generation))
}

func (m master) decrypt(id, generation int64, sealed []byte) ([]byte, error) {
	return m.aead.Open(nil, nil, sealed, m.binding(id, generation))
}

// PostgreSQL SCRAM-SHA-256. The generated password is printable ASCII.
func verifier(password string) string {
	salt := randomBytes(16)
	// Fixed valid iteration count, digest and output length.
	salted, _ := pbkdf2.Key(sha256.New, password, salt, 4096, 32)
	stored := sha256.Sum256(derive(salted, "Client Key"))
	encode := base64.StdEncoding.EncodeToString
	return "SCRAM-SHA-256$4096:" + encode(salt) + "$" + encode(stored[:]) + ":" + encode(derive(salted, "Server Key"))
}

const metadata = "SELECT installation_id,key_version,key_check FROM pyewit.installation"

func (m *master) read(ctx context.Context, s session) error {
	return s.QueryRowContext(ctx, metadata).Scan(&m.installation, &m.version, &m.proof)
}

func login(ctx context.Context, s session, id int64) (string, error) {
	var m master
	var sealed []byte
	var generation int64
	err := s.QueryRowContext(ctx, `SELECT installation_id,key_version,key_check,generation,envelope
 FROM pyewit.installation CROSS JOIN pyewit.directory WHERE id=$1 AND state='ready' AND NOT suspended`, id).Scan(&m.installation, &m.version, &m.proof, &generation, &sealed)
	if err != nil || m.load(false) != nil {
		return "", errDatabase
	}
	password, err := m.decrypt(id, generation, sealed)
	return string(password), err
}

func keyFile(info os.FileInfo, uid, gid int) bool {
	stat := info.Sys().(*syscall.Stat_t)
	return info.Mode() == 0400 && stat.Nlink == 1 && int(stat.Uid) == uid && int(stat.Gid) == gid
}

func readKey(file *os.File) ([]byte, error) {
	stat, err := file.Stat()
	if err != nil || !keyFile(stat, os.Geteuid(), os.Getegid()) {
		release(file)
		return nil, errDatabase
	}
	key, readErr := io.ReadAll(io.LimitReader(file, 33))
	err = errors.Join(readErr, file.Close())
	if len(key) != 32 {
		return nil, errDatabase
	}
	return key, err
}
