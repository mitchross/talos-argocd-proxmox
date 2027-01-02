package store

import (
	"bytes"
	"crypto/rand"
	"io"
	"os"
	"testing"
	"time"

	"github.com/stretchr/testify/require"

	"github.com/siderolabs/omni/client/pkg/omni/resources/omni"
	"github.com/siderolabs/omni/internal/backend/runtime/omni/controllers/omni/etcdbackup"
	"github.com/siderolabs/omni/internal/backend/runtime/omni/controllers/omni/internal/etcdbackup/crypt"
	"github.com/siderolabs/omni/internal/backend/runtime/omni/controllers/omni/internal/etcdbackup/s3store"
)

// Run only in the loopback-only lab. Use Omni's release code on both paths.
func TestRustFSRoundTrip(t *testing.T) {
	ctx := t.Context()
	cfg := omni.NewEtcdBackupS3Conf()
	s := cfg.TypedSpec().Value
	s.Endpoint = "http://127.0.0.1:9000"
	s.Bucket, s.Region = "omni-etcd", "us-east-1"
	s.AccessKeyId, s.SecretAccessKey = "omni-lab", os.Getenv("LAB_KEY")
	require.NotEmpty(t, s.SecretAccessKey)
	openStore := func() etcdbackup.Store {
		client, bucket, err := S3ClientFromResource(ctx, cfg)
		require.NoError(t, err)
		return crypt.NewStore(s3store.NewStore(client, bucket, 0, 0))
	}
	before, err := os.ReadFile("/tmp/source.db")
	require.NoError(t, err)
	require.Greater(t, len(before), 1<<20)
	key := make([]byte, 32)
	_, err = rand.Read(key)
	require.NoError(t, err)
	desc := etcdbackup.Description{
		Timestamp:   time.Now().UTC().Truncate(time.Second),
		ClusterName: "synthetic",
		ClusterUUID: "00000000-0000-4000-8000-000000000001",
		EncryptionData: etcdbackup.EncryptionData{
			EncryptionKey: key, AESCBCEncryptionSecret: "lab-a", SecretboxEncryptionSecret: "lab-b",
		},
	}
	require.NoError(t, openStore().Upload(ctx, desc, bytes.NewReader(before)))
	store := openStore()
	entries, err := store.ListBackups(ctx, desc.ClusterUUID)
	require.NoError(t, err)
	var names []string
	for info, err := range entries {
		require.NoError(t, err)
		require.Positive(t, info.Size)
		names = append(names, info.Snapshot)
	}
	require.Equal(t, []string{etcdbackup.CreateSnapshotName(desc.Timestamp)}, names)
	meta, reader, err := store.Download(ctx, key, desc.ClusterUUID, names[0])
	require.NoError(t, err)
	after, err := io.ReadAll(reader)
	require.NoError(t, err)
	require.NoError(t, reader.Close())
	require.Equal(t, "lab-a", meta.AESCBCEncryptionSecret)
	require.Equal(t, "lab-b", meta.SecretboxEncryptionSecret)
	require.True(t, bytes.Equal(before, after), "snapshot bytes differ")
	require.NoError(t, os.WriteFile("/tmp/restored.db", after, 0600))
	t.Logf("%d bytes recovered and compared", len(after))
}
