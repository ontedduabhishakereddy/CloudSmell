// Lambda: archive a batch of orders to S3 (known-bad version).
import { S3Client, PutObjectCommand, ListObjectsV2Command } from "@aws-sdk/client-s3";

const BUCKET = process.env.ARCHIVE_BUCKET ?? "order-archive";

export const handler = async (event: { orders: { id: string }[] }) => {
  const s3 = new S3Client({}); // smell: CS-004

  for (const order of event.orders) {
    await s3.send(new PutObjectCommand({ Bucket: BUCKET, Key: `orders/${order.id}.json`, Body: JSON.stringify(order) })); // smell: CS-001
  }

  const resp = await s3.send(new ListObjectsV2Command({ Bucket: BUCKET, Prefix: "orders/" })); // smell: CS-003
  return { archived: event.orders.length, totalInArchive: resp.KeyCount ?? 0 };
};
