// DynamoDB access for orders (known-good version).
import { DynamoDBClient } from "@aws-sdk/client-dynamodb";
import { DynamoDBDocumentClient, BatchGetCommand, paginateScan } from "@aws-sdk/lib-dynamodb";

const TABLE = process.env.ORDERS_TABLE ?? "orders";
const BATCH_GET_LIMIT = 100; // BatchGetItem maximum keys per request
const doc = DynamoDBDocumentClient.from(new DynamoDBClient({}));

export async function getOrders(orderIds: string[]) {
  const orders: Record<string, unknown>[] = [];
  for (let start = 0; start < orderIds.length; start += BATCH_GET_LIMIT) {
    let request: any = { [TABLE]: { Keys: orderIds.slice(start, start + BATCH_GET_LIMIT).map((id) => ({ id })) } };
    while (request && Object.keys(request).length) {
      const resp = await doc.send(new BatchGetCommand({ RequestItems: request }));
      orders.push(...(resp.Responses?.[TABLE] ?? []));
      request = resp.UnprocessedKeys;
    }
  }
  return orders;
}

export async function allPendingOrders() {
  const orders: Record<string, unknown>[] = [];
  for await (const page of paginateScan({ client: doc }, { TableName: TABLE })) {
    orders.push(...(page.Items ?? []).filter((o) => o.status === "pending"));
  }
  return orders;
}
