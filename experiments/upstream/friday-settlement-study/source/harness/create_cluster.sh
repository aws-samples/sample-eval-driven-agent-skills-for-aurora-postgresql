#!/usr/bin/env bash
# create_cluster.sh — stand up a disposable Aurora PostgreSQL cluster for the Friday scenario.
#
# Creates the cluster + writer + a Secrets Manager secret, then prints the two env vars the
# harness scripts need (AURORA_CLUSTER_ARN, AURORA_SECRET_ARN).
#
# Requires: AWS CLI v2 (v1 does not support --serverless-v2-scaling-configuration), credentials
# for the target account, and jq. Everything is a disposable dev resource (tagged max-age-in-days).
#
# Usage:
#   CLUSTER=my-aeats-test PASSWORD='<choose-one>' ./create_cluster.sh
#   # optional: REGION (default us-east-1), INSTANCE_CLASS (default db.serverless),
#   #           ENGINE_VERSION (default 17.10)
set -euo pipefail

CLUSTER="${CLUSTER:?set CLUSTER=<cluster-identifier>}"
PASSWORD="${PASSWORD:?set PASSWORD=<master-password>}"
REGION="${REGION:-us-east-1}"
ENGINE_VERSION="${ENGINE_VERSION:-17.10}"
INSTANCE_CLASS="${INSTANCE_CLASS:-db.serverless}"
DB="${DB:-appdb}"
MASTER_USER="${MASTER_USER:-svcadmin}"

echo ">> Creating cluster ${CLUSTER} (Aurora PostgreSQL ${ENGINE_VERSION}, Serverless v2, Data API on) in ${REGION}"
aws rds create-db-cluster --region "$REGION" \
  --db-cluster-identifier "$CLUSTER" \
  --engine aurora-postgresql --engine-version "$ENGINE_VERSION" \
  --master-username "$MASTER_USER" --master-user-password "$PASSWORD" \
  --database-name "$DB" \
  --serverless-v2-scaling-configuration MinCapacity=0.5,MaxCapacity=4 \
  --enable-http-endpoint \
  --no-deletion-protection --backup-retention-period 1 \
  --tags Key=Environment,Value=dev Key=max-age-in-days,Value=7 >/dev/null

echo ">> Creating writer instance ${CLUSTER}-1"
aws rds create-db-instance --region "$REGION" \
  --db-instance-identifier "${CLUSTER}-1" \
  --db-cluster-identifier "$CLUSTER" \
  --engine aurora-postgresql --db-instance-class "$INSTANCE_CLASS" \
  --enable-performance-insights \
  --tags Key=Environment,Value=dev Key=max-age-in-days,Value=7 >/dev/null

echo ">> Waiting for the writer to become available (a few minutes) ..."
aws rds wait db-instance-available --region "$REGION" --db-instance-identifier "${CLUSTER}-1"

echo ">> Creating Secrets Manager secret ${CLUSTER}-creds"
SECRET_ARN=$(aws secretsmanager create-secret --region "$REGION" \
  --name "${CLUSTER}-creds" \
  --secret-string "{\"username\":\"${MASTER_USER}\",\"password\":\"${PASSWORD}\"}" \
  --query ARN --output text)

CLUSTER_ARN=$(aws rds describe-db-clusters --region "$REGION" \
  --db-cluster-identifier "$CLUSTER" --query 'DBClusters[0].DBClusterArn' --output text)

cat <<EOF

>> Done. Export these for the harness scripts:

  export AURORA_CLUSTER_ARN="${CLUSTER_ARN}"
  export AURORA_SECRET_ARN="${SECRET_ARN}"          # master (svcadmin) -- setup/DDL only

Next:
  1. Run harness/setup.sql            (schema + seed; statement-by-statement over Data API, or psql)
  2. Run harness/create_agent_role.sql (replace :password and :app_password; creates aeats_agent
       [read-only] and agenteats_app [the application role the lock-contention setup runs as])
  3. Create a secret for agenteats_app and export it -- the setup/recovery run AS the application,
       not the master user:
         aws secretsmanager create-secret --region ${REGION} --name ${CLUSTER}-app-creds \\
           --secret-string '{"username":"agenteats_app","password":"<app_password>"}'
         export AURORA_APP_SECRET_ARN=<arn printed above>
  4. python harness/aeats_payout_lock_contention.py     (uses AURORA_APP_SECRET_ARN)
  5. Run apg_investigation_agent with prompt.txt (baseline, then with the skill)
  6. python harness/aeats_recovery_receipt.py         (uses AURORA_APP_SECRET_ARN)

Teardown when finished:
  aws rds delete-db-instance --region ${REGION} --db-instance-identifier ${CLUSTER}-1 --skip-final-snapshot
  aws rds delete-db-cluster  --region ${REGION} --db-cluster-identifier ${CLUSTER} --skip-final-snapshot
  aws secretsmanager delete-secret --region ${REGION} --secret-id ${CLUSTER}-creds --force-delete-without-recovery
  aws secretsmanager delete-secret --region ${REGION} --secret-id ${CLUSTER}-app-creds --force-delete-without-recovery
EOF
