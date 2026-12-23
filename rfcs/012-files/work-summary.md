# RFC 012: summary of the work

*Summary written 22 Dec 2026, updated 23 Dec 2026, from:*
- *[RFC 012: Why large Fedora commits are slow, and what to do about it](../012-fedora-commit-time.md), in [docs PR #113](https://github.com/digirati-co-uk/digital-preservation-docs/pull/113)*
- *Tom's [comment on ocfl-java PR 154](https://github.com/OCFL/ocfl-java/pull/154#issuecomment-7949256491)*
- *Tom's [fcrepo issue 2408](https://github.com/fcrepo/fcrepo/issues/2408), covering C3 (b) and (c), posted 23 Dec*

Tom's RFC 012 finds that large Fedora commits are slow mainly because of an inefficiency in ocfl-java, the library Fedora uses to store files. It sets out seven pieces of work (C1–C7) and four decisions (D1–D4). All of C3 has now been raised upstream: part in Tom's ocfl-java comment, and the rest in [fcrepo issue 2408](https://github.com/fcrepo/fcrepo/issues/2408).

## The finding

For a group with thousands of files, most of the commit isn't spent moving bytes. To read any one file, ocfl-java builds a map of every file in the group, and Fedora does that once for each resource. So the cost is the number of files changed times the number of files in the group: it grows with the square of the number of files when a group is created or mostly rewritten, but a small update to a large group is quick.

The cost hits three places:

1. **The "final storage steps":** this happens after S3 has the new version but before Fedora's database commits. If Fedora dies here, the group needs a manual repair (state 3 in the "wedged Archival Group" runbook). For a large group this window lasts minutes. Tom reproduced it by killing a local Fedora 7.1.0 in this step, while it created a 1,000-file group: OCFL had a complete `v1`, but after a restart Fedora returned 404.
2. **Building events that nothing listens to.**
3. **The importer reading the whole group back** after a commit.

On the 2,797-file import on dev, about 32 minutes came after the bytes were already in S3. In local tests, the ocfl-java patch (PR 154) cut a 2,800-file commit from 403 s to 57 s, or 27 s with larger caches too. Upstream has postponed that patch.

**On dev, with [PR #592](https://github.com/digirati-co-uk/digital-preservation/pull/592) deployed** (baseline, 23 Dec, Fedora 7.1.0), the commit returned about 14 and a half minutes after the last file reached S3, against a target of 10. Nearly 12 of those were events. The result was then saved in half a second, and a 50-file update committed in 5 seconds. See the [D4 page](d4-good-enough.md#the-baseline-23-december-2026).

## The work

| | Work | Where | Size | Status |
|---|---|---|---|---|
| **C2** | **#515:** after a commit, get the version from the OCFL inventory, not by building the whole group. Also check whether updates need to load the whole existing group before they start | digital-preservation | Small to medium | **Merged and on dev** on 23 Dec: [PR #592](https://github.com/digirati-co-uk/digital-preservation/pull/592), with e2e checks in [e2e PR #153](https://github.com/digirati-co-uk/digital-preservation-e2e-tests/pull/153). Large-import and update tests [passed](https://github.com/digirati-co-uk/digital-preservation/issues/515#issuecomment-7998237259). The error paths [passed too](https://github.com/digirati-co-uk/digital-preservation/issues/515#issuecomment-8001596765) |
| **C3** | Take the evidence and two small fixes upstream: (a) ocfl-java #153 and PR 154; (b) fcrepo-storage-ocfl: fetch the object **once** in `moveStagedHeadersToCache()`; (c) fcrepo: don't build events when nothing is listening | Upstream | Small | **(a) done** by Tom on 22 Dec. **(b) and (c) raised** on 23 Dec in [fcrepo issue 2408](https://github.com/fcrepo/fcrepo/issues/2408), which offers a pull request for (b), with a test. The change for (b) is a [draft pull request in Digirati's fork](https://github.com/digirati-co-uk/fcrepo-storage-ocfl/pull/1); (c) is a proposal only. What's left is to follow the replies |
| **C1** | Raise Fedora's four cache sizes from their defaults of 512 and 1,024. Check that each setting name reaches Fedora unchanged: the bootstrap turns `_` into `.`, so `id_map` can't be set until the image from [preservation-ops PR #103](https://github.com/uol-dlip/preservation-ops/pull/103) is in use. Measure memory use before and after | preservation-ops, dev first | Small, plus a bootstrap fix | **Next.** The bootstrap fix, PR #103, is merged (`__` sets a literal `_`). The [baseline](d4-good-enough.md#the-baseline-23-december-2026) to compare with was taken on 23 Dec |
| **C4** | Build a Fedora image with **only** the patched `ocfl-java-core` jar, and time a large import on dev. Turn on `DEBUG` logging for `org.fcrepo.kernel` to get phase timings. Check the stored objects as in section 6 | ops, dev only | Medium | After C1 |
| **C6** | Check whether disk throughput limits the commit. Uploading ran at about 132 MB/s, which matches the volume's default (125 MiB/s, or 131 MB/s), but checksumming ran at about 140 MB/s, slightly over it. Look at the CloudWatch volume metrics and Fargate's limits by task size | ops | Small | Any time |
| **C7** | #445 (fewer requests per binary), plus reading large files from S3 in parallel ranges, retrying a range that fails | digital-preservation | Medium to large | Last |
| **C5** | Decide whether the patched Fedora goes beyond dev | Team and Leeds | Decision | After C4 and upstream's answer |

**Suggested order:** C2, C3, agreeing D4's targets and the baseline on dev are done, apart from C2's error-path tests and following C3's replies. Next, add C1, then C4, timing each one. C6 can be done at any time, and C7 comes last.

### C3 (b) and (c): can we do them ourselves?

Not in our own code. Both fixes are Java inside Fedora: (b) is in fcrepo-storage-ocfl and (c) is in fcrepo. Nothing in digital-preservation reaches them, and the RFC rules out the settings route:

- **(b) the final storage steps:** no Fedora setting changes this. Bigger caches made almost no difference to this window (104 s as released, 102 s with larger caches). Splitting an import into several commits would help: by arithmetic, not measurement, ten equal commits would do a little over half the work of one, and each commit's risky window would be at most a tenth as long. It still isn't recommended, because every commit adds an OCFL version, and a failure partway leaves the group part-imported.
- **(c) the events:** turning JMS off didn't help; one of the three timed runs already had it off. Fedora has `Transaction.suppressEvents()`, but the RFC says only Fedora's reindexer calls it. We haven't found anything that lets the API turn it on from a request. The issue asks for a configuration property that does the same for every transaction, kept separate from `fcrepo.jms.enabled` because someone may have their own listener on the event bus.

**What the (b) patch does so far.** It changes one method, and fcrepo-storage-ocfl's 322 tests pass with it. Time from the start of the commit until events start, on 7.1.0:

| Files | 7.1.0 | With the (b) patch |
|---|---|---|
| 1,000 | 41 s | 16 s |
| 2,000 | 135 s | 33 s |

These are single local runs with tiny files, all four running at once, so treat them as a guide. The patch doesn't speed up events, which took 68 s and 342 s on stock 7.1.0 in the same runs, so (c) is still needed for that.

What our repos can do:

1. **Patch Fedora in our own image (RFC option C).** Build patched jars for fcrepo-storage-ocfl and fcrepo, and swap them into the Fedora image that preservation-ops builds, the same way C4 swaps in the ocfl-java jar. The (b) half is built and tested locally as [a patch on 7.1.0](fetch-object-once.patch), but not on dev or against real S3. The same change on Fedora's current `main`, with two new tests, is a [draft pull request in Digirati's fork](https://github.com/digirati-co-uk/fcrepo-storage-ocfl/pull/1). It hasn't been submitted to Fedora, and it isn't a patched Fedora for us to run. The (c) half hasn't been built. It is still a patched Fedora, so the same questions apply as for PR 154: whether it runs beyond dev (D1), and who owns the build (D3). The RFC prefers PR 154 (option B) because other people have reviewed and tested it.
2. **Stop the importer reading the group back.** [PR #592](https://github.com/digirati-co-uk/digital-preservation/pull/592) for #515 does this, so that cost is already being handled on our side.
3. **Make a crash in the window less damaging, rather than shorter.** The #459 commit check, and the Fedora/OCFL version check added in PR #592, catch a group left with OCFL ahead of Fedora. They don't shrink the window.
4. **Cap how many files a group can hold (option D).** This needs no Fedora change, but it lets a software limit decide how collections are modelled, so the RFC sets it aside.

So for (b) and (c), the realistic in-house route is option C on dev. C4 tests PR 154 first, because it covers all three costs. The (b) patch is a possible second run, worth making if the speed is good enough without a patch but the risky window isn't accepted (see the [D4 proposal](d4-good-enough.md)). In the local thread dumps, the risky step no longer showed up with it. Both are already raised upstream ([fcrepo issue 2408](https://github.com/fcrepo/fcrepo/issues/2408)), and Fedora's answer feeds into C5.

**A Fedora plan to watch, for C5:** Fedora's maintainers have agreed, on [FCREPO-3971](https://fedora-repository.atlassian.net/browse/FCREPO-3971?focusedCommentId=28716), to finish the OCFL work first, and to repair the database by reindexing if the database work then fails. It isn't in 7.1.0. The final storage steps would still run before the database is updated, so they'd still be worth shortening, and it isn't stated whether the repair would cover Fedora stopping partway. Reindexing also has a limit on large groups: when [tested on dev](https://github.com/digirati-co-uk/digital-preservation/issues/447#issuecomment-7312907580) on 6.5.1, `fcr:reindex` worked on a 13-binary group that was already indexed, but a 2,797-binary group failed because it outlasted Fedora's 3-minute session timeout. The RFC covers this under C3.

**If the patched Fedora goes beyond dev**, section 6 lists what's needed first:

- a CI build from the exact ocfl-java version Fedora uses, with only the PR's commits added;
- a version label that can't be mistaken for the official one;
- ocfl-java's tests, Fedora's tests and our e2e suite all passing;
- the same deposit imported by both images giving the same files and digests;
- an independent OCFL validator run, and a test with a damaged object;
- a rehearsed rollback to the official image;
- a named owner, and an end date: drop it at the first Fedora release with an equivalent fix.

## Decisions needed

- **D1:** Should a patched Fedora run beyond dev? Leeds should be involved. *Proposed: not yet.*
- **D2:** If so, use PR 154, or our own smaller patch? *Proposed: PR 154.*
- **D3:** Who owns the patched build?
- **D4:** What counts as good enough without the patch? *Targets agreed on 23 Dec, and speed misses its target with the default caches: see the [D4 page](d4-good-enough.md). Still open: the largest group Leeds expects, and accepting the risky window.*

## Docs to correct

- RFC 010: being done on its own PR.
- `docs/internals/fedora-staging-capacity.md` in digital-preservation describes the end of the commit as database work, which the RFC shows it isn't. It is corrected in [PR #593](https://github.com/digirati-co-uk/digital-preservation/pull/593).

## Suggested split

C2 (#515) and the dev measurements (baseline, then C1, then C4) fit best with the #439 and #442 work Brian has done. C3 is with Tom, who has raised all three parts. Still to do: follow the replies, and submit the pull request for (b) to Fedora if the maintainers want it.
