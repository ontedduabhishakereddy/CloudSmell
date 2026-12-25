// Azure Functions: archive orders to Blob Storage and read them back from Cosmos DB (known-bad version).
import { app, HttpRequest, InvocationContext } from "@azure/functions";
import { BlobServiceClient } from "@azure/storage-blob";
import { CosmosClient } from "@azure/cosmos";

const cosmos = new CosmosClient(process.env.COSMOS_CONNECTION ?? "");

export async function archiveOrders(request: HttpRequest, context: InvocationContext) {
  const blobs = BlobServiceClient.fromConnectionString(process.env.STORAGE_CONNECTION ?? ""); // smell: CS-004
  const container = blobs.getContainerClient("orders");
  const orders = (await request.json()) as { id: string }[];
  for (const order of orders) {
    const body = JSON.stringify(order);
    await container.getBlockBlobClient(`${order.id}.json`).upload(body, body.length); // smell: CS-001
  }
  return { status: 200 };
}

export async function recentOrders() {
  const items = cosmos.database("shop").container("orders").items;
  const page = await items.query("SELECT * FROM c ORDER BY c._ts DESC").fetchNext(); // smell: CS-003
  return page.resources;
}

app.http("archiveOrders", { methods: ["POST"], handler: archiveOrders });
