// Lambda: archive a batch of orders to S3 (known-good version).
import { S3Client, PutObjectCommand, paginateListObjectsV2 } from "@aws-sdk/client-s3";
import type { Context } from "aws-lambda";

const BUCKET = process.env.ARCHIVE_BUCKET ?? "order-archive";
const s3 = new S3Client({}); // created once, reused across warm invocations

export const handler = async (event: { orders: { id: string }[] }, context: Context) => {
  // One object per batch (JSON Lines) instead of one PUT per order.
  const body = event.orders.map((o) => JSON.stringify(o)).join("\n");
  await s3.send(new PutObjectCommand({ Bucket: BUCKET, Key: `orders/batch-${context.awsRequestId}.jsonl`, Body: body }));

  let total = 0;
  for await (const page of paginateListObjectsV2({ client: s3 }, { Bucket: BUCKET, Prefix: "orders/" })) {
    total += page.KeyCount ?? 0;
  }
  return { archived: event.orders.length, totalInArchive: total };
};
