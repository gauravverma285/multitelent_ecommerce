#!/bin/sh
# Local S3-compatible object storage (SeaweedFS) for development.
# MinIO no longer publishes public container images, so it is not used.
# Production uses a managed S3-compatible service; nothing here is deployed.
set -eu

cat > /tmp/s3.json <<EOF
{
  "identities": [
    {
      "name": "commerce",
      "credentials": [{ "accessKey": "${S3_ACCESS_KEY}", "secretKey": "${S3_SECRET_KEY}" }],
      "actions": ["Admin", "Read", "Write", "List", "Tagging"]
    }
  ]
}
EOF

exec weed server -dir=/data -s3 -s3.port=8333 -s3.config=/tmp/s3.json
