# Private batch ingestion

This optional stack runs the Credit Card CSV adapter on AWS Batch Fargate. The operator supplies one private S3 object version and one run ID per job. The job writes two Parquet files and publishes the verified manifest last. The dashboard continues to serve its separately packaged historical models and explanations.

## Local evidence

From the project directory run `python -m infra.batch.check_offline` with the local project dependencies and PyYAML available. The test runs the existing ingestion CLI and verifier on a two-row synthetic CSV and exercises the worker against an in-memory object store. It checks an interrupted upload, a successful retry, a repeated run and a conflicting run ID. The template is checked locally. AWS scheduling, private subnet connectivity, IAM enforcement, image pulls, capacity, actual costs and full-dataset cloud throughput require a live deployment to verify.

## Infrastructure and inputs

The stack creates a private versioned S3 bucket with forced TLS, encryption at rest, and public access blocked. An on-demand Fargate compute environment has a four-vCPU cap. Each job requests one vCPU and 4 GiB RAM, uses the Fargate temporary disk, has a one-hour limit per attempt, and can try twice. There is one queue and no automatic submissions. The job role can read specific versions of `raw/credit_card/creditcard.csv` and create or inspect only the two derived-output paths. The execution role can pull the pinned ECR image and write logs. Operators provide private subnets with DNS, routing and allowed HTTPS access to S3, ECR API, ECR Docker registry and CloudWatch Logs.

If a future live run is authorized, an operator needs permission and data rights for the upload, a private ECR repository in the target account and region, deployment permissions, and permission to submit jobs. Keep production data out of the image. Build from the repository root with `docker build --platform linux/amd64 -f infra/batch/Dockerfile -t smart-anomaly-ingest .`. Push the image to the designated private ECR repository and record the registry digest. The stack accepts the repository name, 64-character digest, VPC and private subnets. Use the stack outputs for the data bucket, job queue and job definition.

Upload one licensed CSV under the exact input key above and record the S3 version ID. Submit the job with parameters `inputVersion` and `runId`. A run ID accepts 1 to 64 letters, digits, underscores or dashes. Read its completion status and CloudWatch log stream. The machine-readable result appears at `derived/credit_card/runs/<runId>/manifest.json`; consumers should read this manifest before accessing the referenced, version-pinned objects.

## Recovery and retention

Each derived object is named by its SHA-256 and created with a conditional write. A second writer can reuse an existing object only if the service-reported checksum and byte length match. The manifest records the input version, adapter input hash, worker image digest, row counts, file sizes, hashes and S3 output version IDs. A completed manifest is immutable under the worker role. A failed or competing run may leave unreferenced objects. Retry the same version and run ID for recovery. Use a new run ID for a new release or input. A storage operator must check all published manifests before pruning unreferenced versions.

The bucket is retained when the stack is deleted. Storage, Fargate, logs and network resources may incur charges in an actual account. The batch role has no permissions to delete objects or submit jobs. Only Credit Card ingestion is wired into this cloud worker. The other three adapters remain available through the local CLI.
