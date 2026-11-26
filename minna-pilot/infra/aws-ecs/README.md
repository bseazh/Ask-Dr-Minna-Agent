# Dr Chau v1 on AWS ECS

This deployment belongs to AWS project `Pixel Perfect` (account `842422316842`) in Sydney (`ap-southeast-2`). The reproducible infrastructure is in [`template.yaml`](template.yaml). The site is currently served from `https://d14xa0yw9mssiy.cloudfront.net/`; no custom DNS name has been cut over.

## What runs

- One ECS Fargate task runs the existing application image from the private ECR repository `dr-chau-parenting-v1`.
- An encrypted EFS file system, mounted at `/data`, holds the SQLite database and the 21 approved videos. A single task avoids concurrent SQLite writers. EFS automatic backups are enabled.
- CloudFront provides HTTPS without a custom domain. Its origin is an Application Load Balancer; the load balancer only accepts CloudFront origin IP ranges, and the task only accepts the load balancer.
- The Anam and DeepSeek API keys are in Secrets Manager secret `drchau/v1/provider-keys`. The generated admin password is in `drchau/v1/admin-password`. Never put either secret in Git, a container image, or a handoff ZIP.
- ECS application logs are in `/ecs/drchau-v1/app`. Raw conversation-turn logging is disabled in this deployment.

## Operate and update

Use an AWS CLI profile signed in to this project, and pass `--region ap-southeast-2` on commands. Stack name: `drchau-v1-ecs`; ECS cluster: `drchau-v1`; ECS service: `drchau-v1-app`.

1. Inspect the stack, ECS service health, and target-group health before changing anything. The public `/health/ready` endpoint reports provider configuration.
2. Build the app image for `linux/amd64`, push a new immutable tag to the private ECR repository, and update the stack's `ImageUri` parameter with the new tag. Do not deploy an uncommitted working tree as a release.
3. Keep the service at one task. The CloudFormation deployment configuration stops the old task before starting the new task to protect the SQLite database; brief downtime is expected.
4. Check the new CloudFront URL, `/health/ready`, admin login, a video range request, and an actual Anam conversation. The latter requires a browser microphone permission and consumes Anam usage.

The initial point-in-time data import came from the former VPS into the private bucket `drchau-v1-migration-842422316842-syd`; the one-off ECS task family `drchau-v1-import` copied it to EFS. The bucket is not the live database or video source. Preserve it until the project owner confirms a backup/retention policy.

`PUBLIC_ORIGIN` is set to the CloudFront URL in the stack. To move to the doctor's own domain, configure DNS and a certificate, update the CloudFront distribution and `PUBLIC_ORIGIN` together, and test cookies, CORS, Anam, and media playback before switching users. The Persona's stored Custom LLM URL is not used by the current public voice flow: session creation explicitly selects Anam's client-controlled LLM mode.

ECS/Fargate, EFS, the load balancer, public IPv4, CloudFront transfer, Secrets Manager, backups, and S3 can accrue AWS charges even when no one is using the site. The project owner should check billing and set a suitable spend limit; a team member cannot see the project's billing page.
