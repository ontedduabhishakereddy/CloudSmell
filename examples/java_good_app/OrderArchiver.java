// AWS Lambda: archive orders to S3 and load them from DynamoDB (known-good version).
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import com.amazonaws.services.lambda.runtime.Context;
import software.amazon.awssdk.core.sync.RequestBody;
import software.amazon.awssdk.services.dynamodb.DynamoDbClient;
import software.amazon.awssdk.services.dynamodb.model.AttributeValue;
import software.amazon.awssdk.services.dynamodb.model.BatchGetItemResponse;
import software.amazon.awssdk.services.dynamodb.model.KeysAndAttributes;
import software.amazon.awssdk.services.s3.S3Client;
import software.amazon.awssdk.services.s3.model.ListObjectsV2Response;

public class OrderArchiver {
    private static final String BUCKET = "order-archive";
    private static final int BATCH_GET_LIMIT = 100;
    private static final S3Client S3 = S3Client.create(); // created once, reused across warm invocations
    private static final DynamoDbClient DDB = DynamoDbClient.create();

    public int handleRequest(Map<String, List<String>> event, Context context) {
        // One object per batch (JSON Lines) instead of one PUT per order.
        String body = String.join("\n", event.get("orderIds"));
        S3.putObject(b -> b.bucket(BUCKET).key("orders/batch-" + context.getAwsRequestId() + ".jsonl"), RequestBody.fromString(body));
        int total = 0;
        for (ListObjectsV2Response page : S3.listObjectsV2Paginator(b -> b.bucket(BUCKET).prefix("orders/"))) {
            total += page.keyCount();
        }
        return total;
    }

    public List<Map<String, AttributeValue>> loadOrders(List<String> ids) {
        List<Map<String, AttributeValue>> orders = new ArrayList<>();
        for (int start = 0; start < ids.size(); start += BATCH_GET_LIMIT) {
            List<Map<String, AttributeValue>> keys = ids.subList(start, Math.min(ids.size(), start + BATCH_GET_LIMIT)).stream()
                .map(id -> Map.of("id", AttributeValue.fromS(id))).toList();
            Map<String, KeysAndAttributes> request = Map.of("orders", KeysAndAttributes.builder().keys(keys).build());
            while (!request.isEmpty()) {
                BatchGetItemResponse resp = DDB.batchGetItem(b -> b.requestItems(request));
                orders.addAll(resp.responses().getOrDefault("orders", List.of()));
                request = resp.unprocessedKeys();
            }
        }
        return orders;
    }
}
