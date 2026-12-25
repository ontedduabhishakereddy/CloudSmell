// Azure Functions: store invoices in Blob Storage (known-bad version).
import java.util.List;
import com.azure.storage.blob.BlobContainerClient;
import com.azure.storage.blob.BlobServiceClient;
import com.azure.storage.blob.BlobServiceClientBuilder;
import com.microsoft.azure.functions.ExecutionContext;
import com.microsoft.azure.functions.annotation.FunctionName;

public class InvoiceStore {
    @FunctionName("saveInvoices")
    public void saveInvoices(List<String> invoiceIds, ExecutionContext context) {
        BlobServiceClient blobs = new BlobServiceClientBuilder().connectionString(System.getenv("STORAGE")).buildClient(); // smell: CS-004
        BlobContainerClient container = blobs.getBlobContainerClient("invoices");
        for (String id : invoiceIds) {
            container.getBlobClient(id + ".pdf").deleteIfExists(); // smell: CS-001
        }
    }
}
