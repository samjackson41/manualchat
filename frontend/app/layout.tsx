import type { Metadata, Viewport } from "next";
import "./globals.css";
import { themeInitScript } from "@/lib/theme";
import { AuthGate } from "./auth-gate";
import { TooltipProvider } from "@/components/ui/tooltip";
import { ChatRuntimeProvider } from "./chat-runtime";
import { ThemeProvider } from "./theme-runtime";
import { VehicleProvider } from "./vehicle-runtime";
import { ViewerProvider } from "./viewer-runtime";

export const metadata: Metadata = {
  title: "ManualChat",
  description: "Grounded repair-manual assistant",
};

// Draw edge to edge so the top bar and bottom nav can pad around the notch and
// home indicator with their own background reaching the screen edges.
export const viewport: Viewport = {
  viewportFit: "cover",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeInitScript() }} />
      </head>
      <body>
        <ThemeProvider>
          <TooltipProvider>
            <AuthGate>
              <VehicleProvider>
                <ViewerProvider>
                  <ChatRuntimeProvider>{children}</ChatRuntimeProvider>
                </ViewerProvider>
              </VehicleProvider>
            </AuthGate>
          </TooltipProvider>
        </ThemeProvider>
      </body>
    </html>
  );
}