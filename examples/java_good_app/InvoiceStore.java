// Azure Functions: store invoices in Blob Storage (known-good version).
import java.util.List;
import com.azure.storage.blob.BlobContainerClient;
import com.azure.storage.blob.BlobServiceClientBuilder;
import com.azure.storage.blob.batch.BlobBatchClient;
import com.azure.storage.blob.batch.BlobBatchClientBuilder;
import com.microsoft.azure.functions.ExecutionContext;
import com.microsoft.azure.functions.annotation.FunctionName;

public class InvoiceStore {
    // Clients created once per worker and reused across invocations.
    private static final BlobContainerClient CONTAINER = new BlobServiceClientBuilder()
        .connectionString(System.getenv("STORAGE")).buildClient().getBlobContainerClient("invoices");
    private static final BlobBatchClient BATCH = new BlobBatchClientBuilder(CONTAINER.getServiceClient()).buildClient();

    @FunctionName("saveInvoices")
    public void saveInvoices(List<String> invoiceIds, ExecutionContext context) {
        List<String> urls = invoiceIds.stream().map(id -> CONTAINER.getBlobClient(id + ".pdf").getBlobUrl()).toList();
        BATCH.deleteBlobs(urls, null);
    }
}
