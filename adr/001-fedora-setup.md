# Fedora Setup

> [!TIP]
> This is a brief ADR but can be extended as we make further decisions on how to setup/manage Fedora

## Background

[RFC 001](../rfcs/001-what-is-stored-in-fedora.md) outlines _what_ we store in Fedora. This document outlines how we plan to manage and configure Fedora.

The general principal is to keep the setup as _standard_ as possible, in keeping with "Fedora as a means to OCFL".  We will try to avoid customisations or bespoke elements to Fedora.

## Dockerfile

We will run Fedora as a Docker container, using the [official Fedora Docker image](https://github.com/fcrepo-exts/fcrepo-docker/), which runs Fedora via Tomcat. Fedora mentions both Jetty and Tomcat in docs but sticking with the official image removes this decision and should keep us consistent with other users. Any changes to hosting environment would require changes but trade-off of it being the official approach outweighs any risk.

## Configuration

We will use the following configuration:

* OCFL Storage Root will be on [S3](https://wiki.lyrasis.org/display/FEDORA6x/Amazon+S3)
* PostgreSQL database will be used for OCFL cache
* Digest algorithm for OCFL will be SHA-256, rather than the default SHA-512. 
  * S3 supports some [checksum algorithms](https://docs.aws.amazon.com/AmazonS3/latest/userguide/checking-object-integrity.html) out of the box, SHA-512 is not supported but SHA-256 is. It's useful for us to allow some upload scenarios (from the UI especially) to use S3 built-in.
  * S3's SHA-256 is a digest of the file only for an object uploaded in one part (checksum type `FULL_OBJECT`), which is what the UI uploader does. An object uploaded in parts gets a `COMPOSITE` checksum, a checksum of the parts' checksums, and the platform ignores it ([RFC 009](../rfcs/009-large-files.md), [#524](https://github.com/digirati-co-uk/digital-preservation/pull/524)). One part can be at most 5 GB, so a larger file's digest comes from a METS file, a BagIt manifest or the pipeline.
* OCFL extension [Hashed N-tuple Storage Layout](https://ocfl.github.io/extensions/0004-hashed-n-tuple-storage-layout.html) will be used with default values.

## Customisation

Fedora [properties](https://wiki.lyrasis.org/display/FEDORA6x/Properties) can be customised by specifying `-D` command-line arguments or via a Java properties file on the host environment. There are other extensibility points, such as [logging](https://wiki.lyrasis.org/display/FEDORA6x/Logging) or [Tomcat-users](https://wiki.lyrasis.org/display/FEDORA6x/Servlet+Container+Authentication+Configuration#ServletContainerAuthenticationConfiguration-Tomcat), that operate by having an existing file on disk and directing Fedora to it.

As we're running in a containerised environment, rather than customising the host or making changes to the official Dockerfile we have chosen to use a custom sidecar container to bootstrap the host environment on startup (see [image readme.md](https://github.com/uol-dlip/preservation-ops/blob/main/images/fedora/bootstrap/readme.md)). As documented in linked readme this will allow us to securely pull in secrets etc.

## Hosting

Fedora will be hosted in AWS ECS. The compute and scaling configurations will need to be identified as we approach production environment as it will be driven by usage, file size etc.

We will start small and scale as required. We will need to load-test prior to production to get an accurate idea of required resources.

### Future / Production Improvements

The following are some areas we may want to investigate as we approach production environment:

* Hook into the [JMS messaging system](https://wiki.lyrasis.org/display/FEDORA6x/Messaging) to get audit events. We could use Amazon MQ, which is a managed Apache ActiveMQ service, as it supports STOMP and openwire protocols. However, this isn't as simple to setup as SQS as it involves provisioning compute resources to run brokers.
* Consume [Prometheus metrics](https://wiki.lyrasis.org/display/FEDORA6x/Metrics) from Fedora, again AWS have a managed service for this should we need it. Could be handy for figuring out scaling and performance.
* Scaling. Vertical scaling seems to be the common approach for Fedora. If horizontal scaling we could investigate sticky sessions or single write/multi read nodes. See [Fedora Slack](https://fedora-project.slack.com/archives/C8B5TSR4J/p1725379974486389) discussion related to this. 
  * Some users are running Fedora in very heavy-duty configs (e.g. a cluster of [8 x 32vCPU/64GB RAM machines](https://fedora-project.slack.com/archives/C8B5TSR4J/p1714134170838719)) and we're currently not sure why this is required. We will need to find out with load testing.

## Decisions from RFC 010

Decisions taken while carrying out [RFC 010](https://github.com/digirati-co-uk/digital-preservation-docs/blob/rfc/010-fedora-transaction-improvements/rfcs/010-fedora-transaction-improvements.md) (the [Fedora epic, #439](https://github.com/digirati-co-uk/digital-preservation/issues/439)), one per section, each linked to the issue where it was decided ([#463](https://github.com/digirati-co-uk/digital-preservation/issues/463)).

### One Fedora task at a time, and what to do about AWS task retirements (T3)

**Decided:** in [#441](https://github.com/digirati-co-uk/digital-preservation/issues/441) and [#464](https://github.com/digirati-co-uk/digital-preservation/issues/464). **Terraform:** [preservation-ops#85](https://github.com/uol-dlip/preservation-ops/pull/85) and [#89](https://github.com/uol-dlip/preservation-ops/pull/89).

Fedora's ECS service never runs two tasks. It is set to `deployment_minimum_healthy_percent = 0` and `deployment_maximum_percent = 100`, so ECS stops the old task before it starts the new one, on every deploy and every AWS retirement. Fedora keeps transactions in one task's memory, and two tasks would both write to the same OCFL bucket and database. Before this, ECS's defaults (100% and 200%) ran two Fedoras on every replacement: production did on 9, 17 and 29 October 2026, with no deploy.

The cost, accepted: every replacement is a short outage, measured on dev at about 2 minutes 45 seconds (most of it the new task's EBS volume attaching), and it kills any import in flight. So:

* **Deploy Fedora with the importer idle.**
* **Act on retirement notices.** AWS replaces Fargate tasks for patching about once a week, at a time it chooses. An EventBridge rule on `AWS_ECS_TASK_PATCHING_RETIREMENT`, for Fedora and the importer, sends the notice to the ops Slack channel. The response is to restart the named service in a quiet window, with no import running, before AWS does.
* **Alarms,** also to Slack: two healthy Fedora targets, Fedora unhealthy, Fedora not running, and Fedora's staging volume more than 80% full.

The health check is unchanged. It expects `401` from `fcr:systeminfo`, which Tomcat answers before any Fedora code runs, so a slow commit can't fail it.

### Fedora 6.5.1, not 6.5.2, and a wider S3 connection wait (T4)

**Decided:** in [#442](https://github.com/digirati-co-uk/digital-preservation/issues/442). **Terraform:** [preservation-ops#89](https://github.com/uol-dlip/preservation-ops/pull/89).

* **Stay on Fedora 6.5.1, pinned by digest, and skip 6.5.2.** At commit, Fedora uploads files under 8 MB through a pool of 100 S3 connections, and an upload that waits too long for one fails the whole commit. On 6.5.1 that wait is `fcrepo.ocfl.s3.timeout.connection.seconds`. On 6.5.2 it is a fixed 10 seconds with no setting, which is worse for deposits of thousands of small files. The Fedora module no longer has a floating default image, so nothing moves to 6.5.2 by accident. The Fedora 7 upgrade revisits this ([#452](https://github.com/digirati-co-uk/digital-preservation/issues/452)).
* **`fcrepo.ocfl.s3.timeout.connection.seconds = 300`,** instead of the default 60, set on the bootstrap container as `FC_fcrepo_ocfl_s3_timeout_connection_seconds`. It is a safeguard: no acquisition timeouts had been seen.

### Fedora logs at INFO, keeping the commit timing (T10)

**Decided:** in [#448](https://github.com/digirati-co-uk/digital-preservation/issues/448). **Terraform:** [preservation-ops#89](https://github.com/uol-dlip/preservation-ops/pull/89).

Fedora runs with `-Dfcrepo.log=INFO`, where every environment ran DEBUG, which was about 60% of production's Fedora log. The kernel stays at DEBUG (`-Dfcrepo.log.kernel=DEBUG`), because Fedora logs `Committing transaction` and `Committed transaction` only at DEBUG, and measuring commits relies on them. Both are module variables, built into the module's own `CATALINA_OPTS`.

### Nothing watches a commit while it runs (T13)

**Decided:** 3 December 2026, in [#451](https://github.com/digirati-co-uk/digital-preservation/issues/451): proposed by Brian and agreed in Tom's review of the code, [digital-preservation#521](https://github.com/digirati-co-uk/digital-preservation/pull/521).

The importer keeps a Fedora transaction alive with a `POST` every minute while it adds files, because Fedora expires a transaction it hasn't heard from for 3 minutes. That keep-alive stays.

Once the commit `PUT` is sent, nothing else is sent for that transaction until the `PUT` returns. The importer used to poll the transaction every 30 minutes during the commit, and cancel the `PUT` if Fedora said the transaction was gone. That poll was removed because:

* **It could only act after the commit had finished.** Fedora answers 404 or 410 for a transaction only once its commit is over, and by then the `PUT` has its own answer.
* **Its own request was not a quick check.** Past the 3-minute expiry, a `GET` on a committing transaction blocks until the commit ends: a second long request on the same network path as the commit.
* **What it guarded against is handled anyway.** A commit that runs past the load balancer's 4,000-second idle cap gets a 504, and a dead connection is found by TCP keepalive (120 s / 30 s / 5 probes). In both cases the importer waits for the transaction to finish, then checks the Archival Group's version in S3 and in Fedora before reporting success or failure ([#383](https://github.com/digirati-co-uk/digital-preservation/issues/383), [#459](https://github.com/digirati-co-uk/digital-preservation/issues/459)).

The alternative, keeping the poll, was rejected: the fresh 4,000-second window of its own request bought nothing that the 504 handling doesn't already cover.

### The Storage API and importer reach Fedora through an internal load balancer, over HTTP (D3, T1)

**Decided:** 8 December 2026, by Brian, in [#440](https://github.com/digirati-co-uk/digital-preservation/issues/440). **Terraform:** [preservation-ops#94](https://github.com/uol-dlip/preservation-ops/pull/94). Applied to dev on 8 December 2026.

The Storage API and the importer reach Fedora at `http://fedora-<env>.internal.dlip.digirati.io/fcrepo/rest/` (their `Fedora__Root`). That name is in a private Route 53 zone, `internal.dlip.digirati.io`, visible only inside the environment's VPC. It points at an internal load balancer, `mx-internal`, on the private subnets.

Before this, they reached Fedora through `mx-private`, which despite its name is internet-facing. Their requests left the VPC through the NAT gateway and came back in. The NAT gateway's fixed 350-second idle timeout on that path, together with the load balancer's 4,000-second idle cap, caused the 2025 incidents ([#350](https://github.com/digirati-co-uk/digital-preservation/issues/350)). On dev on 9 November 2026, all 4,555 Fedora requests over 40 minutes came through the NAT gateway.

* **An internal load balancer.** It takes the NAT gateway off the path and keeps health-based routing: a replacement Fedora task registers in the target group and an unhealthy one drops out. It is the DLCS pattern, built with the shared `wildcard-alb` module at v3.52. Only that module was moved to v3.52; moving every module is a separate change.
* **Plain HTTP.** The hop from the load balancer to Fedora was already HTTP. HTTPS on the first hop alone would need a new `*.internal.dlip.digirati.io` certificate, because the existing wildcard doesn't cover the internal name.
* **Only the Storage API and the importer can use it.** The load balancer accepts port 80 only from their security group (`fedora_internal_client`), and Fedora's own security group for this path (`fedora_from_internal_lb`) accepts traffic only from the load balancer.
* **A second hostname, not a new identity.** Fedora identifies resources as `info:fedora/<path>` and builds response URLs from the host it is called on. The Storage API strips `Fedora__Root` straight away. The one stored Fedora URL is the Storage API's `import_jobs.commit_transaction`, the transaction of a commit in progress. The scan of every text and JSON column, from #440, found nothing else in dev's Storage API and Preservation API databases. The commit reconciler ([#459](https://github.com/digirati-co-uk/digital-preservation/issues/459)) rebuilds that URL on the current `Fedora__Root` before calling it ([#540](https://github.com/digirati-co-uk/digital-preservation/pull/540)), so a job mid-commit during the switch still finds its transaction, including after Fedora comes off `mx-private`. Run the scan in each environment before switching it.

The alternatives were rejected:

* **Cloud Map DNS, straight to the task.** It has no load balancer, and so no idle cap. But the task's address changes on every restart, and there is no health-based routing.
* **ECS Service Connect.** It puts a proxy in the path with its own timeouts (5 minutes idle by default), which would have to be set to 0. That brings back the kind of timeout this change removes.

The cost, accepted: the internal load balancer keeps the 4,000-second idle cap. A single commit longer than about 66 minutes still gets a 504, and the importer then waits for the transaction and checks the Archival Group's version in S3 and Fedora ([#383](https://github.com/digirati-co-uk/digital-preservation/issues/383), [#459](https://github.com/digirati-co-uk/digital-preservation/issues/459)). TCP keepalive (120 s / 30 s / 5 probes) stays, for detecting a dead peer.

Fedora stays registered on `mx-private` too, for now. Local development and the runbook use it, and it comes off only after weeks of its access logs show no other clients. The Fedora alarms ([#464](https://github.com/digirati-co-uk/digital-preservation/issues/464)) move to the internal target group at the same time.

**Rolling it out** to an environment follows [#465](https://github.com/digirati-co-uk/digital-preservation/issues/465):

1. Apply base. If the access-logging attribute fails with "Access Denied for bucket", apply again. That happened on dev: the load balancer tried to enable logging before the new bucket policy had taken effect.
2. Run the database scan.
3. Apply services with the importer idle, and no job mid-commit: `SELECT id FROM import_jobs WHERE active AND commit_transaction IS NOT NULL` in the Storage API database returns no rows. This restarts Fedora, the Storage API and the importer.

### Fedora re-reads every file at commit: `unsafe.write` stays off (D2, T5)

**Decided:** 8 December 2026, by Brian, in [#443](https://github.com/digirati-co-uk/digital-preservation/issues/443). **Measured with:** [preservation-ops#95](https://github.com/uol-dlip/preservation-ops/pull/95), a dev-only switch that is off by default.

Fedora keeps its default, `fcrepo.ocfl.unsafe.write.enabled = false`. At commit, ocfl-java reads every staged file back and computes its digest before writing it to S3. Fedora has already checked each file against our `Digest` header at `PUT` time, so the read-back is a second check of the same bytes. It's the only check that what lands in OCFL is what was sent, and it costs time on every commit.

Measured on dev with the large deposit (2,796 files, 38.7 GB) on Fedora 6.5.1:

| | Run A, off (2 Dec 2026) | Run B, on (2 Dec) | Run C, off (8 Dec) |
|---|---|---|---|
| Commit requested to first S3 write (the read-back) | 4 m 36 s | 10 s | 4 m 40 s |
| Commit requested to data durable in S3 | 9 m 28 s | 4 m 36 s | 9 m 31 s |
| Event emission | 11 m 48 s | 19 m 30 s | 14 m 00 s |
| Commit, as the importer saw it | 1,384 s | 1,693 s | 1,557 s |

#442's earlier run of the same content also had a 4 m 36 s read-back.

* **The setting removes the read-back, and nothing else.** The read-back is a fixed cost of about 8 GB a minute, so the saving grows with the deposit: about 4½ minutes here.
* **That saving is lost in the noise.** Event emission, which comes after the data is durable, varied by up to 8 minutes between runs of the same content. Run B, with the setting on, had the longest commit of the three.
* **Run B's object was correct.** `verify_ocfl_object.py` hashed all 11,185 content files (38.72 GB): no mismatches, no missing files, no orphans. But one good run can't show that bytes never change on the staging disk between `PUT` and commit, and that is the one thing the read-back catches. Nothing else would notice: there are no scheduled fixity checks. Fedora's own warning for the setting is "If this value is incorrect, the object will be corrupted".

The alternative, accepting `unsafe.write`, was rejected: a saving of about 4½ minutes on a 23 to 28 minute commit doesn't justify giving up the only commit-time check of the stored bytes.

**If it's reconsidered,** for example for much larger deposits where the read-back grows, it should come with a scheduled fixity check (`verify_ocfl_object.py`, or Fedora's own), and be applied to test and production as an ordinary ops change. The bigger cost in a large commit is event emission (12 to 20 minutes, single-threaded), which is the thing to look at instead.

Fedora 7.0.0 uses the same ocfl-java (2.2.1), so this carries over to the Fedora 7 upgrade ([#452](https://github.com/digirati-co-uk/digital-preservation/issues/452)).
