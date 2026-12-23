#!/bin/bash
# up.sh <name> <port> <image> <extra opts>
export MSYS_NO_PATHCONV=1
docker rm -f fx-$1 >/dev/null 2>&1
docker exec fx-pg createdb -U postgres fc_$1 2>/dev/null
docker run -d --name fx-$1 --network fx -p $2:8080 -e CATALINA_OPTS="-Dfcrepo.properties.management=relaxed -Dfcrepo.persistence.defaultDigestAlgorithm=sha256 -Dfcrepo.jms.enabled=false -Dfcrepo.db.url=jdbc:postgresql://fx-pg:5432/fc_$1 -Dfcrepo.db.user=postgres -Dfcrepo.db.password=pg -Dfcrepo.storage=ocfl-s3 -Dfcrepo.aws.access-key=minioadmin -Dfcrepo.aws.secret-key=minioadmin -Dfcrepo.aws.region=us-east-1 -Dfcrepo.s3.endpoint=http://fx-minio:9000 -Dfcrepo.s3.path.style.access=true -Dfcrepo.ocfl.s3.bucket=ocfl -Dfcrepo.ocfl.s3.prefix=$1 -Dfcrepo.log=INFO -Dfcrepo.log.kernel=DEBUG -Xmx4g $4" $3 >/dev/null
for i in $(seq 90); do [ "$(curl -s -o /dev/null -w '%{http_code}' -u fedoraAdmin:fedoraAdmin http://localhost:$2/fcrepo/rest/)" = 200 ] && echo "$1 up" && exit 0; sleep 2; done
docker logs --tail 30 fx-$1; exit 1
