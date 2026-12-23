# RFC 012: Why large Fedora commits are slow, and what to do about it

**Status: draft for discussion.** Written so that someone else can pick it up and work through it.
Section 5 is the work, section 6 is the question that needs the most discussion (running a patched
Fedora), and section 7 lists the decisions.

It follows [RFC 010: Fedora transaction improvements](https://github.com/digirati-co-uk/digital-preservation-docs/pull/67)
and the epic [#439](https://github.com/digirati-co-uk/digital-preservation/issues/439).

## 1. Summary

RFC 010 made the platform good at **surviving** a long commit. This RFC is about why the commit is
long.

- **For a group with thousands of files, most of the commit isn't moving bytes.** It is one software
  inefficiency, met several times over. To read one file from an OCFL object, Fedora's storage library
  (ocfl-java) first builds a map of every file in the object. Fedora does that for each resource in
  turn, so the time grows with roughly the square of the number of files when a group is
  created or mostly rewritten. (It's the number of files changed times the number in the group, so a small
  update to a large group is quick: changing 50 files in a 2,800-file group took about 4 seconds to
  commit locally.)
- **It is a reliability problem as well as a slow one.** Part of this work happens after S3 has the
  new version but before Fedora's database commits. If Fedora dies in that window, the Archival Group
  needs a manual repair.
- **A small patch removes most of it.** In a local test with 2,800 small files, the commit fell from
  403 seconds to 57, and to 27 with larger caches as well.
- **The patch isn't in any ocfl-java release.** Upstream has postponed it. Using it now would mean
  running our own build of Fedora, which has real downsides for a preservation system.
- **Some of the gain needs no patch:** cache settings, and a fix in our own importer.

The design RFC 010 settled on doesn't change: one Fedora transaction per import job, and one OCFL
version per transaction.

### How sure we are

| Claim | Basis |
|---|---|
| The cause, and where Fedora does it | Read in the source of Fedora 7.1.0, fcrepo-storage-ocfl 7.1.0 and ocfl-java 2.2.3, and seen in thread dumps during the local test |
| The time grows with roughly the square of the file count | Follows from the source. Measured locally up to 2,000 files; from there to 2,800 it grew more slowly than that |
| The patch and the caches help | Measured locally only: tiny files, and MinIO instead of S3 |
| Dying in the window leaves S3 ahead of Fedora | Reproduced locally, with every file of the new version checked in S3 |
| How much we'd save on real imports | **Not known.** It needs a run on dev (C4) |
| Disk throughput limits the other phases | **Inferred** from the rates, not confirmed (C6) |

## 2. Where the time goes

The timings recorded on [#514](https://github.com/digirati-co-uk/digital-preservation/issues/514) and
[#515](https://github.com/digirati-co-uk/digital-preservation/issues/515) for one import on dev, of 2,797
files and 38.7 GB. It ran on 1 December 2026, when dev was still on Fedora 6.5.1. Fedora 7.1.0 has
the same steps:

| Step | Took | Depends on |
|---|---|---|
| Read the staged files back and checksum them | 4m 36s | bytes |
| Upload to S3 | 4m 54s | bytes |
| "Final storage steps" | 3m 17s | **number of files, squared** |
| Emit 5,598 events | 16m 48s | **number of files, squared** |
| *Whole commit* | *29m 40s* | |
| Importer reads the group back, to learn its version | 12m 09s | **number of files, squared** |

So about 32 minutes of that import came after the bytes were safely in S3.

**Logs from June 2025 show the same split.** Two deposits of about 37 GB each were imported into
Fedora 6:

| | 20 resources | 5,597 resources |
|---|---|---|
| Commit, up to the first event | 163 s | 351 to 390 s |
| Emitting events | **0.016 s** | **905 to 1,046 s** |
| Whole commit | 2m 43s | 21 to 24 min |

The range covers three runs, one of them with JMS turned off, which didn't help. A separate run with
a much larger Fedora task and database still took 723 seconds to emit its events. The work is done by
one thread, so more cores can't help much.

## 3. The cause

`getObject()` in ocfl-java builds three maps, each with an entry for every file in the version, before
returning. `describeVersion()` builds one. A caller that wants one file, or only the version number,
still pays for all of them.

An Archival Group is one OCFL object, and each binary adds several files to it (content, description
and headers). A 2,797-file group has over 11,000. Fedora pays the cost for every resource, one at a
time, in three places:

1. **The "final storage steps":** `moveStagedHeadersToCache()` in fcrepo-storage-ocfl calls
   `getObject()` once for each resource that changed. Nobody had explained this phase before.
2. **Emitting events:** `EventAccumulatorImpl.emitEvents()` loads each changed resource to find its
   RDF types. #514 suspected this. With `fcrepo.jms.enabled=false`, nothing in Fedora subscribes to
   those events, so the work has no use for us.
3. **Reading a wide container back** with contained descriptions, which loads every child. This is
   behind #515, and a large part of [#244](https://github.com/digirati-co-uk/digital-preservation/issues/244).

**It isn't database work.** RFC 010 and the platform's staging note both described the end of the
commit that way. In the 2025 logs, moving the transaction's rows took about 1.3 seconds.

### Why it matters for reliability

Fedora commits in this order:

1. Move the transaction's rows, inside a database transaction that stays open.
2. Write the OCFL version. It becomes current when the root inventory reaches S3.
3. **The final storage steps.**
4. Commit the database transaction.
5. Emit events, release the locks, and answer the request.

If Fedora stops during step 3, OCFL has the new version and Fedora's index doesn't. We tested this by
killing a local Fedora 7.1.0 during that step, while it created a 1,000-file group. S3 held a complete `v1`: all
3,002 files in its inventory were there and matched their digests. After a restart, Fedora answered 404
for the group. (`crash.py` checks both, and the result is in `results.jsonl`.)

That is state 3 in the platform's
[wedged Archival Group runbook](https://github.com/digirati-co-uk/digital-preservation/blob/main/docs/internals/wedged-archival-group.md).
The platform's commit check is designed to detect it ([#459](https://github.com/digirati-co-uk/digital-preservation/issues/459)),
but a person still has to repair it. The window should be a moment. For large groups it lasts minutes,
and AWS can retire a Fargate task at any time.

The long tail also:
- holds the group's lock, and blocks Fedora's clean-up of other expired transactions
  ([#513](https://github.com/digirati-co-uk/digital-preservation/issues/513));
- makes it more likely that the importer or a connection fails before the answer arrives, so the
  outcome has to be worked out afterwards.

## 4. What we tested

Fedora 7.1.0 (`fcrepo/fcrepo:7.1.0-tomcat10`), PostgreSQL 14 and MinIO, in Docker on one machine. A
script made the same requests as our importer, with tiny text files. The scripts and raw results are in
[012-files](012-files/).

**Seconds to commit, then seconds to read the container back:**

| Files | As released | Larger caches | Patched | Patched, larger caches |
|---|---|---|---|---|
| 250 | 5 / 3 | | 3 / 2 | |
| 500 | 15 / 10 | | 15 / 7 | |
| 1,000 | 60 / 34 | 26 / 21 | 23 / 16 | |
| 2,000 | 271 / 153 | | 42 / 18 | |
| 2,800 | **403 / 327** | **220 / 157** | **57 / 26** | **27 / 10** |

- **"Patched"** is ocfl-java 2.2.3 with [PR 154](https://github.com/OCFL/ocfl-java/pull/154) applied.
- **"Larger caches"** raises four Fedora cache sizes (C1) from their defaults of 512 and 1,024 entries
  to 100,000.
- **The 2,800-file figure for "Patched, larger caches"** is from a second round, when variants ran side
  by side. The rest of the table is from the first, which ran them one at a time.
- **At 1,000 files, that second round** ran the variants at the same time, so it is slower overall:
  104 / 48 as released, 31 / 20 patched, and 16 / 12 patched with larger caches. The order is the same.

What the results show:
- **As released, doubling the files roughly quadruples the time,** up to 2,000 files. From 2,000 to
  2,800 the commit took about 1.5 times as long, where a square would give 2. Patched, it is close to
  linear.
- **Caches alone don't shorten the risky window.** At 2,800 files, the part of the commit before the
  events took 104 s as released and 102 s with larger caches. Patched, it took 18 s.

**The limits of this test:**
- Each figure is one run, apart from the second round at 1,000 files.
- Local MinIO answers faster than S3. On S3, the header reads that remain after patching will cost
  more, which makes the caches matter more.
- We didn't measure the caches' memory use, or which of the four matters.
- Tiny files say nothing about the phases that depend on bytes.

## 5. Proposals

| Id | Proposal | Where | Needs a patch? | Shortens the risky window? |
|---|---|---|---|---|
| C1 | Larger Fedora caches | ops, dev first | No | No |
| C2 | Stop reading the whole group back after a commit | platform (#515) | No | No |
| C3 | Take our evidence and two small fixes upstream | upstream | No | When released |
| C4 | Try a patched Fedora on dev | ops, dev only | **Yes** | **Yes** |
| C5 | Decide whether a patched Fedora goes further than dev | team and Leeds | **Yes** | **Yes** |
| C6 | Check whether disk throughput limits the commit | ops | No | No |
| C7 | Make the writing phase faster and able to retry | platform (#445 and new) | No | No |

**Suggested order:** C2 and C3 can start now. Then, with D4's targets agreed, take a baseline on dev and add one change at a time
(C1, then C4), so that each effect can be seen. C5 depends on C4's results and on what upstream says.
C6 can happen at any time. C7 comes last, because the transfer isn't the largest cost.

### C1. Larger Fedora caches

| Property | Default |
|---|---|
| `fcrepo.resource-header-cache.max-size` | 512 |
| `fcrepo.cache.types.size.entries` | 1,024 |
| `fcrepo.cache.db.containment.size.entries` | 1,024 |
| `fcrepo.cache.db.ocfl.id_map.size.entries` | 1,024 |

All four are smaller than one large group, so a big commit pushes out entries it is about to need.

- **Check that each name reaches Fedora unchanged.** One contains hyphens and one contains an
  underscore. Our bootstrap turned every underscore in an environment variable's name into a dot, so
  `id_map` couldn't be set that way.
  [preservation-ops PR 103](https://github.com/uol-dlip/preservation-ops/pull/103) fixes that.
- **Measure heap use** before and after, and choose sizes from that. 100,000 was only a test value.
- **Done when** a large import on dev has been timed with and without the change, and heap use is
  recorded.

### C2. Stop reading the whole group back

This is [#515](https://github.com/digirati-co-uk/digital-preservation/issues/515), done in [PR 592](https://github.com/digirati-co-uk/digital-preservation/pull/592). After a commit, `ImportJobRunner` builds the whole Archival Group only to read its
version. `GetArchivalGroupVersion` already gets that from the OCFL inventory. Keep the existing check
that the version changed.

Updates have a similar cost **before** they start, because the importer loads the whole existing group
to validate it. Check what that step needs, and whether the inventory can answer it.

**Done when** a large import saves its result within seconds of the commit returning.

### C3. Work with upstream

**All three were raised by 23 December 2026:** the first in a
[comment on ocfl-java PR 154](https://github.com/OCFL/ocfl-java/pull/154#issuecomment-7949256491), the
other two in [fcrepo issue 2408](https://github.com/fcrepo/fcrepo/issues/2408). What's left is to
follow the replies.

- **ocfl-java:** add our measurements to [issue 153](https://github.com/OCFL/ocfl-java/issues/153) and
  PR 154. The discussion there is mostly about reads. That the same cost falls inside a commit, before
  the database commits, is a stronger argument.
- **fcrepo-storage-ocfl:** propose that `moveStagedHeadersToCache()` fetches the object once, not once
  per resource. We tried it on 7.1.0 ([the patch](012-files/fetch-object-once.patch), one method). At
  2,000 files, the commit up to the first event fell from 135 s to 33 s, and the risky step no longer
  showed in thread dumps. That project's 322 tests pass. It doesn't speed up events or reading back.
  The same change on Fedora's current `main`, with two new tests, is a
  [draft pull request in Digirati's fork](https://github.com/digirati-co-uk/fcrepo-storage-ocfl/pull/1). It's there
  to be seen, and to be offered to Fedora if the maintainers want it. It hasn't been submitted to them,
  and it isn't a patched Fedora for us to run: that is still decision D1.
- **fcrepo:** propose a way not to build events when nothing is listening. Fedora already has
  `Transaction.suppressEvents()`, but only its reindexer calls it.

**A Fedora plan to watch:** in April 2026 Fedora's maintainers agreed, on
[FCREPO-3971](https://fedora-repository.atlassian.net/browse/FCREPO-3971?focusedCommentId=28716), to
finish the OCFL work first, then do the database work in one transaction, and to repair the database by
reindexing if that fails. It isn't in 7.1.0. The final storage steps would still run before the database
is updated, so they'd still be worth shortening. The plan covers a failed database transaction. Whether
it would also cover Fedora stopping, as in section 3, isn't stated.

**Reindexing has a limit on large groups.** The same comment says Fedora can't reindex an OCFL object that
is already in its database, but `fcr:reindex` did so when we [tested on dev](https://github.com/digirati-co-uk/digital-preservation/issues/447#issuecomment-7312907580),
on 6.5.1 with a 13-binary group. A 2,797-binary group failed, because the reindex outlasted Fedora's
3-minute session timeout. In 7.1.0's source, a running Fedora doesn't skip objects it has already
indexed; we haven't tested that version.

**Done when** we know whether, and roughly when, a release might include them.

### C4. Try a patched Fedora on dev

Build an image from the official one, replacing only the `ocfl-java-core` jar, and run the large-deposit
import. Section 6 covers how it should be built and checked.

**Compare it with a new baseline on dev,** not with section 2, which was Fedora 6.5.1. Take the baseline on
7.1.0, after [PR 592](https://github.com/digirati-co-uk/digital-preservation/pull/592) is deployed. The [D4 page](012-files/d4-good-enough.md#the-baseline-23-december-2026) has that baseline, taken on
23 December 2026.

**The one-method fix** ([C3](https://github.com/digirati-co-uk/fcrepo-storage-ocfl/pull/1)) is a possible second run, not part of the plan. It's worth making if D4 comes out
as "speed passes, risk not accepted", because it shortens only the risky window.

**Done when** we have phase timings to compare with that baseline, and the stored objects have passed the
checks in section 6.

Fedora logs most of the phase boundaries only at `DEBUG`, for `org.fcrepo.kernel`. Turn that on for the
baseline and every measured run.

### C5. Decide how far the patch goes

See section 6 and decision D1.

### C6. Check disk throughput

The upload ran at about 132 MB/s, which matches the default throughput of a gp3 volume (125 MiB/s, or
131 MB/s). The checksum phase ran at about 140 MB/s, which is slightly over it. Both phases read the staged
files from the volume. So the volume may be the limit, but it isn't the whole explanation: it may not be
at the default, or some reads may come from memory.

- **Confirm it first** with the volume's CloudWatch throughput metrics during a large commit.
- **Raising the volume's throughput may not be enough.**
  [Fargate limits EBS throughput by task size](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/ebs-fargate-performance-limits.html),
  so check each environment's task as well.
- **Concurrent imports share the same volume,** so this limit matters more with them.

Keep each environment's sizes and results in preservation-ops, not here. Unlike unsafe writes (RFC 010
T5, not adopted), this keeps the commit-time checksum.

### C7. Make the writing phase faster and able to retry

- **Fewer requests per binary:** [#445](https://github.com/digirati-co-uk/digital-preservation/issues/445).
- **Read large files from S3 in parallel ranges,** retrying a range that fails. Today the importer
  reads each file as one stream. If that stream breaks part-way, the `PUT` fails, Fedora marks the
  transaction as failed, and the whole import has to start again.

## 6. Relying on a patch

The patch is what makes the large difference. It also means that, for a time, the software writing our
preserved objects would be a build that nobody else runs. This section sets out both sides.

### What the patch is

PR 154 changes how ocfl-java describes an object's files in memory: entries are created when they are
looked up, not all at once. It changes three classes and adds one, about 150 lines. ocfl-java is under
the MIT licence, so we may modify and run it.

**Where it stands upstream:** a maintainer was happy with it on 16 November 2026. A second raised
design concerns, and has since proposed a different approach that changes ocfl-java's API. The
maintainers are aiming that at a 3.0 release, and on 7 December the patch's author offered to close PR
154 in its favour. So upstream accepts the problem, but the fix may be some way off: 3.0 has no date,
and Fedora would have to change to use it. A fix in 2.x is still worth asking for (C3). A Fedora
committer reports that Fedora's own test suite passed with PR 154.

**What we have checked:** the two code commits apply cleanly to 2.2.3, the version Fedora 7.1.0 uses.
ocfl-java's own test suite then ran 725 tests with no failures. It skipped 19, and we haven't looked
into why. We haven't run Fedora's suite against this build.

### The downsides

| Downside | Why it matters |
|---|---|
| **We would own a fork of a storage library** | Each Fedora or ocfl-java update, including a security fix, means rebuilding and retesting. If nobody is named to do that, it won't happen |
| **It is code that upstream hasn't accepted** | A reviewer has open concerns about the design. The released fix may behave differently, so we would test this work twice |
| **Upstream support gets harder** | A problem we report may be put down to our build. We'd need to reproduce it on the official image first |
| **It touches the component we trust most** | Fedora writes the OCFL objects that everything else can be rebuilt from. The patch changes how objects are read, not how they are written, but that has to be shown, not assumed |
| **Some behaviour changes** | The author lists them: the returned maps become read-only, and an inconsistent inventory is reported when a file is looked up, not when the object is opened. The second could make a damaged object show up later than it does now |
| **Provenance is less clear** | An image that says Fedora 7.1.0 and isn't quite 7.1.0 can mislead whoever investigates a problem in a few years |
| **Temporary things become permanent** | A patch that works removes the pressure to replace it |
| **It would pass to Leeds** | Whoever runs the platform later inherits the build, and needs to know that it exists and why |

### The downsides of not patching

- The window in which a Fedora failure leaves a group needing manual repair stays minutes long for
  large groups.
- Large imports stay slow, and get disproportionately slower as groups grow.
- We depend on a release with no date.

### Options

| Option | For | Against |
|---|---|---|
| **A. No patch.** Do C1, C2, C6 and C7, and wait for upstream | Official software only | The final storage steps, and most of the event cost, stay |
| **B. PR 154 in our own image** | Fixes all three places at once. Tested locally. Replaces one jar | All the downsides above |
| **C. A smaller patch of our own in Fedora:** fetch the object once in the final steps, and skip unused events | Smaller and easier to reason about. With C2, it covers the import's three costs | Changes two Fedora components. The first half is built and tested locally (C3, and a [draft pull request in Digirati's fork](https://github.com/digirati-co-uk/fcrepo-storage-ocfl/pull/1)). **The events half isn't.** Nobody else has reviewed either. Browsing wide containers stays slow |
| **D. Limit how many files an import or a group may hold** | No Fedora change | Lets a software limit decide how collections are modelled. Splitting one group's import would shorten each commit's window, but leaves extra OCFL versions and a part-imported group if a later commit fails (section 8) |

**Proposed:** A now, with B on dev only (C4) to learn what it is worth on real data. Take B to test and
production only if D1 is agreed, and only if upstream has no release coming that would arrive in
reasonable time.

### If we do run a patched build

1. **Source:** start from the exact ocfl-java version that our Fedora release uses, and add only
   the PR's commits. Keep the build in a repository, run by CI, not on someone's machine.
2. **Labelling:** give the jar and the image a version that can't be mistaken for the official one, and
   record the upstream commits in the image's labels.
3. **Tests:** ocfl-java's own suite, then Fedora's, then our end-to-end suite.
4. **Stored objects:** import the same deposit with the official and the patched image. The two
   objects should have the same files and digests, apart from expected differences such as timestamps.
   Validate the patched one with an independent OCFL validator.
5. **Damaged objects:** open a deliberately inconsistent object with both images, and compare how each
   reports it.
6. **Going back:** rehearse replacing the patched image with the official one, over objects the patched
   one wrote. We expect no data migration, since the patch doesn't change what is stored.
7. **An owner and an end:** name who maintains it. Drop it at the first Fedora release with an
   equivalent fix, and review it at every Fedora upgrade until then.

## 7. Decisions needed

- **D1. Would we run a patched Fedora beyond dev?** Leeds should be part of this decision, since it is
  their preservation system. *Proposed: not yet. Decide on C4's results and upstream's answer to C3.*
- **D2. If so, option B or C?** *Proposed: B, because others have reviewed and tested it.*
- **D3. Who would own the patched build,** and who checks for the release that replaces it?
- **D4. What is good enough without a patch?** If C1, C2 and C6 bring large imports to an acceptable
  time, the remaining argument for patching is the risky window. *Targets agreed on 23 December 2026, before
  measuring.* The [D4 page](012-files/d4-good-enough.md) gives them: for the 2,800-file test import, the
  commit returns within 10 minutes of the last file reaching S3, and the risky window is judged
  separately. In the baseline on dev, with the default caches, that took about 14 and a half
  minutes, so C1 has to make up the difference. **It also depends on the largest group Leeds expects,
  which we don't know yet.**

## 8. What this doesn't change

- **One transaction per import stays.** Splitting an import would help the commit, by less than it
  might seem. The cost is the files changed times the files in the group, so ten equal commits would do
  a little over half the work of one, and each commit's risky window would be at most a tenth as long.
  (That's arithmetic, not a measurement.) But every commit adds an OCFL version, and if one fails
  partway through, the group is left part-imported. That isn't worth it while the cost itself can be fixed.
- **Fedora fetching the files itself stays shelved** (RFC 010 T12). It changes how bytes reach Fedora's
  staging disk, and does nothing for the commit.
- **RFC 010A's idea of reading from a mounted file system deserves a fresh look later.**
  [Amazon S3 Files](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/s3files-volumes.html)
  can now mount a bucket on Fargate, so a mount no longer needs EC2. It would avoid signed URLs, but it
  [has requirements](https://docs.aws.amazon.com/AmazonS3/latest/userguide/s3-files-prereq-policies.html)
  such as bucket versioning, and doesn't shorten the commit either.

## 9. Not verified

- The effect of any of this on dev, with real files and S3.
- The caches' memory use.
- That disk throughput is the limit in C6.
- The events half of option C, which hasn't been built.
- How the patched build behaves with a damaged object.
- How often imports are this large in practice. That affects how much all this is worth.

## 10. Corrections that follow from this

- **RFC 010** described the end of the commit as database work. It is corrected on its own pull request.
- **The platform's `docs/internals/fedora-staging-capacity.md`** said the same. It is corrected
  in [digital-preservation PR 593](https://github.com/digirati-co-uk/digital-preservation/pull/593). Its
  conclusions about staging space aren't affected.
