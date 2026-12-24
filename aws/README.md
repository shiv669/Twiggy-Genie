# Twiggy deployment, Sydney

The reviewed plan is one Lightsail Small container service (`twiggy-genie-api`, $15/month) and one private, encrypted Lightsail PostgreSQL 16 Micro database (`twiggy-genie-db`, $15/month). Both use `Project=TwiggyGenie` and `Environment=Development`. No Pursuit resource is read beyond account-wide listing or changed. Total is about $30/month, roughly $0.041/hour before taxes, transfer overages, snapshots or other charges. Credit eligibility is unverified; inspect the AWS Billing credits page for service restrictions and expiry before approving creation.

Run `./aws/preflight.ps1` first. It makes no changes and verifies account `642804682752`, region `ap-southeast-2`, exact resource names, versions and prices. `./aws/cleanup.ps1` without arguments is also read only.

After explicit operator approval of the two resources and cost, commit the source and run:

```powershell
./aws/deploy.ps1 -ApprovalPhrase 'CREATE TWIGGY $30/MONTH'
```

The script generates separate 256-bit hex database passwords and stores them as Windows DPAPI encrypted values in ignored `aws/.secrets.clixml`, usable only by the same Windows user on this machine. It sends the master password to AWS only for database creation and a temporary bootstrap deployment. The bootstrap deployment applies checksum-locked transactional migrations, seeds the official catalogue once, creates a restricted `twiggy_app` role and verifies 120 restaurants, 3,000 dishes, zero users and zero orders. A second deployment replaces the bootstrap container with the one-worker API and only the restricted role credential. Lightsail deployment environment variables are visible to authorized control-plane operators; they are not a dedicated secret vault. Temporary plaintext CLI JSON files are removed after each call.

The app uses `sslmode=verify-full` and a checked-in public RDS Sydney CA bundle. The database is private. The existing-resource release uses the Lightsail service-private DNS address for the Next.js to FastAPI proxy, rather than container-local `localhost`; AWS documents the `<service-name>.service.local:<port>` form for private service traffic. The public Lightsail endpoint uses managed HTTPS. The actual URL is written to sanitized `aws/deployment.json` after `/ready` succeeds. The public API path is `/api/eval/token` and MCP path is exactly `/mcp`.

During the Phase 9D `./aws/deploy.ps1 -UpdateExisting` release, the master rotation operation completed successfully before the clean deployment. The restricted `twiggy_app` rotation was verified by successful new-credential authentication, rejection of the previous runtime credential and zero old authenticated sessions. The active application used the restricted role. The master rotation was verified through the completed AWS operation and successful migration connection using the replacement credential; a separate direct authentication attempt using the retired master credential was not performed. Old values may remain in historical Lightsail deployment records, and their removal is not claimed.

The script never deletes an AWS resource after failure. Inspect Twiggy logs and state, then use the existing recovery path appropriate to the observed state. `./aws/rotate-bootstrap-password.ps1` resumes a recorded terminal Lightsail master-password operation and commits its pending value to the local DPAPI file; this matters when AWS completed the update but the local process stopped before recording it. `./aws/promote-clean.ps1` promotes the active API/web images while removing `MIGRATION_DATABASE_URL`, `TWIGGY_APP_PASSWORD` and `TWIGGY_OLD_APP_PASSWORD` from the API runtime. It does not run migrations or rotate credentials. Use it only after the staged API is serving correctly and schema changes are unnecessary. The December 24 recovery used this path for version 26 after versions 001 through 009 were already present. Old Lightsail records may retain credential strings; this procedure does not claim they were erased. Rollback is limited to a deployment whose database URL matches the current restricted runtime credential and which contains no migration credentials. To restore an eligible previous version:

```powershell
aws lightsail get-container-service-deployments --region ap-southeast-2 --service-name twiggy-genie-api --query 'deployments[].{version:version,state:state}'
./aws/rollback.ps1 -DeploymentVersion <previous-version>
```

For cleanup, `./aws/cleanup.ps1` previews the exact targets. `./aws/cleanup.ps1 -Execute -ApprovalPhrase 'DELETE TWIGGY ONLY'` deletes only tagged resources named `twiggy-genie-api` and `twiggy-genie-db`, and requests a final database snapshot. That snapshot may continue to cost money and must be reviewed separately.

The official Lightsail Control plugin is downloaded from the [AWS documented Windows URL](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-install-software.html) into ignored `tools/lightsailctl.exe`. The deployment script adds it to `PATH` for its own process only. AWS CLI 2 and Docker Linux engine are also required.

After deployment, run `python scripts/mcp_acceptance.py <public-https-base-url>` and `python scripts/mcp_session_isolation.py <public-https-base-url>` with the virtual environment interpreter. The acceptance runner skips its catalogue-mutation fixture for every URL other than the original local Phase 3 test endpoint. Run the separate MCP Inspector flow before claiming named external-client acceptance. Keep one worker and one replica while supporting legacy sessions because the official SDK holds their transport state per process.
