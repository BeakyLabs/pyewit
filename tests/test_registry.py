"""Exercise the actual HTTP request framing against an in-memory GHCR peer."""

import http.client
import io
import unittest
from unittest.mock import Mock, patch

from scripts import registry

CONTENT = b"synthetic blob"
ROOT = "/v2/fucinalabs/forgia/"
START = ROOT + "blobs/uploads/"
KEY = registry.digest(CONTENT)
BLOB = ROOT + "blobs/" + KEY
LENGTH = str(len(CONTENT))
MARKER = "private-marker"


def reply(status, *fields, body=b""):
    lines = [f"HTTP/1.1 {status} synthetic", *fields]
    return ("\r\n".join(lines) + "\r\n\r\n").encode() + body


def opened(location):
    return reply(202, "Location: " + location)


def confirmed(key=KEY, size=LENGTH):
    return reply(200, "Docker-Content-Digest: " + key, "Content-Length: " + size)


MISSING = reply(404)
ACCEPTED = reply(201, "Location: " + BLOB, "Docker-Content-Digest: " + KEY)


class Upload(unittest.TestCase):
    def setUp(self):
        self.requests = []
        self.responses = [reply(200, body=b'{"token":"private-marker"}')]
        self.enterContext(
            patch(
                "socket.create_connection",
                side_effect=AssertionError("network forbidden"),
            )
        )
        self.enterContext(
            patch.object(
                http.client.HTTPSConnection,
                "connect",
                autospec=True,
                side_effect=self.connect,
            )
        )
        self.check = Mock()
        self.client = registry.Registry("forgia", "synthetic", MARKER, self.check)
        self.requests.clear()

    def connect(self, connection):
        self.assertTrue((connection.host, connection.port) == ("ghcr.io", 443))
        self.assertTrue(self.responses, "unexpected request")
        wire = bytearray()
        self.requests.append(wire)
        sock = connection.sock = Mock()
        sock.sendall.side_effect = wire.extend
        sock.makefile.return_value = io.BytesIO(self.responses.pop(0))

    def methods(self):
        return [wire.split(b" ", 1)[0].decode() for wire in self.requests]

    def test_complete_session(self):
        query = "?state=a%2Fb+%3D&part=1&part=&flag&next=x?y"
        for label, location, target in [
            ("relative", "session", START + "session"),
            ("relative subpath", "./one//part" + query, START + "one//part" + query),
            ("alternate route", ROOT + "blobs/upload/id", ROOT + "blobs/upload/id"),
            ("query", query, START + query),
            ("root", "/opaque/key" + query, "/opaque/key" + query),
            ("absolute", "https://ghcr.io/new/a%2fb" + query, "/new/a%2fb" + query),
            ("default port", "https://GHCR.IO:443/session", "/session"),
            ("conventional", START + "one", START + "one"),
        ]:
            with self.subTest(case=label):
                self.requests.clear()
                self.check.reset_mock()
                self.responses = [MISSING, opened(location), ACCEPTED, confirmed()]
                self.client.blob(CONTENT)
                self.assertEqual(self.methods(), ["HEAD", "POST", "PUT", "HEAD"])
                self.assertEqual(self.check.call_count, 2)
                for wire in (self.requests[0], self.requests[-1]):
                    self.assertTrue(
                        wire.startswith(("HEAD " + BLOB + " HTTP/1.1\r\n").encode())
                    )
                self.assertTrue(
                    self.requests[1].startswith(
                        ("POST " + START + " HTTP/1.1\r\n").encode()
                    )
                )
                head, body = self.requests[2].split(b"\r\n\r\n")
                separator = "&" if "?" in target else "?"
                expected = "PUT " + target + separator + "digest=" + KEY + " HTTP/1.1"
                self.assertTrue(
                    head.splitlines()[0] == expected.encode(), "changed request target"
                )
                self.assertTrue(b"Content-Type: application/octet-stream" in head)
                self.assertTrue(("Content-Length: " + LENGTH).encode() in head)
                self.assertTrue(("Authorization: Bearer " + MARKER).encode() in head)
                self.assertTrue(body == CONTENT)

    def rejected(self, responses, reason, methods):
        self.responses = list(responses)
        self.requests.clear()
        with self.assertRaises(RuntimeError) as caught:
            self.client.blob(CONTENT)
        message = str(caught.exception)
        self.assertTrue(
            MARKER not in message and "/" not in message and "?" not in message
        )
        self.assertTrue(reason in message, "wrong error category")
        self.assertEqual(self.methods(), methods)

    def test_untrusted_or_ambiguous_location(self):
        for reason, value in [
            ("missing", reply(202)),
            ("multiple", reply(202, "Location: /first", "Location: /second")),
            ("scheme", opened("http://ghcr.io/upload")),
            ("ambiguous", opened("//ghcr.io/upload")),
            ("host", opened("https:/upload")),
            ("port", opened("https://ghcr.io:444/upload")),
            ("host", opened("https://ghcr.io.other.invalid/upload")),
            ("userinfo", opened("https://" + MARKER + "@ghcr.io/upload")),
            ("syntax", opened("https://[bad")),
            ("syntax", opened("/session\\suffix")),
            ("syntax", opened("/session\tdata")),
            ("syntax", opened("/session?x=%ZZ")),
            ("fragment", opened("/session#" + MARKER)),
            ("path", opened("https://ghcr.io")),
            ("path", opened("/one/../two")),
            ("path", opened("/one/%2e%2E/two")),
            ("path", opened("/%2fother.invalid")),
            ("path", opened("/token")),
            ("path", opened("https://ghcr.io//other.invalid/path")),
            ("path", opened(ROOT + "manifests/develop")),
            ("repository", opened("/v2/another/image/blobs/uploads/id")),
            ("digest", opened(START + "one?digest=" + MARKER)),
            ("digest", opened("/session?x=1&%64igest=" + MARKER)),
            ("digest", opened("/session?DIGEST=" + KEY)),
        ]:
            with self.subTest(category=reason):
                self.rejected([MISSING, value], reason, ["HEAD", "POST"])

    def test_no_redirect_or_false_confirmation(self):
        start = opened("/opaque?" + MARKER)
        redirect = reply(
            307, "Location: https://other.invalid/" + MARKER, body=MARKER.encode()
        )
        self.rejected([MISSING, redirect], "307", ["HEAD", "POST"])
        for reason, response in [
            ("307", redirect),
            ("403", reply(403, body=MARKER.encode())),
            ("missing", reply(201)),
            ("multiple", reply(201, "Location: " + BLOB, "Location: /other")),
            ("host", reply(201, "Location: https://other.invalid/" + MARKER)),
            (
                "digest",
                reply(201, "Location: " + ROOT + "blobs/" + registry.digest(b"other")),
            ),
            (
                "digest",
                reply(201, "Location: " + BLOB, "Docker-Content-Digest: " + MARKER),
            ),
        ]:
            self.rejected([MISSING, start, response], reason, ["HEAD", "POST", "PUT"])
        for response in [
            MISSING,
            confirmed(MARKER),
            confirmed(size="0"),
            confirmed(size="bad"),
            reply(200, "Content-Length: " + LENGTH),
            reply(200, "Docker-Content-Digest: " + KEY),
            reply(
                200,
                "Docker-Content-Digest: " + KEY,
                "Docker-Content-Digest: " + MARKER,
                "Content-Length: " + LENGTH,
            ),
        ]:
            self.rejected(
                [MISSING, start, ACCEPTED, response],
                "404" if response is MISSING else "blob",
                ["HEAD", "POST", "PUT", "HEAD"],
            )

    def test_superseded_before_commit(self):
        self.check.side_effect = [None, RuntimeError("superseded push")]
        self.rejected([MISSING, opened("/session")], "superseded", ["HEAD", "POST"])

    def test_existing_blob_requires_consistent_readback(self):
        self.rejected([confirmed(MARKER)], "digest", ["HEAD"])
        self.rejected([confirmed(), confirmed(size="0")], "length", ["HEAD", "HEAD"])
        self.check.assert_not_called()

    def test_receipt_without_optional_digest_still_requires_head(self):
        self.responses = [
            MISSING,
            opened("/storage/" + MARKER),
            reply(201, "Location: /storage/blobs/opaque"),
            confirmed(),
        ]
        self.client.blob(CONTENT)
        self.assertTrue(
            self.requests[-1].startswith(("HEAD " + BLOB + " HTTP/1.1\r\n").encode())
        )

    def test_lost_reply_and_controlled_replay(self):
        self.responses = [MISSING, opened("/session"), b""]
        with self.assertRaises(http.client.RemoteDisconnected):
            self.client.blob(CONTENT)
        self.assertEqual(self.methods(), ["HEAD", "POST", "PUT"])
        self.requests.clear()
        self.responses = [confirmed(), confirmed()]
        self.client.blob(CONTENT)
        self.assertEqual(self.methods(), ["HEAD", "HEAD"])
        self.assertEqual(self.check.call_count, 2)

    def test_interrupted_before_storage_requires_new_session(self):
        self.responses = [MISSING, opened("/expired"), b""]
        with self.assertRaises(http.client.RemoteDisconnected):
            self.client.blob(CONTENT)
        self.assertEqual(self.methods(), ["HEAD", "POST", "PUT"])
        self.requests.clear()
        self.responses = [MISSING, opened("/fresh"), ACCEPTED, confirmed()]
        self.client.blob(CONTENT)
        self.assertEqual(self.methods(), ["HEAD", "POST", "PUT", "HEAD"])
        self.assertTrue(self.requests[2].startswith(b"PUT /fresh?"))
        self.assertEqual(self.check.call_count, 4)
