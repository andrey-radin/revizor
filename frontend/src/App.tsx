import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { TooltipProvider } from "@/components/ui/tooltip";
import { Toaster } from "@/components/ui/sonner";
import AppShell from "@/components/AppShell";
import AuditDetailPage from "@/pages/AuditDetailPage";
import AuditPage from "@/pages/AuditPage";
import DashboardPage from "@/pages/DashboardPage";
import ScanPage from "@/pages/ScanPage";
import TextPage from "@/pages/TextPage";
import DictionariesPage from "@/pages/DictionariesPage";
import ExceptionsPage from "@/pages/ExceptionsPage";
import TrademarksPage from "@/pages/TrademarksPage";

export default function App() {
  return (
    <TooltipProvider>
      <BrowserRouter>
        <Routes>
          <Route element={<AppShell />}>
            <Route index element={<DashboardPage />} />
            <Route path="scan/:id" element={<ScanPage />} />
            <Route path="scan" element={<Navigate to="/" replace />} />
            <Route path="audit" element={<AuditPage />} />
            <Route path="audit/:id" element={<AuditDetailPage />} />
            <Route path="text" element={<TextPage />} />
            <Route path="dictionaries" element={<DictionariesPage />} />
            <Route path="exceptions" element={<ExceptionsPage />} />
            <Route path="trademarks" element={<TrademarksPage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Route>
        </Routes>
      </BrowserRouter>
      <Toaster theme="light" position="bottom-right" />
    </TooltipProvider>
  );
}
