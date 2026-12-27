import "./index.css";
import "./i18n";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider } from "@tanstack/react-router";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { initToken } from "./api/client";
import { followOtherTabs, keepInStep } from "./api/session";
import { router } from "./router";
import { themeFollowsOtherTabs } from "./theme";

initToken();

const queryClient = new QueryClient();
keepInStep(queryClient);
followOtherTabs();
themeFollowsOtherTabs(); // every page, the sign-in page and first run too

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  </StrictMode>,
);
