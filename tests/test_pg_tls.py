"""PostgreSQL only accepts TLS, and the app only accepts the real server. Boots postgres:17 in Docker with
the exact files the VM uses (deploy/oracle/pg-certs.sh, postgres/start.sh, postgres/pg_hba.conf), then tries
a plain connection, a certificate from another CA and the wrong host name. Needs Docker: CITELY_TEST_DOCKER=1."""
import os
import socket
import stat
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ORACLE = ROOT / "deploy" / "oracle"
needs_docker = unittest.skipUnless(os.getenv("CITELY_TEST_DOCKER"), "set CITELY_TEST_DOCKER=1 (needs Docker) to run the TLS tests")


def certs(directory: Path, host: str) -> None:
    subprocess.run(["bash", str(ORACLE / "pg-certs.sh"), str(directory), host], check=True, capture_output=True)


class CertificateScript(unittest.TestCase):
    def test_keys_are_private_and_a_second_run_changes_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            certs(Path(d), "postgres")
            for key in ("ca.key", "server.key"):
                self.assertEqual(stat.S_IMODE((Path(d) / key).stat().st_mode), 0o600, key)
            before = (Path(d) / "server.crt").read_bytes()
            certs(Path(d), "postgres")
            self.assertEqual((Path(d) / "server.crt").read_bytes(), before)

    def test_a_host_name_that_could_inject_into_the_certificate_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            r = subprocess.run(["bash", str(ORACLE / "pg-certs.sh"), d, "x\nsubjectAltName=DNS:evil"], capture_output=True)
            self.assertNotEqual(r.returncode, 0)

    def test_the_hba_file_has_no_plain_text_line(self):
        lines = [l.split() for l in (ORACLE / "postgres" / "pg_hba.conf").read_text().splitlines() if l.strip() and not l.startswith("#")]
        self.assertTrue(lines)
        self.assertEqual({l[0] for l in lines}, {"local", "hostssl"})
        self.assertTrue(all(l[-1] == "scram-sha-256" for l in lines if l[0] == "hostssl"))


class CiRunsThem(unittest.TestCase):
    def test_ci_never_skips_the_tls_tests(self):
        if os.getenv("CI") and not os.getenv("CITELY_TEST_DOCKER"):
            self.fail("CI must set CITELY_TEST_DOCKER=1, or the TLS tests only skip")


@needs_docker
class OnlyTlsToTheRealServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import psycopg
        cls.psycopg = psycopg
        cls.tmp = tempfile.TemporaryDirectory()
        base = Path(cls.tmp.name)
        cls.good, cls.other = base / "good", base / "other"
        certs(cls.good, "localhost")
        certs(cls.other, "localhost")                     # a second CA the server never heard of
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            cls.port = s.getsockname()[1]
        cls.name = f"citely-pg-tls-{os.getpid()}"
        subprocess.run(["docker", "run", "-d", "--rm", "--name", cls.name, "-e", "POSTGRES_PASSWORD=test",
                        "-p", f"127.0.0.1:{cls.port}:5432", "-v", f"{cls.good}:/certs:ro",
                        "-v", f"{ORACLE / 'postgres'}:/etc/citely:ro", "postgres:17", "bash", "/etc/citely/start.sh"],
                       check=True, capture_output=True)
        deadline, cls.error = time.time() + 90, None
        while time.time() < deadline:
            try:
                cls.connect(sslmode="verify-full", sslrootcert=cls.good / "ca.crt").close()
                return
            except psycopg.OperationalError as exc:
                cls.error = exc
                time.sleep(1)
        logs = subprocess.run(["docker", "logs", cls.name], capture_output=True, text=True)
        raise RuntimeError(f"TLS PostgreSQL never came up: {cls.error}\n{logs.stdout[-2000:]}{logs.stderr[-2000:]}")

    @classmethod
    def tearDownClass(cls):
        subprocess.run(["docker", "rm", "-f", cls.name], capture_output=True)
        cls.tmp.cleanup()

    @classmethod
    def connect(cls, host="localhost", **kw):
        return cls.psycopg.connect(host=host, port=cls.port, user="postgres", password="test", dbname="postgres", connect_timeout=5, **kw)

    def test_a_verified_connection_is_encrypted_with_tls_1_3(self):
        with self.connect(sslmode="verify-full", sslrootcert=self.good / "ca.crt") as conn:
            on, version = conn.execute("SELECT ssl, version FROM pg_stat_ssl WHERE pid = pg_backend_pid()").fetchone()
        self.assertTrue(on)
        self.assertEqual(version, "TLSv1.3")

    def test_a_plain_connection_is_refused(self):
        with self.assertRaises(self.psycopg.OperationalError) as caught:
            self.connect(sslmode="disable")
        self.assertIn("no encryption", str(caught.exception))

    def test_a_server_certificate_from_another_ca_is_refused(self):
        with self.assertRaises(self.psycopg.OperationalError):
            self.connect(sslmode="verify-full", sslrootcert=self.other / "ca.crt")

    def test_the_wrong_host_name_is_refused(self):
        with self.assertRaises(self.psycopg.OperationalError):
            self.connect(host="127.0.0.1", sslmode="verify-full", sslrootcert=self.good / "ca.crt")


if __name__ == "__main__":
    unittest.main()
