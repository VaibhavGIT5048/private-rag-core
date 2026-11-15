"""scripts/ssh-vm.sh: the VM is reached only through OCI Bastion, with the owner's key, and the tunnel never outlives
the script or listens beyond this machine."""

import os
import subprocess
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "ssh-vm.sh"


class SshVm(unittest.TestCase):
    def setUp(self):
        self.text = SCRIPT.read_text()

    def test_it_is_a_valid_executable_script(self):
        self.assertTrue(os.access(SCRIPT, os.X_OK))
        self.assertEqual(subprocess.run(["bash", "-n", str(SCRIPT)]).returncode, 0)

    def test_it_goes_through_the_bastion_with_the_public_half_of_the_key(self):
        self.assertIn("host.bastion.$REGION.oci.oraclecloud.com", self.text)
        self.assertIn('--ssh-public-key-file "$KEY.pub"', self.text)
        self.assertNotIn("89.168.111.203", self.text)              # never the VM's public address

    def test_the_tunnel_listens_only_here_and_is_closed_on_exit(self):
        self.assertIn('-L "127.0.0.1:$PORT:$TARGET_IP:22"', self.text)
        self.assertIn("trap 'ssh -S \"$socket\" -O exit", self.text)

    def test_a_session_about_to_expire_is_not_reused(self):
        self.assertIn("MIN_LEFT=600", self.text)
        self.assertIn("left > min_left", self.text)

    def test_without_the_oci_cli_it_says_how_to_get_it(self):
        env = {"PATH": "/usr/bin:/bin", "HOME": os.environ.get("HOME", "/tmp")}
        result = subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("brew install oci-cli", result.stderr)
