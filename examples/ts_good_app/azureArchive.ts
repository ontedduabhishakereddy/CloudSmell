// Azure Functions: archive orders to Blob Storage and read them back from Cosmos DB (known-good version).
import { app, HttpRequest, InvocationContext } from "@azure/functions";
import { BlobServiceClient } from "@azure/storage-blob";
import { CosmosClient } from "@azure/cosmos";

// Clients created once per worker and reused across invocations.
const blobs = BlobServiceClient.fromConnectionString(process.env.STORAGE_CONNECTION ?? "");
const cosmos = new CosmosClient(process.env.COSMOS_CONNECTION ?? "");

export async function archiveOrders(request: HttpRequest, context: InvocationContext) {
  const orders = (await request.json()) as { id: string }[];
  // One blob per batch (JSON Lines) instead of one upload per order.
  const body = orders.map((o) => JSON.stringify(o)).join("\n");
  await blobs.getContainerClient("orders").getBlockBlobClient(`batch-${context.invocationId}.jsonl`).upload(body, body.length);
  return { status: 200 };
}

export async function recentOrders() {
  const items = cosmos.database("shop").container("orders").items;
  const { resources } = await items.query("SELECT * FROM c ORDER BY c._ts DESC").fetchAll();
  return resources;
}

app.http("archiveOrders", { methods: ["POST"], handler: archiveOrders });
