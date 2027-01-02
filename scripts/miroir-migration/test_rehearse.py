"""The preview must not invent a backup path or copy an unsafe restore policy."""
import copy
import unittest

from rehearse import GROUP, REPO, candidate


def fixture():
    row = dict(namespace="app", pvc="recovered", storage_class="longhorn", proposed_gib="2",
               destination="miroir-standard", migration="quiesce + Kopiur restore", kopia_path="/pvc/data")
    source = dict(metadata={}, status=dict(phase="Bound"),
                  spec=dict(storageClassName="longhorn", accessModes=["ReadWriteOnce"],
                            dataSourceRef=dict(apiGroup=GROUP, kind="Restore", name="old")))
    mover = dict(securityContext=dict(runAsUser=568))
    restore = dict(spec=dict(mover=copy.deepcopy(mover), repository=REPO,
                             source=dict(fromPolicy=dict(name="data")), policy=dict(onMissingSnapshot="Continue")))
    identity = dict(hostname="app", username="data")
    resolved = dict(**identity, sourcePath="/pvc/data")
    policy = dict(metadata=dict(namespace="app", name="data"),
                  spec=dict(identity=identity, repository=REPO, mover=mover,
                            sources=[dict(pvc=dict(name="recovered"), readOnly=True)]),
                  status=dict(resolved=dict(identity=resolved), lastSuccessfulSnapshot="now",
                              runOutcome=dict(cells=[dict(verdict="Succeeded", snapshot="upload")])))
    snapshot = dict(metadata={}, spec=dict(policyRef=dict(name="data")),
                    status=dict(phase="Succeeded", stats=dict(sizeBytes=42), timing=dict(endTime="now"),
                                recorded=dict(uid=568), snapshot=dict(kopiaSnapshotID="id", identity=resolved),
                                resolved=dict(repository=REPO, sources=[dict(pvc="app/recovered", sourcePath="/pvc/data")])))
    return (row, "data", {("app", "recovered"): source}, {("app", "old"): restore},
            {("app", "data"): policy}, {("app", "upload"): snapshot})


class RestorePreview(unittest.TestCase):
    def test_preserve_original_identity(self):
        args = fixture()
        before = copy.deepcopy(args)
        restore, claim = candidate(*args)
        self.assertEqual(before, args)
        self.assertEqual(restore["spec"]["source"], {"snapshotRef": {"name": "upload"}})
        self.assertEqual(restore["spec"]["policy"]["onMissingSnapshot"], "Fail")
        self.assertEqual(restore["spec"]["mover"]["securityContext"], {"runAsUser": 568})
        self.assertEqual(claim["spec"]["dataSourceRef"]["name"], restore["metadata"]["name"])
        self.assertEqual(claim["spec"]["storageClassName"], "miroir-standard")
        self.assertNotEqual(claim["metadata"]["name"], "recovered")

    def test_stop_on_unsafe_upload(self):
        for change in (dict(stats=dict(sizeBytes=0)), dict(stats=dict(sizeBytes=2**31)),
                       dict(timing=dict(endTime="old")), dict(recorded=dict(uid=0)),
                       dict(snapshot=dict(kopiaSnapshotID="id", identity={})),
                       dict(resolved=dict(repository=REPO, sources=[]))):
            args = fixture()
            args[5]["app", "upload"]["status"].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                candidate(*args)

    def test_no_target_reuse_or_owner_change(self):
        args = fixture()
        args[2]["app", "recovered-miroir-check"] = {}
        with self.assertRaisesRegex(ValueError, "exists"):
            candidate(*args)
        args = fixture()
        args[3]["app", "old"]["spec"]["mover"]["privilegedMode"] = True
        with self.assertRaisesRegex(ValueError, "mover"):
            candidate(*args)
