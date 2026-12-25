// AWS Lambda: archive orders to S3 and load them from DynamoDB (known-bad version).
import java.util.List;
import java.util.Map;
import com.amazonaws.services.lambda.runtime.Context;
import software.amazon.awssdk.core.sync.RequestBody;
import software.amazon.awssdk.services.dynamodb.DynamoDbClient;
import software.amazon.awssdk.services.dynamodb.model.AttributeValue;
import software.amazon.awssdk.services.dynamodb.model.GetItemResponse;
import software.amazon.awssdk.services.s3.S3Client;
import software.amazon.awssdk.services.s3.model.ListObjectsV2Response;

public class OrderArchiver {
    private static final String BUCKET = "order-archive";

    public int handleRequest(Map<String, List<String>> event, Context context) {
        S3Client s3 = S3Client.create(); // smell: CS-004
        for (String id : event.get("orderIds")) {
            s3.putObject(b -> b.bucket(BUCKET).key("orders/" + id + ".json"), RequestBody.fromString(id)); // smell: CS-001
        }
        ListObjectsV2Response listing = s3.listObjectsV2(b -> b.bucket(BUCKET).prefix("orders/")); // smell: CS-003
        return listing.keyCount();
    }

    public List<Map<String, AttributeValue>> loadOrders(DynamoDbClient ddb, List<String> ids) {
        return ids.stream()
            .map(id -> ddb.getItem(b -> b.tableName("orders").key(Map.of("id", AttributeValue.fromS(id))))) // smell: CS-001
            .map(GetItemResponse::item)
            .toList();
    }
}
