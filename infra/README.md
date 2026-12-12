# Private cloud architecture and release runbook

The serving stack runs the analyst dashboard, five saved models, forecast results and the review journal on one private host. One machine owns the SQLite journal. An independent optional batch pipeline for dataset ingestion is documented under `infra/batch/`.

## What has been checked

| Component | Evidence |
|---|---|
| Serving code and image inputs | The offline checker stages the Docker allowlist into an empty directory, loads all five models using the installed Windows Python environment, reads the historical review cases, and checks 14 forecast and 112 backtest rows. |
| Infrastructure code | Both serving templates parse offline. Their references resolve. The checker inspects private networking, release integrity, storage retention, monitoring and the session port. Git Bash accepted the installation script with its syntax-only check. |
| Linux container | The Dockerfile selects Linux/amd64 Python 3.11 and pins the model runtime packages. Image build, runtime compatibility with the saved Windows-trained models and container restart need a Docker-capable machine. |
| AWS operations | Stack validation by the AWS service, provisioning, IAM enforcement, disk recovery, alarm delivery and load capacity require a separately authorized account test. |

## Request path and service boundaries

```text
Analyst browser on localhost
    -> IAM-authorized Session Manager tunnel, fixed destination port 8000
    -> private EC2 host, loopback-published container port
    -> API and dashboard
       -> read-only image containing trusted models and evaluation artifacts
       -> one encrypted EBS volume containing SQLite review events

Release publisher -> private versioned S3 object
    -> host reads one approved object version and checks archive digest
    -> Docker loads and runs the pinned image ID as UID 10001

API request logs -> CloudWatch Logs (14 days)
Host health probe -> CloudWatch metric -> alarm -> existing SNS topic
```

`storage.yaml` owns the S3 release bucket and its TLS policy. `service.yaml` owns compute, the review volume, role, session document, log group, health probe and alarm. S3 holds the image archive. Reading the bucket is a release-time operation. Dashboard requests stay within the running application.

## Recheck locally

Run these in the extracted project root. The Python check requires the project's model packages and PyYAML. The optional Bash check parses the remote installation script without executing it.

```powershell
python infra/check_offline.py
python infra/check_offline.py --bash "C:/Program Files/Git/bin/bash.exe"
```

### Container acceptance on a Docker-capable machine

The first image build needs the base image and pinned Linux wheels from a trusted cache or an approved registry connection. The normal Windows demo runs independently of Docker. Use the release's trusted model files, since Python pickle loading executes code.

```powershell
docker build --platform linux/amd64 -t smart-anomaly:handover .
docker volume create smart-anomaly-reviews
docker run -d --name review-demo --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges --mount source=smart-anomaly-reviews,target=/var/lib/smart-anomaly --publish 127.0.0.1:8000:8000 smart-anomaly:handover
docker inspect --format '{{.State.Health.Status}}' review-demo
Invoke-RestMethod http://127.0.0.1:8000/health
```

Wait for `healthy` and five models. Open `http://127.0.0.1:8000/dashboard`, record a review, inspect its history, restart with `docker restart review-demo`, and verify the same review is still present. Exercise a saved scoring example and compare its score and threshold with the Windows demo. Stop the container with `docker stop review-demo` after the check. Keep the named volume if its decisions should persist.

## Deployment procedure for a future approved pilot

This procedure creates billable resources. The local handover and checker do not invoke it.

1. Choose one AWS account, region, VPC and private subnet. Supply that subnet's actual availability zone, a reviewed x86_64 Amazon Linux 2023 AMI with AWS CLI v2 and the SSM agent, and an existing same-region SNS standard topic with a confirmed responder. The subnet needs working DNS and outbound HTTPS to the Amazon Linux package repository, S3, SSM and its messaging endpoints, CloudWatch Logs and CloudWatch Metrics. Supply the required VPC endpoints or routed egress and suitable endpoint policies. A public IP and inbound firewall rules are unnecessary.
2. Validate both templates with CloudFormation in that account and inspect change sets. Create the storage stack first. Capture its `Bucket` output. Limit object publishing to your release role and confirm versioning is active before uploading. The serving host has read access only for the approved release object version.
3. After container acceptance, save the image with `docker save -o review-image.tar smart-anomaly:handover`. Record `(Get-FileHash review-image.tar -Algorithm SHA256).Hash.ToLowerInvariant()` and `docker image inspect --format '{{.Id}}' smart-anomaly:handover`. Upload the archive to `releases/review-image.tar` using S3 PutObject and capture the response's `VersionId`. Choose a release publisher authorized to distribute the bundled models and historical examples within this pilot.
4. Create the service stack using its named parameters. Supply the bucket name, exact version ID, 64-character lowercase archive digest, and 64-character image ID with its `sha256:` prefix removed. Acknowledge `CAPABILITY_IAM`. The SSM association installs Docker, mounts and checks the dedicated disk, verifies the archive, starts the restricted container and waits for its model health check. Allow several minutes for registration. Inspect stack events and SSM association output if installation fails.
5. Scope the analyst's `ssm:StartSession` permissions to the specific instance and the stack's fixed-port session document. Enable the account's normal session data channel and own-session termination permissions. Keep shell sessions, `SendCommand`, release publishing and AWS administration with operators. With the local AWS CLI and Session Manager plugin installed, run `aws ssm start-session --target INSTANCE_ID --document-name SESSION_DOCUMENT --region REGION` using the stack outputs. Visit `http://127.0.0.1:8000/dashboard` while that session is open.
6. Check the sample case, review history, scoring and forecast as in local acceptance. Inspect the application log group, the `SmartAnomaly/Review` health metric and the registered alarm. Trigger a controlled service interruption in a test environment, confirm that three failed or missing one-minute periods notify the responder, restore the application and confirm the recovery notification. Record dates, stack version, region and observed results.

### Release changes, rollback and recovery

Keep a release record pairing the S3 version ID, archive digest, image ID and source version. Update the three release parameters together using a change set. The association verifies the new image before replacing the running container. Replacement has a service interruption. Restore the previous parameter trio to roll back. Confirm schema compatibility and test review-history reads after either operation.

Before replacing a host, changing subnets or modifying the review schema, stop writes, take a snapshot of the review disk and test restoring a copy in the same availability zone. The service template creates a new disk on initial deployment. Restoring a previous journal into a new stack requires an explicit recovery procedure, such as copying the consistent journal from a restored snapshot while the new API is stopped. Record recovery time and the latest restored review. A single attached disk can require detaching the previous instance during host replacement.

Deleting stacks can leave the retained S3 bucket, release versions, snapshots and review volume accruing charges. Inventory them, preserve the required evidence and agree their retention with the owner. Private networking, the host, EBS, storage, logs, alarms, custom metrics and notifications can also incur charges during operation.

### Operating scope

This design targets a private single-team pilot. It has one failure domain and one journal writer. The tunnel identifies the AWS principal at the perimeter. The application journal records case, decision, note, timestamp and version. Per-review analyst identity, application roles, automated backup and tested restore, capacity targets and resilience across availability zones need additional implementation or acceptance before handling live client data. The reference datasets and model metrics remain historical, and the service does not participate in live payment authorization.
