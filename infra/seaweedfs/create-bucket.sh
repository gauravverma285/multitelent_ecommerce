#!/bin/sh
# One-shot: create the media bucket once SeaweedFS is reachable.
set -u
for i in $(seq 1 60); do
  if echo "s3.bucket.create -name commerce-media" | weed shell -master=s3:9333; then
    echo "bucket ready"
    exit 0
  fi
  sleep 2
done
echo "SeaweedFS did not become ready" >&2
exit 1
