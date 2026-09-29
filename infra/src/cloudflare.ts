/**
 * Cloudflare R2 resources.
 *
 * Requires:
 *   pulumi config set cloudflare:apiToken --secret
 *   pulumi config set cloudflare:accountId
 *
 * The API token needs permissions:
 *   - R2 Bucket: Read + Write
 *   - Account: Read
 */

import * as cloudflare from "@pulumi/cloudflare";
import * as pulumi from "@pulumi/pulumi";

export interface CloudflareResources {
  bucketName: pulumi.Output<string>;
  publicUrl: pulumi.Output<string>;
}

export function createCloudflareResources(config: pulumi.Config): CloudflareResources {
  const bucketName = config.require("r2_bucket_name");
  const publicUrl = config.get("r2_public_url") ?? `https://${bucketName}.r2.cloudflarestorage.com`;
  // R2BucketArgs.accountId is required by @pulumi/cloudflare v5.x's schema —
  // read from the provider's own config namespace (`cloudflare:accountId`),
  // the same namespace `cloudflare:apiToken` lives in.
  const accountId = new pulumi.Config("cloudflare").require("accountId");

  // R2 bucket for uploads and rendered outputs.
  //
  // CORS (allowing the browser to PUT directly to a presigned URL) is NOT
  // configurable here — @pulumi/cloudflare v5.x's R2BucketArgs dropped the
  // corsRules field and does not yet expose a replacement resource for it.
  // Configure CORS via the Cloudflare dashboard (R2 → bucket → Settings →
  // CORS Policy) or the R2 API directly until the provider adds support:
  //   allowedOrigins: the deployed web app origin(s) (not "*" in production)
  //   allowedMethods: GET, PUT, HEAD
  //   allowedHeaders: "*"
  //   maxAgeSeconds: 3600
  const bucket = new cloudflare.R2Bucket("aidirector-media", {
    accountId,
    name: bucketName,
    location: "WEUR", // Western Europe — closest to Neon (Frankfurt) + Upstash (Frankfurt)
  });

  // Lifecycle policy — auto-delete objects after 90 days (unless retained for export)
  // Applied via Cloudflare dashboard because R2 lifecycle rules are not yet in the
  // Pulumi Cloudflare provider as of v5.x. Uncomment when available:
  //
  // new cloudflare.R2BucketLifecycle("aidirector-media-lifecycle", {
  //   bucketId: bucket.id,
  //   rules: [{
  //     id: "auto-expire",
  //     status: "enabled",
  //     expiration: { days: 90 },
  //   }],
  // });

  return {
    bucketName: bucket.id,
    publicUrl: pulumi.output(publicUrl),
  };
}
