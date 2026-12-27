import hashlib
import json
import tempfile
from pathlib import Path
import unittest
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import taskcheck

class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.bundle = json.loads((Path(__file__).resolve().parents[1]/"examples/recovered.json").read_text())
        self.refs=[]
        for event in self.bundle["events"]:
            if event["type"]=="success":
                value=event["step"].encode()
                digest=hashlib.sha256(value).hexdigest()
                (self.root/digest).write_bytes(value)
                ref="sha256:"+digest; event["evidence_refs"]=[ref]; self.refs.append(ref)
            elif event["type"]=="handoff":
                event["reference"]=self.refs[-1]
    def result(self): return taskcheck.evaluate(self.bundle, self.root)
    def codes(self): return [f["code"] for f in self.result()["findings"]]
    def test_clean_binding(self):
        result=self.result(); self.assertEqual(result["blockers"],0)
        self.assertEqual(result["evidence_verification"]["valid"],4)
    def test_legacy_unchanged(self):
        self.assertNotIn("evidence_verification",taskcheck.evaluate(self.bundle))
    def test_missing_content(self):
        (self.root/self.refs[0][7:]).unlink()
        self.assertIn("EVIDENCE_INVALID",self.codes()); self.assertEqual(self.result()["required_completed"],0)
    def test_tampered(self):
        (self.root/self.refs[1][7:]).write_bytes(b"tampered")
        self.assertIn("EVIDENCE_INVALID",self.codes()); self.assertEqual(self.result()["required_completed"],1)
    def test_handoff_not_bound(self):
        next(e for e in self.bundle["events"] if e["type"]=="handoff")["reference"]=self.refs[1]
        self.assertIn("HANDOFF_EVIDENCE_INVALID",self.codes())
    def test_path_traversal_reference_rejected(self):
        next(e for e in self.bundle["events"] if e["type"]=="success")["evidence_refs"]=["../../etc/passwd"]
        self.assertIn("EVIDENCE_INVALID",self.codes())
    def test_symlink_rejected(self):
        path=self.root/self.refs[0][7:]; data=path.read_bytes(); path.unlink(); other=self.root/"other";other.write_bytes(data)
        try: path.symlink_to(other)
        except (OSError,NotImplementedError): self.skipTest("symlink unsupported")
        self.assertIn("EVIDENCE_INVALID",self.codes())
    def test_directory_rejected(self):
        path=self.root/self.refs[0][7:]; path.unlink();path.mkdir()
        self.assertIn("EVIDENCE_INVALID",self.codes())
    def test_missing_directory(self):
        with self.assertRaises(taskcheck.InputError): taskcheck.evaluate(self.bundle,self.root/"unavailable")
    def test_cli_hash_failure(self):
        bundlepath=self.root/"bundle.json"; bundlepath.write_text(json.dumps(self.bundle))
        with redirect_stdout(StringIO()): self.assertEqual(taskcheck.main([str(bundlepath),"--evidence-dir",str(self.root)]),0)
        (self.root/self.refs[2][7:]).write_bytes(b"tamper")
        with redirect_stdout(StringIO()): self.assertEqual(taskcheck.main([str(bundlepath),"--evidence-dir",str(self.root)]),1)
    def test_oversized_blob(self):
        path=self.root/self.refs[0][7:]
        with path.open("wb") as f: f.truncate(64*1024**2+1)
        self.assertIn("EVIDENCE_INVALID",self.codes())
