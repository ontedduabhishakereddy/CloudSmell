import "@fontsource-variable/inter";
import "@fontsource-variable/jetbrains-mono";
import "./index.css";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import { ScanProvider } from "./lib/scan-store";
import { ThemeProvider } from "./lib/theme";

// After a rebuild an open tab still asks for the old chunk files, which are gone:
// load the new build once instead of showing a broken page. The scan and fix job
// are kept in browser storage, so nothing is lost.
window.addEventListener("vite:preloadError", (event) => {
  const key = "ccg-reloaded-for-build";
  if (sessionStorage.getItem(key) === location.pathname) return; // already tried: let the error show
  sessionStorage.setItem(key, location.pathname);
  event.preventDefault();
  location.reload();
});
window.addEventListener("load", () => setTimeout(() => sessionStorage.removeItem("ccg-reloaded-for-build"), 10_000));

const queryClient = new QueryClient({
  defaultOptions: { queries: { staleTime: 5 * 60_000, refetchOnWindowFocus: false, retry: 1 } },
});

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ThemeProvider>
      <QueryClientProvider client={queryClient}>
        <ScanProvider>
          <App />
        </ScanProvider>
      </QueryClientProvider>
    </ThemeProvider>
  </StrictMode>,
);
