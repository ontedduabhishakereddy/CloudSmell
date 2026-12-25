// DynamoDB access for orders (known-bad version).
import { DynamoDBClient } from "@aws-sdk/client-dynamodb";
import { DynamoDBDocumentClient, GetCommand, ScanCommand } from "@aws-sdk/lib-dynamodb";

const TABLE = process.env.ORDERS_TABLE ?? "orders";
const doc = DynamoDBDocumentClient.from(new DynamoDBClient({}));

export async function getOrders(orderIds: string[]) {
  const items = await Promise.all(
    orderIds.map((id) => doc.send(new GetCommand({ TableName: TABLE, Key: { id } }))), // smell: CS-001
  );
  return items.map((r) => r.Item).filter(Boolean);
}

export async function allPendingOrders() {
  const resp = await doc.send(new ScanCommand({ TableName: TABLE })); // smell: CS-003
  return (resp.Items ?? []).filter((o) => o.status === "pending");
}
