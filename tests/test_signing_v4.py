"""Adversarial tests for CIC v4 verification, trust, range and local hooks."""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
VERIFY_PATH = ROOT / "tools/signing-v4/verify_range.py"
SPEC = __import__("importlib.util").util.spec_from_file_location("signing_v4_verify", VERIFY_PATH)
VERIFY = __import__("importlib.util").util.module_from_spec(SPEC)
SPEC.loader.exec_module(VERIFY)
PUSH_SPEC = __import__("importlib.util").util.spec_from_file_location(
    "signing_v4_pre_push", ROOT / "tools/signing-v4/pre_push.py")
PRE_PUSH = __import__("importlib.util").util.module_from_spec(PUSH_SPEC)
PUSH_SPEC.loader.exec_module(PRE_PUSH)


def run(cmd, *, cwd=None, env=None, check=True, input=None):
    proc = subprocess.run(cmd, cwd=cwd, env=env, input=input, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if check and proc.returncode:
        raise AssertionError(f"command failed ({proc.returncode}): {' '.join(map(str, cmd))}\n{proc.stdout}")
    return proc


class CICSigningV4Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="cir-signing-v4-tests-")
        cls.root = Path(cls.temp.name)
        cls.ca = cls.root / "ca"
        cls.ca.mkdir()
        cls._make_ca("primary", "Test Root", "Test Developer CA", "Test Signer")
        cls._make_ca("alternate", "Test Root", "Test Developer CA", "Unauthorized Signer")
        cls._make_rogue_leaf("primary", "Test Signer")
        # Two synthetic PKI eras for the two-bundle tests: era A expires first (2 days), era B later (20 days).
        cls._make_ca("eraa", "Test Root A", "Test Developer CA A", "Test Signer", days=2)
        cls._make_ca("erab", "Test Root B", "Test Developer CA B", "Test Signer", days=20)
        cls.clock_bin = cls.root / "clockbin"
        cls.clock_bin.mkdir()
        shim = cls.clock_bin / "openssl"
        shim.write_text("""#!/usr/bin/env python3
import os, sys
real = "/usr/bin/openssl"
args = sys.argv[1:]
at = os.environ.get("TEST_ATTIME_EPOCH")
if at and args and args[0] == "verify":
    args = [args[0], "-attime", at] + args[1:]
os.execv(real, [real] + args)
""", encoding="utf-8")
        shim.chmod(0o755)
        cls.trust = cls.root / "trust"
        cls.trust.mkdir()
        shutil.copyfile(cls.ca / "primary-root.pem", cls.trust / "root.pem")
        shutil.copyfile(cls.ca / "primary-intermediate.pem", cls.trust / "developer-ca.pem")
        pub = run(["openssl", "x509", "-in", str(cls.ca / "primary-leaf.pem"), "-noout", "-pubkey"]).stdout
        der = subprocess.run(["openssl", "pkey", "-pubin", "-outform", "DER"], input=pub.encode(),
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True).stdout
        cls.allowed_spki = hashlib.sha256(der).hexdigest()
        policy = {
            "schema_version": 1,
            "trust_bundle": "test-fixture",
            "root_sha256": hashlib.sha256((cls.trust / "root.pem").read_bytes()).hexdigest(),
            "intermediate_sha256": hashlib.sha256((cls.trust / "developer-ca.pem").read_bytes()).hexdigest(),
            "authorized_signers": [{"subject_cn": "Test Signer", "spki_sha256": cls.allowed_spki}],
        }
        (cls.trust / "trust.json").write_text(json.dumps(policy), encoding="utf-8")
        cls.curl_dir = cls.root / "bin"
        cls.curl_dir.mkdir()
        cls.fake_curl = cls.curl_dir / "curl"
        cls.fake_curl.write_text("""#!/usr/bin/env python3
import base64, json, os, subprocess, sys, tempfile
args=sys.argv[1:]
url=args[-1]
if 'transit/sign' in url:
    payload=json.loads(args[args.index('-d')+1])
    digest=base64.b64decode(payload['input'])
    with tempfile.NamedTemporaryFile() as f:
        f.write(digest); f.flush()
        sig=subprocess.check_output(['openssl','pkeyutl','-sign','-inkey',os.environ['TEST_SIGNING_KEY'],'-in',f.name])
    print(json.dumps({'data':{'signature':'vault:v1:'+base64.b64encode(sig).decode()}}))
elif 'data/crt' in url:
    cert=open(os.environ['TEST_SIGNER_CERT'], encoding='utf-8').read()
    print(json.dumps({'data':{'data':{'bar':cert}}}))
else:
    print('{}')
""", encoding="utf-8")
        cls.fake_curl.chmod(0o755)
        cls.token = cls.root / "token"
        cls.token.write_text("fixture-only\n", encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    @classmethod
    def _make_ca(cls, prefix, root_cn, intermediate_cn, leaf_cn, days=2):
        d = cls.ca
        root_key = d / f"{prefix}-root.key"
        root_cert = d / f"{prefix}-root.pem"
        run(["openssl", "req", "-new", "-x509", "-nodes", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
             "-keyout", str(root_key), "-out", str(root_cert), "-days", str(days), "-subj", f"/CN={root_cn}",
             "-addext", "basicConstraints=critical,CA:TRUE", "-addext", "keyUsage=critical,keyCertSign,cRLSign"])
        int_key, int_csr, int_cert = d / f"{prefix}-int.key", d / f"{prefix}-int.csr", d / f"{prefix}-intermediate.pem"
        run(["openssl", "req", "-new", "-nodes", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
             "-keyout", str(int_key), "-out", str(int_csr), "-subj", f"/CN={intermediate_cn}"])
        int_ext = d / f"{prefix}-int.ext"
        int_ext.write_text("basicConstraints=critical,CA:TRUE\nkeyUsage=critical,keyCertSign,cRLSign\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid,issuer\n", encoding="utf-8")
        run(["openssl", "x509", "-req", "-in", str(int_csr), "-CA", str(root_cert), "-CAkey", str(root_key), "-CAcreateserial",
             "-out", str(int_cert), "-days", str(days), "-extfile", str(int_ext)])
        leaf_key, leaf_csr, leaf_cert = d / f"{prefix}-leaf.key", d / f"{prefix}-leaf.csr", d / f"{prefix}-leaf.pem"
        run(["openssl", "req", "-new", "-nodes", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
             "-keyout", str(leaf_key), "-out", str(leaf_csr), "-subj", f"/CN={leaf_cn}"])
        leaf_ext = d / f"{prefix}-leaf.ext"
        leaf_ext.write_text("basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=clientAuth,emailProtection\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid,issuer\n", encoding="utf-8")
        run(["openssl", "x509", "-req", "-in", str(leaf_csr), "-CA", str(int_cert), "-CAkey", str(int_key), "-CAcreateserial",
             "-out", str(leaf_cert), "-days", str(days), "-extfile", str(leaf_ext)])

    @classmethod
    def _make_rogue_leaf(cls, prefix, leaf_cn):
        """A second leaf issued by the SAME intermediate and carrying the SAME subject as the authorised signer, but a different key."""
        d = cls.ca
        key, csr, cert = d / f"{prefix}-rogue.key", d / f"{prefix}-rogue.csr", d / f"{prefix}-rogue.pem"
        run(["openssl", "req", "-new", "-nodes", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
             "-keyout", str(key), "-out", str(csr), "-subj", f"/CN={leaf_cn}"])
        ext = d / f"{prefix}-rogue.ext"
        ext.write_text("basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=clientAuth,emailProtection\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid,issuer\n", encoding="utf-8")
        run(["openssl", "x509", "-req", "-in", str(csr), "-CA", str(d / f"{prefix}-intermediate.pem"), "-CAkey", str(d / f"{prefix}-int.key"),
             "-CAcreateserial", "-out", str(cert), "-days", "2", "-extfile", str(ext)])

    def setUp(self):
        self.temp_repo = tempfile.TemporaryDirectory(prefix="cir-signing-v4-repo-")
        self.repo = Path(self.temp_repo.name) / "repo"
        self.repo.mkdir()
        run(["git", "init", "-q"], cwd=self.repo)
        run(["git", "config", "user.name", "Gábor Z Sinkó"], cwd=self.repo)
        run(["git", "config", "user.email", "sinkog@centralinfracore.hu"], cwd=self.repo)
        tools = self.repo / "tools"
        shutil.copytree(ROOT / "tools", tools, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(ROOT / "trust", self.repo / "trust")
        (self.repo / "tools/signing-v4/repository.json").write_text(
            '{"schema_version":1,"repository":"CentralInfraResearch/test-signing-v4"}\n', encoding="utf-8")
        (self.repo / "tools/signing-v4/activation-baselines.json").write_text(
            '{"schema_version":1,"baselines":{"CentralInfraResearch/test-signing-v4":"BASELINE"}}\n', encoding="utf-8")
        # The base repository has no production baseline commit in this fixture;
        # replace the exact placeholder after the initial unsigned baseline exists.
        (self.repo / "baseline.txt").write_text("baseline\n", encoding="utf-8")
        run(["git", "add", "baseline.txt", "tools/signing-v4/repository.json", "tools/signing-v4/activation-baselines.json"], cwd=self.repo)
        run(["git", "-c", "core.hooksPath=/dev/null", "commit", "-q", "-m", "test activation baseline"], cwd=self.repo)
        activation = run(["git", "rev-parse", "HEAD"], cwd=self.repo).stdout.strip()
        baseline_path = self.repo / "tools/signing-v4/activation-baselines.json"
        baseline_path.write_text(json.dumps({"schema_version": 1, "baselines": {"CentralInfraResearch/test-signing-v4": activation}}), encoding="utf-8")
        run(["git", "add", "tools/signing-v4/activation-baselines.json"], cwd=self.repo)
        run(["git", "-c", "core.hooksPath=/dev/null", "commit", "-q", "-m", "record activation baseline"], cwd=self.repo)
        self.base = activation
        hook_dir = self.repo / ".git/hooks"
        hook_dir.mkdir(exist_ok=True)
        (hook_dir / "commit-msg").symlink_to(self.repo / "tools/git_hook_commit-msg.sh")
        self.env = os.environ.copy()
        self.env.update({
            "PATH": f"{self.curl_dir}:{self.env['PATH']}",
            "CIC_VAULT_TOKEN_FILE": str(self.token),
            "CIC_VAULT_CA_FILE": str(self.trust / "root.pem"),
            "VAULT_ADDR": "https://vault.fixture.invalid",
            "TEST_SIGNING_KEY": str(self.ca / "primary-leaf.key"),
            "TEST_SIGNER_CERT": str(self.ca / "primary-leaf.pem"),
            "CIC_V4_TEST_ALLOW_FILE_REMOTE": "1",
        })

    def tearDown(self):
        self.temp_repo.cleanup()

    def signed_commit(self, message="valid test commit"):
        (self.repo / "payload.txt").write_text("signed content\n", encoding="utf-8")
        run(["git", "add", "payload.txt"], cwd=self.repo)
        run(["git", "commit", "-q", "-m", message], cwd=self.repo, env=self.env)
        return run(["git", "rev-parse", "HEAD"], cwd=self.repo).stdout.strip()

    def prepare_push_baseline(self):
        # The fixture's second unsigned commit records the baseline in the test
        # repository. For push tests, treat its resulting HEAD as the activation
        # boundary so only the candidate commits are under test.
        self.base = run(["git", "rev-parse", "HEAD"], cwd=self.repo).stdout.strip()
        policy_path = self.repo / "tools/signing-v4/activation-baselines.json"
        policy = json.loads(policy_path.read_text(encoding="utf-8"))
        policy["baselines"]["CentralInfraResearch/test-signing-v4"] = self.base
        policy_path.write_text(json.dumps(policy), encoding="utf-8")

    def make_bare_remote(self):
        run(["bash", "tools/init-hooks.sh"], cwd=self.repo)
        bare = self.root / f"remote-{len(list(self.root.glob('remote-*.git')))}.git"
        run(["git", "init", "--bare", "-q", str(bare)])
        run(["git", "remote", "add", "origin", f"file://{bare}"], cwd=self.repo)
        run(["git", "push", "-q", "origin", f"{self.base}:refs/heads/main"], cwd=self.repo, env=self.env)
        return bare

    def verify(self, commits):
        return VERIFY.verify_commits(self.repo, commits, self.trust)

    def commit_tree(self, tree, parent, message, author_name="Gábor Z Sinkó", author_email="sinkog@centralinfracore.hu",
                    committer_name="Gábor Z Sinkó", committer_email="sinkog@centralinfracore.hu"):
        env = self.env.copy()
        env.update({"GIT_AUTHOR_NAME": author_name, "GIT_AUTHOR_EMAIL": author_email,
                    "GIT_COMMITTER_NAME": committer_name, "GIT_COMMITTER_EMAIL": committer_email})
        proc = subprocess.run(["git", "commit-tree", tree, "-p", parent], cwd=self.repo, env=env,
                              input=message, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if proc.returncode:
            raise AssertionError(proc.stdout)
        return proc.stdout.strip()

    def test_valid_v4_and_vaultless_offline_verification(self):
        commit = self.signed_commit()
        result = self.verify([commit])
        self.assertEqual(result[commit], "v4")

    def test_untrusted_git_environment_cannot_redirect_verification(self):
        commit = self.signed_commit()
        other = self.root / "untrusted-git-context"
        other.mkdir()
        run(["git", "init", "-q"], cwd=other)
        env = os.environ.copy()
        env.update({"GIT_DIR": str(other / ".git"), "GIT_WORK_TREE": str(other),
                    "GIT_INDEX_FILE": str(other / "index"), "GIT_CONFIG_COUNT": "1",
                    "GIT_CONFIG_KEY_0": "core.quotePath", "GIT_CONFIG_VALUE_0": "false"})
        parent = run(["git", "rev-parse", f"{commit}^"], cwd=self.repo).stdout.strip()
        proc = run([sys.executable, str(VERIFY_PATH), "--repo", str(self.repo),
                    "--base", parent, "--head", commit, "--trust-dir", str(self.trust)],
                   cwd=self.root, env=env, check=False)
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertIn(f"PASS {commit} v4", proc.stdout)

    def test_unsigned_commit_is_rejected(self):
        (self.repo / "unsigned.txt").write_text("unsigned\n", encoding="utf-8")
        run(["git", "add", "unsigned.txt"], cwd=self.repo)
        run(["git", "-c", "core.hooksPath=/dev/null", "commit", "-q", "--no-verify", "-m", "unsigned"], cwd=self.repo)
        commit = run(["git", "rev-parse", "HEAD"], cwd=self.repo).stdout.strip()
        with self.assertRaises(VERIFY.VerificationError):
            self.verify([commit])

    def test_remote_repository_identity_is_required(self):
        script = self.repo / "tools/signing-v4/pre_push.py"
        env = self.env.copy()
        proc = subprocess.run([sys.executable, str(script), "origin", "https://github.com/other-owner/other-repo.git"],
                              cwd=self.repo, env=env, input="", text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("does not match the repository identity", proc.stdout)

    def test_tree_change_invalidates_v4_digest(self):
        commit = self.signed_commit()
        message = run(["git", "show", "-s", "--format=%B", commit], cwd=self.repo).stdout
        (self.repo / "payload.txt").write_text("modified content\n", encoding="utf-8")
        run(["git", "add", "payload.txt"], cwd=self.repo)
        tree = run(["git", "write-tree"], cwd=self.repo).stdout.strip()
        tampered = self.commit_tree(tree, self.base, message)
        with self.assertRaises(VERIFY.VerificationError):
            self.verify([tampered])

    def test_author_change_invalidates_v4_digest(self):
        commit = self.signed_commit()
        tree = run(["git", "rev-parse", f"{commit}^{{tree}}"], cwd=self.repo).stdout.strip()
        message = run(["git", "show", "-s", "--format=%B", commit], cwd=self.repo).stdout
        tampered = self.commit_tree(tree, self.base, message, author_name="Changed Author", author_email="changed@example.invalid")
        with self.assertRaises(VERIFY.VerificationError):
            self.verify([tampered])

    def test_committer_change_invalidates_v4_digest(self):
        commit = self.signed_commit()
        tree = run(["git", "rev-parse", f"{commit}^{{tree}}"], cwd=self.repo).stdout.strip()
        message = run(["git", "show", "-s", "--format=%B", commit], cwd=self.repo).stdout
        tampered = self.commit_tree(tree, self.base, message, committer_name="Changed Committer", committer_email="changed@example.invalid")
        with self.assertRaises(VERIFY.VerificationError):
            self.verify([tampered])

    def test_message_change_invalidates_v4_digest(self):
        commit = self.signed_commit()
        tree = run(["git", "rev-parse", f"{commit}^{{tree}}"], cwd=self.repo).stdout.strip()
        message = run(["git", "show", "-s", "--format=%B", commit], cwd=self.repo).stdout.replace("valid test commit", "changed message", 1)
        tampered = self.commit_tree(tree, self.base, message)
        with self.assertRaises(VERIFY.VerificationError):
            self.verify([tampered])

    def test_replaced_certificate_is_rejected(self):
        commit = self.signed_commit()
        tree = run(["git", "rev-parse", f"{commit}^{{tree}}"], cwd=self.repo).stdout.strip()
        message = run(["git", "show", "-s", "--format=%B", commit], cwd=self.repo).stdout
        original = (self.ca / "primary-leaf.pem").read_text(encoding="utf-8")
        replacement = (self.ca / "alternate-leaf.pem").read_text(encoding="utf-8")
        message = message.replace(original.strip(), replacement.strip())
        tampered = self.commit_tree(tree, self.base, message)
        with self.assertRaises(VERIFY.VerificationError):
            self.verify([tampered])

    # ---- two-bundle transition (trust root holds one directory per bundle) ----
    @classmethod
    def _spki_of(cls, leaf):
        pub = run(["openssl", "x509", "-in", str(leaf), "-noout", "-pubkey"]).stdout
        der = subprocess.run(["openssl", "pkey", "-pubin", "-outform", "DER"], input=pub.encode(),
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True).stdout
        return hashlib.sha256(der).hexdigest()

    def make_bundle(self, base, name, era, *, cn="Test Signer", root_from=None, spki_from=None):
        d = Path(base) / name
        d.mkdir(parents=True)
        root_src = self.ca / f"{root_from or era}-root.pem"
        shutil.copyfile(root_src, d / "root.pem")
        shutil.copyfile(self.ca / f"{era}-intermediate.pem", d / "developer-ca.pem")
        (d / "trust.json").write_text(json.dumps({
            "schema_version": 1, "trust_bundle": name,
            "root_sha256": hashlib.sha256((d / "root.pem").read_bytes()).hexdigest(),
            "intermediate_sha256": hashlib.sha256((d / "developer-ca.pem").read_bytes()).hexdigest(),
            "authorized_signers": [{"subject_cn": cn, "spki_sha256": self._spki_of(self.ca / f"{spki_from or era}-leaf.pem")}],
        }), encoding="utf-8")
        return d

    def two_bundle_root(self):
        base = self.root / f"bundles-{len(list(self.root.glob('bundles-*')))}"
        base.mkdir()
        self.make_bundle(base, "cic-a", "eraa")
        self.make_bundle(base, "cic-b", "erab")
        return base

    def signed_as(self, era, message):
        self.env["TEST_SIGNING_KEY"] = str(self.ca / f"{era}-leaf.key")
        self.env["TEST_SIGNER_CERT"] = str(self.ca / f"{era}-leaf.pem")
        (self.repo / f"payload-{hashlib.sha256(message.encode()).hexdigest()[:12]}.txt").write_text(message + "\n", encoding="utf-8")
        run(["git", "add", "-A"], cwd=self.repo)
        run(["git", "commit", "-q", "-m", message], cwd=self.repo, env=self.env)
        return run(["git", "rev-parse", "HEAD"], cwd=self.repo).stdout.strip()

    def verify_at(self, commits, trust_root, days_ahead=0):
        old = dict(os.environ)
        try:
            if days_ahead:
                os.environ["PATH"] = f"{self.clock_bin}:{old['PATH']}"
                os.environ["TEST_ATTIME_EPOCH"] = str(int(__import__("time").time()) + days_ahead * 86400)
            return VERIFY.verify_commits(self.repo, commits, trust_root)
        finally:
            os.environ.clear(); os.environ.update(old)

    def test_two_bundles_verify_both_eras(self):
        root = self.two_bundle_root()
        a = self.signed_as("eraa", "commit signed in era A")
        b = self.signed_as("erab", "commit signed in era B")
        self.assertEqual(self.verify_at([a, b], root), {a: "v4", b: "v4"})

    def test_missing_bundle_for_signer_is_rejected(self):
        root = self.two_bundle_root()
        shutil.rmtree(root / "cic-b")
        commit = self.signed_as("erab", "era B commit, only bundle A present")
        with self.assertRaisesRegex(VERIFY.VerificationError, "matches 0 trust bundles"):
            self.verify_at([commit], root)

    def test_ambiguous_signer_in_two_bundles_is_rejected(self):
        base = self.root / f"bundles-amb-{len(list(self.root.glob('bundles-amb-*')))}"
        base.mkdir()
        self.make_bundle(base, "cic-a", "erab")
        self.make_bundle(base, "cic-b", "erab")
        commit = self.signed_as("erab", "key authorised by two bundles")
        with self.assertRaisesRegex(VERIFY.VerificationError, "matches 2 trust bundles"):
            self.verify_at([commit], base)

    def test_authorized_key_under_the_other_root_is_rejected(self):
        base = self.root / f"bundles-root-{len(list(self.root.glob('bundles-root-*')))}"
        base.mkdir()
        self.make_bundle(base, "cic-a", "eraa")
        self.make_bundle(base, "cic-b", "erab", root_from="eraa")  # era B key pinned to era A root
        commit = self.signed_as("erab", "era B key against the era A root")
        with self.assertRaises(VERIFY.VerificationError):
            self.verify_at([commit], base)

    def test_authorized_key_with_other_subject_is_rejected(self):
        base = self.root / f"bundles-cn-{len(list(self.root.glob('bundles-cn-*')))}"
        base.mkdir()
        self.make_bundle(base, "cic-a", "eraa", cn="Someone Else")
        commit = self.signed_as("eraa", "authorised key, wrong subject")
        with self.assertRaisesRegex(VERIFY.VerificationError, "subject does not match"):
            self.verify_at([commit], base)

    def test_stray_entry_in_trust_root_is_rejected(self):
        root = self.two_bundle_root()
        (root / "stray.txt").write_text("not a bundle\n", encoding="utf-8")
        commit = self.signed_as("eraa", "stray entry next to the bundles")
        with self.assertRaises(VERIFY.VerificationError):
            self.verify_at([commit], root)

    def test_chain_expiry_applies_to_each_bundle_independently(self):
        root = self.two_bundle_root()
        a = self.signed_as("eraa", "era A, checked after its expiry")
        b = self.signed_as("erab", "era B, checked after era A expiry")
        self.assertEqual(self.verify_at([a], root)[a], "v4")              # before expiry: both valid
        self.assertEqual(self.verify_at([b], root)[b], "v4")
        with self.assertRaises(VERIFY.VerificationError):                  # day +10: era A expired
            self.verify_at([a], root, days_ahead=10)
        self.assertEqual(self.verify_at([b], root, days_ahead=10)[b], "v4")  # era B still valid
        with self.assertRaises(VERIFY.VerificationError):                  # day +30: both expired
            self.verify_at([b], root, days_ahead=30)

    def test_full_pre_push_two_bundles_before_and_after_expiry(self):
        self.prepare_push_baseline()
        shutil.rmtree(self.repo / "trust")
        shutil.copytree(self.two_bundle_root(), self.repo / "trust")
        bare = self.make_bare_remote()
        env = self.env.copy()
        a = self.signed_as("eraa", "push: era A")
        b = self.signed_as("erab", "push: era B")
        ok = run(["git", "push", "origin", f"{b}:refs/heads/both-eras"], cwd=self.repo, env=env, check=False)
        self.assertEqual(ok.returncode, 0, ok.stdout)
        self.assertEqual(run(["git", "--git-dir", str(bare), "rev-parse", "refs/heads/both-eras"], cwd=self.repo).stdout.strip(), b)
        late = self.env.copy()
        late["PATH"] = f"{self.clock_bin}:{late['PATH']}"
        late["TEST_ATTIME_EPOCH"] = str(int(__import__("time").time()) + 10 * 86400)
        c = self.signed_as("eraa", "push: era A after its expiry")
        rej = run(["git", "push", "origin", f"{c}:refs/heads/era-a-late"], cwd=self.repo, env=late, check=False)
        self.assertNotEqual(rej.returncode, 0, rej.stdout)
        absent = run(["git", "--git-dir", str(bare), "show-ref", "--verify", "refs/heads/era-a-late"], cwd=self.repo, check=False)
        self.assertNotEqual(absent.returncode, 0)
        run(["git", "reset", "-q", "--hard", b], cwd=self.repo)  # d must not descend from the rejected era A commit
        d = self.signed_as("erab", "push: era B after era A expiry")
        # Fast-forward of an existing ref re-verifies only the commits after the remote tip: era B is still valid.
        late_ok = run(["git", "push", "origin", f"{d}:refs/heads/both-eras"], cwd=self.repo, env=late, check=False)
        self.assertEqual(late_ok.returncode, 0, late_ok.stdout)
        # A NEW ref verifies every commit since the activation baseline, era A commits included: the expired chain is rejected, not waived.
        fresh = run(["git", "push", "origin", f"{d}:refs/heads/new-ref-after-expiry"], cwd=self.repo, env=late, check=False)
        self.assertNotEqual(fresh.returncode, 0, fresh.stdout)

    def test_unauthorized_leaf_under_the_trusted_chain_is_rejected(self):
        # Valid chain, matching subject, different key: only the key authorisation can reject this commit.
        self.env["TEST_SIGNING_KEY"] = str(self.ca / "primary-rogue.key")
        self.env["TEST_SIGNER_CERT"] = str(self.ca / "primary-rogue.pem")
        commit = self.signed_commit("rogue leaf under the trusted chain")
        with self.assertRaisesRegex(VERIFY.VerificationError, "unauthorized signer key|matches 0 trust bundles"):
            self.verify([commit])

    def test_unauthorized_signer_key_is_rejected(self):
        self.env["TEST_SIGNING_KEY"] = str(self.ca / "alternate-leaf.key")
        self.env["TEST_SIGNER_CERT"] = str(self.ca / "alternate-leaf.pem")
        commit = self.signed_commit("unauthorized signer")
        with self.assertRaises(VERIFY.VerificationError):
            self.verify([commit])

    def test_v3_commit_is_rejected_even_when_cryptographically_valid(self):
        hook = self.repo / "tools/git_hook_commit-msg.sh"
        source = hook.read_text(encoding="utf-8").replace('MANIFEST_VERSION="cic-tree-manifest/v4"', 'MANIFEST_VERSION="cic-tree-manifest/v3"')
        hook.write_text(source, encoding="utf-8")
        commit = self.signed_commit("valid old v3 method")
        with self.assertRaisesRegex(VERIFY.VerificationError, "new commit is not signed with v4"):
            self.verify([commit])

    def test_mixed_good_and_bad_chain_is_rejected(self):
        good = self.signed_commit()
        (self.repo / "later.txt").write_text("unsigned later commit\n", encoding="utf-8")
        run(["git", "add", "later.txt"], cwd=self.repo)
        run(["git", "-c", "core.hooksPath=/dev/null", "commit", "-q", "--no-verify", "-m", "unsigned later"], cwd=self.repo)
        bad = run(["git", "rev-parse", "HEAD"], cwd=self.repo).stdout.strip()
        with self.assertRaises(VERIFY.VerificationError):
            self.verify([good, bad])

    def test_content_introducing_unsigned_merge_is_rejected(self):
        signed = self.signed_commit()
        (self.repo / "merge-content.txt").write_text("merge adds content\n", encoding="utf-8")
        run(["git", "add", "merge-content.txt"], cwd=self.repo)
        tree = run(["git", "write-tree"], cwd=self.repo).stdout.strip()
        env = self.env.copy()
        env.update({"GIT_AUTHOR_NAME": "Gábor Z Sinkó", "GIT_AUTHOR_EMAIL": "sinkog@centralinfracore.hu",
                    "GIT_COMMITTER_NAME": "Gábor Z Sinkó", "GIT_COMMITTER_EMAIL": "sinkog@centralinfracore.hu"})
        second_parent = self.base
        proc = subprocess.run(["git", "commit-tree", tree, "-p", signed, "-p", second_parent], cwd=self.repo,
                              env=env, input="unsigned content merge\n", text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.assertEqual(proc.returncode, 0, proc.stdout)
        with self.assertRaises(VERIFY.VerificationError):
            self.verify([proc.stdout.strip()])

    def test_no_content_merge_is_accounted_for_by_signed_parent(self):
        signed = self.signed_commit()
        tree = run(["git", "rev-parse", f"{signed}^{{tree}}"], cwd=self.repo).stdout.strip()
        env = self.env.copy()
        env.update({"GIT_AUTHOR_NAME": "Gábor Z Sinkó", "GIT_AUTHOR_EMAIL": "sinkog@centralinfracore.hu",
                    "GIT_COMMITTER_NAME": "Gábor Z Sinkó", "GIT_COMMITTER_EMAIL": "sinkog@centralinfracore.hu"})
        proc = subprocess.run(["git", "commit-tree", tree, "-p", signed, "-p", self.base], cwd=self.repo,
                              env=env, input="content-free merge\n", text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertEqual(self.verify([proc.stdout.strip()])[proc.stdout.strip()], "merge-no-content")

    def test_stale_hook_provenance_is_rejected(self):
        run(["bash", "tools/init-hooks.sh"], cwd=self.repo)
        bad = self.repo / ".git/cic-signing-v4-hooks/pre-push"
        bad.unlink()
        bad.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        bad.chmod(0o755)
        result = run(["bash", "tools/check-hook-provenance.sh"], cwd=self.repo, check=False)
        self.assertNotEqual(result.returncode, 0)

    def test_modified_hook_implementation_is_rejected_after_install(self):
        run(["bash", "tools/init-hooks.sh"], cwd=self.repo)
        wrapper = self.repo / "tools/signing-v4/pre-push.sh"
        wrapper.write_text(wrapper.read_text(encoding="utf-8") + "\n# changed after installation\n", encoding="utf-8")
        result = run(["bash", "tools/check-hook-provenance.sh"], cwd=self.repo, check=False)
        self.assertNotEqual(result.returncode, 0)

    def test_shallow_history_is_rejected(self):
        self.signed_commit()
        clone = self.root / "shallow-clone"
        run(["git", "clone", "--depth=1", f"file://{self.repo}", str(clone)])
        with self.assertRaisesRegex(VERIFY.VerificationError, "shallow or indeterminate Git history"):
            VERIFY.introduced_commits(clone, self.base, run(["git", "rev-parse", "HEAD"], cwd=clone).stdout.strip())

    def test_installer_is_idempotent_and_worktree_specific(self):
        run(["bash", "tools/init-hooks.sh"], cwd=self.repo)
        first = run(["git", "rev-parse", "--path-format=absolute", "--git-path", "hooks"], cwd=self.repo).stdout.strip()
        run(["bash", "tools/init-hooks.sh"], cwd=self.repo)
        second = run(["git", "rev-parse", "--path-format=absolute", "--git-path", "hooks"], cwd=self.repo).stdout.strip()
        self.assertEqual(first, second)
        run(["bash", "tools/check-hook-provenance.sh"], cwd=self.repo)
        worktree = self.root / "linked-worktree"
        run(["git", "worktree", "add", "-q", str(worktree), "-b", "hook-worktree"], cwd=self.repo)
        shutil.copytree(ROOT / "tools", worktree / "tools", dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(ROOT / "trust", worktree / "trust", dirs_exist_ok=True)
        (worktree / "tools/signing-v4/repository.json").write_text(
            '{"schema_version":1,"repository":"CentralInfraResearch/test-signing-v4"}\n', encoding="utf-8")
        run(["bash", "tools/init-hooks.sh"], cwd=worktree)
        worktree_hooks = run(["git", "rev-parse", "--path-format=absolute", "--git-path", "hooks"], cwd=worktree).stdout.strip()
        self.assertNotEqual(first, worktree_hooks)
        run(["bash", "tools/check-hook-provenance.sh"], cwd=worktree)

    def test_failed_pre_push_leaves_remote_ref_unchanged(self):
        run(["bash", "tools/init-hooks.sh"], cwd=self.repo)
        bare = self.root / "remote.git"
        run(["git", "init", "--bare", "-q", str(bare)])
        run(["git", "remote", "add", "origin", f"file://{bare}"], cwd=self.repo)
        run(["git", "push", "-q", "origin", f"{self.base}:refs/heads/main"], cwd=self.repo, env=self.env)
        (self.repo / "rejected.txt").write_text("unsigned\n", encoding="utf-8")
        run(["git", "add", "rejected.txt"], cwd=self.repo)
        run(["git", "-c", "core.hooksPath=/dev/null", "commit", "-q", "--no-verify", "-m", "unsigned push candidate"], cwd=self.repo)
        before = run(["git", "--git-dir", str(bare), "rev-parse", "refs/heads/main"], cwd=self.repo).stdout.strip()
        pushed = run(["git", "push", "origin", "HEAD:refs/heads/unsigned"], cwd=self.repo, env=self.env, check=False)
        self.assertNotEqual(pushed.returncode, 0, pushed.stdout)
        after = run(["git", "--git-dir", str(bare), "rev-parse", "refs/heads/main"], cwd=self.repo).stdout.strip()
        self.assertEqual(before, after)
        absent = run(["git", "--git-dir", str(bare), "show-ref", "--verify", "refs/heads/unsigned"], cwd=self.repo, check=False)
        self.assertNotEqual(absent.returncode, 0)

    def test_multi_ref_push_checks_every_new_branch_before_remote_update(self):
        self.prepare_push_baseline()
        bare = self.make_bare_remote()
        valid = self.signed_commit("valid branch in multi-ref push")
        (self.repo / "multi-ref-unsigned.txt").write_text("unsigned\n", encoding="utf-8")
        run(["git", "add", "multi-ref-unsigned.txt"], cwd=self.repo)
        run(["git", "-c", "core.hooksPath=/dev/null", "commit", "-q", "--no-verify",
             "-m", "unsigned branch in multi-ref push"], cwd=self.repo)
        invalid = run(["git", "rev-parse", "HEAD"], cwd=self.repo).stdout.strip()
        pushed = run(["git", "push", "origin",
                      f"{valid}:refs/heads/valid-candidate",
                      f"{invalid}:refs/heads/invalid-candidate"],
                     cwd=self.repo, env=self.env, check=False)
        self.assertNotEqual(pushed.returncode, 0, pushed.stdout)
        for ref in ("refs/heads/valid-candidate", "refs/heads/invalid-candidate"):
            result = run(["git", "--git-dir", str(bare), "show-ref", "--verify", ref],
                         cwd=self.repo, check=False)
            self.assertNotEqual(result.returncode, 0, f"remote ref unexpectedly created: {ref}")

    def test_new_annotated_tag_rejects_unsigned_target(self):
        self.prepare_push_baseline()
        bare = self.make_bare_remote()
        (self.repo / "tag-unsigned.txt").write_text("unsigned\n", encoding="utf-8")
        run(["git", "add", "tag-unsigned.txt"], cwd=self.repo)
        run(["git", "-c", "core.hooksPath=/dev/null", "commit", "-q", "--no-verify",
             "-m", "unsigned tagged target"], cwd=self.repo)
        invalid = run(["git", "rev-parse", "HEAD"], cwd=self.repo).stdout.strip()
        run(["git", "tag", "-a", "v4-invalid", invalid, "-m", "unsigned target"], cwd=self.repo)
        rejected = run(["git", "push", "origin", "refs/tags/v4-invalid"],
                       cwd=self.repo, env=self.env, check=False)
        self.assertNotEqual(rejected.returncode, 0, rejected.stdout)
        absent = run(["git", "--git-dir", str(bare), "show-ref", "--verify", "refs/tags/v4-invalid"],
                     cwd=self.repo, check=False)
        self.assertNotEqual(absent.returncode, 0)

    def test_ref_deletion_update_introduces_no_commit_objects(self):
        zero = "0" * 40
        updates = PRE_PUSH.parse_updates(
            f"({zero}) {zero} refs/heads/old {self.base}\n"
            f"({zero}) {zero} refs/tags/old {self.base}\n"
        )
        self.assertEqual(PRE_PUSH.collect_commits(updates, "CentralInfraResearch/test-signing-v4"), set())


if __name__ == "__main__":
    unittest.main(verbosity=2)
