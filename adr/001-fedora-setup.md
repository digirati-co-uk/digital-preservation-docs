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

### Nothing watches a commit while it runs (T13)

**Decided:** 3 December 2026, in [#451](https://github.com/digirati-co-uk/digital-preservation/issues/451): proposed by Brian and agreed in Tom's review of the code, [digital-preservation#521](https://github.com/digirati-co-uk/digital-preservation/pull/521).

The importer keeps a Fedora transaction alive with a `POST` every minute while it adds files, because Fedora expires a transaction it hasn't heard from for 3 minutes. That keep-alive stays.

Once the commit `PUT` is sent, nothing else is sent for that transaction until the `PUT` returns. The importer used to poll the transaction every 30 minutes during the commit, and cancel the `PUT` if Fedora said the transaction was gone. That poll was removed because:

* **It could only act after the commit had finished.** Fedora answers 404 or 410 for a transaction only once its commit is over, and by then the `PUT` has its own answer.
* **Its own request was not a quick check.** Past the 3-minute expiry, a `GET` on a committing transaction blocks until the commit ends: a second long request on the same network path as the commit.
* **What it guarded against is handled anyway.** A commit that runs past the load balancer's 4,000-second idle cap gets a 504, and a dead connection is found by TCP keepalive (120 s / 30 s / 5 probes). In both cases the importer waits for the transaction to finish, then checks the Archival Group's version in S3 and in Fedora before reporting success or failure ([#383](https://github.com/digirati-co-uk/digital-preservation/issues/383), [#459](https://github.com/digirati-co-uk/digital-preservation/issues/459)).

The alternative, keeping the poll, was rejected: the fresh 4,000-second window of its own request bought nothing that the 504 handling doesn't already cover.
