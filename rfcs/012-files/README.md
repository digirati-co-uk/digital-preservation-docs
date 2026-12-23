# The commit-time test for RFC 012

Local only: Docker, Python 3 and Bash. Every credential here is a default for a throwaway container.
**Don't point these scripts at a shared Fedora.**

| File | What |
|---|---|
| [`work-summary.md`](work-summary.md) | Short summary of the RFC's work items, their status and the decisions needed |
| `up.sh` | Starts one Fedora, with its own database and S3 prefix |
| `drive.py` | Imports N tiny files as our importer does, times the commit's phases, reads the container back, then updates up to 50 files |
| `crash.py` | Kills Fedora during the final storage steps, checks that S3 has a complete `v1`, restarts Fedora, and asks for the group |
| `fetch-object-once.patch` | The one-method change to fcrepo-storage-ocfl 7.1.0 described in C3. A [draft pull request](https://github.com/digirati-co-uk/fcrepo-storage-ocfl/pull/1) has the same change on Fedora's `main`, with tests |
| [`d4-good-enough.md`](d4-good-enough.md) | Proposal for decision D4: what is good enough without a patched Fedora |
| `results.jsonl` | Our results, 22 December 2026. `round` 1 ran one variant at a time; `round` 2 ran them side by side; `round` 3 compared stock with `fetch-object-once.patch` (`once`), four at a time, timing only the commit; `round` 4 is `crash.py`, rerun on 23 December with the check of S3 |

In the results, `store` is the commit up to the first event, `events` is the rest, and `stacks` counts
what the commit's thread was doing in periodic thread dumps.

## Running it

```bash
docker network create fx
docker run -d --name fx-pg --network fx -e POSTGRES_PASSWORD=pg postgres:14
docker run -d --name fx-minio --network fx minio/minio:latest server /data
docker run --rm --network fx --entrypoint sh minio/mc:latest -c \
  'mc alias set m http://fx-minio:9000 minioadmin minioadmin && mc mb m/ocfl'

bash up.sh stock 8101 fcrepo/fcrepo:7.1.0-tomcat10 ""
python drive.py 8101 stock fx-stock 250,500,1000

bash up.sh cache 8102 fcrepo/fcrepo:7.1.0-tomcat10 "-Dfcrepo.resource-header-cache.max-size=100000 -Dfcrepo.cache.types.size.entries=100000 -Dfcrepo.cache.db.ocfl.id_map.size.entries=100000 -Dfcrepo.cache.db.containment.size.entries=100000"
python drive.py 8102 cache fx-cache 1000

bash up.sh crash 8105 fcrepo/fcrepo:7.1.0-tomcat10 ""
python crash.py 8105 crash fx-crash 1000
```

As released, 2,800 files takes about 15 minutes, so start small.

**The patched image (`patched`):** check out ocfl-java `v2.2.3`, cherry-pick `ab4a531` and `bc75a88` from
[PR 154](https://github.com/OCFL/ocfl-java/pull/154), build with Maven, and copy
`ocfl-java-core-2.2.3.jar` over the one in `/usr/local/tomcat/webapps/fcrepo/WEB-INF/lib/`. This is
for testing only. Section 6 of the RFC covers what a build for real use would need.

**The round 3 image (`once`):** check out fcrepo-storage-ocfl `7.1.0`, apply `fetch-object-once.patch`, build
with Maven, and copy `fcrepo-storage-ocfl-7.1.0.jar` over the one in the same folder. This is for testing
only too.
